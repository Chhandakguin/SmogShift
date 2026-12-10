"""B06 authenticated HTTP -> durable job -> actual solver -> validated consumption."""
import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from alembic import command
from alembic.config import Config
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from smogshift.api.main import create_app
from smogshift.api.security import provision_credential
from smogshift.api.jobs import claim, finish
from smogshift.database import create_sqlite_engine, create_session_factory
from smogshift.database.models import (ApiAuditEvent, ApiCredential, ApiJob, ApiSnapshotBinding, Base,
    CandidatePlan, Organization, RegulatoryDocument, RegulatoryRule, RegulatoryReview, Snapshot, WorkerSlotState)
from smogshift.worker.api_runner import execute_claim
from smogshift.worker.main import run_once
from test_b04_integration import _seed_b04_db
from test_solver_core import fixture


@pytest.fixture
def api(tmp_path):
    path=tmp_path/'b06.db'
    cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    cfg.set_main_option('script_location',str(Path(__file__).resolve().parents[1]/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{path}')
    command.upgrade(cfg,'head')
    engine=create_sqlite_engine(f'sqlite:///{path}')
    factory=create_session_factory(engine)
    data,policy=fixture();data['forecast_reference']='F1'
    with factory() as session:
        _seed_b04_db(session,data,datetime.now(timezone.utc))
        session.add(Organization(organization_id='OTHER',organization_name='Other',industry_id=data['industry_id']))
        session.commit()
        tokens={role:provision_credential(session,actor_id=role,organization_id=data['organization_id'],roles=[role],
            expires_at=datetime.now(timezone.utc)+timedelta(hours=1)) for role in ['supervisor','reviewer','approver']}
        tokens['other']=provision_credential(session,actor_id='other',organization_id='OTHER',roles=['supervisor','reviewer','approver'],
            expires_at=datetime.now(timezone.utc)+timedelta(hours=1))
        session.commit()
    with TestClient(create_app(factory)) as client:
        yield client,factory,data,policy,{r:{'Authorization':'Bearer '+t} for r,t in tokens.items()},engine
    engine.dispose()


def snapshot(api):
    client,_,data,policy,headers,_=api
    response=client.post('/planning/snapshots',headers=headers['supervisor'],json={
        'inputs':data,'policy':policy,'scenario_set_id':'SS1','max_targets':1})
    assert response.status_code==201,response.text
    return response.json()


def submit(api,snapshot_id,key='run-1'):
    return api[0].post('/planning/runs',headers={**api[4]['supervisor'],'Idempotency-Key':key},json={'snapshot_id':snapshot_id})


def process(api):
    with api[1]() as session: claimed=claim(session)
    assert claimed is not None
    execute_claim(api[1],*claimed)
    return claimed


def test_authentication_role_expiry_revocation_and_audit(api):
    client,factory,data,policy,headers,_=api
    body={'inputs':data,'policy':policy,'scenario_set_id':'SS1'}
    assert client.post('/planning/snapshots',json=body).status_code==401
    assert client.post('/planning/snapshots',headers={'Authorization':'Bearer forged'*8},json=body).status_code==401
    assert client.post('/planning/snapshots',headers=headers['reviewer'],json=body).status_code==403
    with factory() as session:
        session.execute(update(ApiCredential).where(ApiCredential.actor_id=='supervisor').values(revoked=True));session.commit()
    assert client.post('/planning/snapshots',headers=headers['supervisor'],json=body).status_code==401
    with factory() as session:
        session.execute(update(ApiCredential).where(ApiCredential.actor_id=='supervisor').values(revoked=False,
            expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)));session.commit()
        assert session.scalars(select(ApiAuditEvent).where(ApiAuditEvent.outcome=='denied')).all()
    assert client.post('/planning/snapshots',headers=headers['supervisor'],json=body).status_code==401


def test_authenticated_snapshot_enqueue_real_worker_plans_wages_and_approval_gate(api):
    client,factory,_,_,headers,engine=api
    snap=snapshot(api)
    response=submit(api,snap['snapshot_id']);assert response.status_code==202,response.text
    job=response.json();assert job['status']=='queued' and job['solver_statuses']==[]
    assert submit(api,snap['snapshot_id']).json()['job_id']==job['job_id']
    assert client.get(f"/planning/runs/{job['job_id']}/plans",headers=headers['supervisor']).json()['plans']==[]
    assert run_once(str(engine.url),timeout_seconds=60)
    polled=client.get(f"/planning/runs/{job['job_id']}",headers=headers['supervisor']).json()
    assert polled['status'] in {'completed','partial'},polled
    plans=client.get(f"/planning/runs/{job['job_id']}/plans",headers=headers['supervisor'])
    assert plans.status_code==200,plans.text
    plan=plans.json()['plans'][0];pid=plan['plan_id']
    assert plan['validation_status']=='validated_simulation' and not plan['approval_eligible']
    assert client.post(f'/plans/{pid}/validate',headers=headers['reviewer']).json()['valid'] is True
    wage=client.get(f'/plans/{pid}/wageshield',headers=headers['supervisor'])
    assert wage.status_code==200,wage.text
    assert all(r['capped_baseline_preserved_paise']==min(r['expected_pay_paise'],r['projected_retained_pay_paise']) for r in wage.json()['projections'])
    denied=client.post(f'/plans/{pid}/approve',headers=headers['approver'],json={'expected_request_hash':snap['request_hash'],'reason':'review'})
    assert denied.status_code==409 and denied.json()['error']['code']=='simulation_only'
    for route in (f"/planning/snapshots/{snap['snapshot_id']}",f"/planning/runs/{job['job_id']}",f"/planning/runs/{job['job_id']}/plans",f'/plans/{pid}/wageshield'):
        assert client.get(route,headers=headers['other']).status_code==404
    with factory() as session:
        row=session.scalars(select(WorkerSlotState).where(WorkerSlotState.plan_id==pid)).first()
        row.activity_state='off_duty';session.commit()
    assert client.post(f'/plans/{pid}/validate',headers=headers['reviewer']).status_code==409


def test_idempotency_conflict_cancel_and_fenced_owner(api):
    client,factory,_,_,headers,_=api
    first=snapshot(api);second=snapshot(api)
    response=submit(api,first['snapshot_id']);job_id=response.json()['job_id']
    assert submit(api,second['snapshot_id']).status_code==409
    with factory() as session: claimed=claim(session)
    assert client.post(f'/planning/runs/{job_id}/cancel',headers=headers['supervisor']).json()['status']=='cancelled'
    execute_claim(factory,*claimed)
    assert client.get(f'/planning/runs/{job_id}',headers=headers['supervisor']).json()['status']=='cancelled'
    with factory() as session:
        assert session.scalars(select(CandidatePlan)).all()==[]


def test_csv_mapping_confirmation_and_negative_boundaries(api):
    client,_,_,_,headers,_=api
    body={'filename':'workers.csv','kind':'worker','content_base64':base64.b64encode(b'id,name,hourly_paise,baseline_paise\nW1,Worker,100,200\n').decode()}
    preview=client.post('/imports/validate',headers=headers['supervisor'],json=body)
    assert preview.status_code==200,preview.text
    assert preview.json()['status']=='review_required'
    body.update(confirmed=True,mapping=preview.json()['mapping'],review_token=preview.json()['review_token'])
    accepted=client.post('/imports/validate',headers=headers['supervisor'],json=body)
    assert accepted.status_code==200 and accepted.json()['rows'][0]['hourly_rate_paise']==100
    body['review_token']='forged'
    assert client.post('/imports/validate',headers=headers['supervisor'],json=body).status_code==409
    body['filename']='script.exe'
    assert client.post('/imports/validate',headers=headers['supervisor'],json=body).status_code==422


def test_intervention_copied_lineage_validated_and_non_promotable(api):
    client,factory,data,_,headers,_=api
    parent=snapshot(api)
    body={'snapshot_id':parent['snapshot_id'],'confirmed':True,'kind':'verified_paid_suspension',
        'target':{'b_paise':0,'u_slots':1,'t_score':1},'worker_entitlements':{data['workers'][0]['worker_id']:500},
        'evidence_mode':'hypothetical_simulation','simulation_assumption':'Explicit what-if allowance'}
    response=client.post('/interventions/evaluate',headers={**headers['supervisor'],'Idempotency-Key':'intervene'},json=body)
    assert response.status_code==202,response.text
    process(api)
    result=client.get('/planning/runs/'+response.json()['job_id'],headers=headers['supervisor']).json()
    assert result['status']=='completed',result
    assert result['result']['hypothetical'] and not result['result']['approval_eligible']
    child=result['result']['snapshot_id']
    with factory() as session:
        binding=session.get(ApiSnapshotBinding,child)
        assert binding.parent_snapshot_id==parent['snapshot_id'] and binding.hypothetical
        assert session.get(Snapshot,parent['snapshot_id']).content_sha256==parent['content_sha256']
    assert submit(api,child,'cannot-promote').status_code==409


def test_regulatory_review_actor_scope_and_refresh_never_auto_verifies(api):
    client,factory,data,_,headers,_=api
    now=datetime.now(timezone.utc)
    with factory() as session:
        session.add(RegulatoryDocument(document_id='D',authority='CAQM',document_title='Order',document_number='1',
            issued_at='2026-01-01',effective_from='2026-01-01',jurisdiction_id='DELHI_NCR',
            official_url='https://caqm.nic.in/test.html',document_hash='original',retrieved_at=now,verification_status='pending'))
        session.flush()
        session.add(RegulatoryRule(rule_id='R',document_id='D',industry_id=data['industry_id'],task_category='general',
            effect='allow',applicable_zone_types='["outdoor"]',effective_from='2026-01-01',citation_location='1',rule_version='v1'))
        session.commit()
    body={'site_id':data['site_id'],'evidence_reference':'Reviewed official text','valid_from':data['horizon_start'],
        'valid_until':'2026-01-15T10:00:00+05:30','document_hashes':{'D':'original'},
        'rule_outcomes':{'R':{'activation':'active','conditional':'not_applicable','evidence':'Reviewed applicability'}},
        'coverage':{t['task_id']:[['R']]*4 for t in data['tasks']}}
    assert client.post('/regulations/reviews',headers=headers['supervisor'],json=body).status_code==403
    assert client.post('/regulations/reviews',headers=headers['other'],json=body).status_code==404
    response=client.post('/regulations/reviews',headers=headers['reviewer'],json=body)
    assert response.status_code==201,response.text
    with factory() as session:
        assert session.get(RegulatoryReview,response.json()['review_id']).reviewer_id=='reviewer'
    refreshed=client.post('/regulations/refresh',headers={**headers['reviewer'],'Idempotency-Key':'refresh'},
        json={'site_id':data['site_id'],'document_id':'D'})
    assert refreshed.status_code==202
    with factory() as session: claimed=claim(session)
    execute_claim(factory,*claimed,regulatory_transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b'<html>New order</html>')))
    result=client.get('/planning/runs/'+refreshed.json()['job_id'],headers=headers['reviewer']).json()
    assert result['status']=='completed' and result['result']['verification_status']=='pending'
    with factory() as session: assert session.get(RegulatoryDocument,'D').document_hash=='original'


def test_migration_and_openapi_contracts(api):
    client,_,_,_,_,engine=api
    with engine.connect() as connection:
        assert compare_metadata(MigrationContext.configure(connection),Base.metadata)==[]
        assert connection.execute(text('PRAGMA foreign_key_check')).all()==[]
    schema=client.get('/openapi.json').json()
    for path in ['/imports/validate','/planning/snapshots','/planning/runs','/interventions/evaluate','/regulations/reviews']:
        assert schema['paths'][path]['post']['security']==[{'HTTPBearer':[]}]
    assert '202' in schema['paths']['/planning/runs']['post']['responses']
    assert '/copilot/message' in schema['paths']  # IMP-024 registers B08 copilot
