"""IMP-022 production-path evidence, lease and migration adversarial acceptance."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, select, text, update
from sqlalchemy.exc import IntegrityError

from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import (Base, ExecutionReview, InterventionAuthorization, MonitoringJob,
    MonitoringSource, Organization, RegulatoryDocument, RegulatoryRule, TaskExecution, WorkerSlotExecution,
    ForecastSnapshot, CandidatePlan, OptimizationRun, Task)
from smogshift.services.execution_evidence import record_execution_review, load_execution_review
from smogshift.services.intervention_evidence import record_intervention_authorization
from smogshift.services.interventions import evaluate_counterfactual_intervention
from smogshift.services.monitoring import (submit_durable_monitoring_job, start_durable_monitoring_job,
    fail_durable_monitoring_job, complete_durable_monitoring_job, recover_interrupted_monitoring_jobs,
    process_queued_monitoring_jobs, reconstruct_execution_prefix)
from smogshift.services.monitor_runtime import retrieve_monitoring_sources, execute_source_bound_job
from smogshift.services.regulatory_review import _record_review
from smogshift.solver.contracts import ExecutionPrefixContract, WorkerExecutionPrefix, ExecutionPrefixSlot, Target, Candidate
from smogshift.solver.cpsat_model import solve_target
from smogshift.solver.persistence import persist_validated_candidate
from test_b04_integration import _seed_b04_db
from test_solver_core import fixture, request as make_request

TARGET = Target(b_paise=0,u_slots=1,t_score=1)
CONTENT = b'<html>Explicit reviewed permission</html>'


def migrate(path, revision):
    cfg = Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    cfg.set_main_option('script_location', str(Path(__file__).resolve().parents[1]/'migrations'))
    cfg.set_main_option('sqlalchemy.url', f'sqlite:///{path}')
    command.upgrade(cfg,revision)


@pytest.fixture
def ctx(tmp_path):
    path = tmp_path/'imp022.db'
    migrate(path,'head')
    engine = create_sqlite_engine(f'sqlite:///{path}')
    factory = create_session_factory(engine)
    data, policy = fixture()
    data['forecast_reference']='F1'
    data['regulatory_reference']='RR'
    data['scenarios'][0]['pm25_tenths_ug_m3']['A']=[10]*4
    req=make_request(data,policy,mode='robust')
    inputs,_=req.materialize()
    now=datetime.now(timezone.utc)
    with factory() as session:
        mapping=_seed_b04_db(session,data,now)
        payload={'timezone':'UTC','hourly_units':{'pm2_5':'ug/m3'},
            'hourly':{'time':['2026-01-15T02:00','2026-01-15T03:00','2026-01-15T04:00'], 'pm2_5':[1,1,1]}}
        session.get(ForecastSnapshot,'F1').raw_payload_hash=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        session.add(RegulatoryDocument(document_id='DOC',authority='CAQM',document_title='Reviewed',
            document_number='1',issued_at='2026-01-01',effective_from='2026-01-01',jurisdiction_id='DELHI_NCR',
            official_url='https://caqm.nic.in/test.html',document_hash=hashlib.sha256(CONTENT).hexdigest(),
            retrieved_at=now,verification_status='verified'))
        session.flush()
        session.add(RegulatoryRule(rule_id='RULE',document_id='DOC',industry_id=inputs.industry_id,
            task_category='general',effect='allow',applicable_zone_types='["outdoor"]',
            effective_from='2026-01-01',citation_location='1',rule_version='v1'))
        session.flush()
        _record_review(session,review_id='RR',organization_id=inputs.organization_id,site_id=inputs.site_id,
            jurisdiction_id='DELHI_NCR',reviewer_id='human',evidence_reference='review record',reviewed_at=now,
            valid_from=inputs.horizon_start,valid_until='2026-01-15T10:00:00+05:30',
            document_hashes={'DOC':hashlib.sha256(CONTENT).hexdigest()},
            rule_outcomes={'RULE':{'activation':'active','conditional':'not_applicable','evidence':'reviewed permission'}},
            coverage={t.task_id:[['RULE']]*4 for t in inputs.tasks})
        workers=[]
        for w in inputs.workers:
            session.add(WorkerSlotExecution(slot_exec_id=w.worker_id,organization_id=inputs.organization_id,
                worker_id=w.worker_id,executed_date=inputs.horizon_start[:10],slot_index=0,
                activity_state='break',location_zone_id='A',realized_exposure_scaled=100,earned_pay_paise=600))
            workers.append(WorkerExecutionPrefix(worker_id=w.worker_id,boundary_zone_id='A',
                accumulated_work_slots=0,accumulated_rest_slots=1,realized_productive_pay_paise=400,
                applied_guarantee_paise=150,applied_allowance_paise=50,worked_slots=(),outdoor_work_slots=(),
                rest_reset_slots=(),slots=(ExecutionPrefixSlot(slot=0,state='break',zone_id='A',realized_exposure_scaled=100),)))
        session.commit()
        prefix=ExecutionPrefixContract(organization_id=inputs.organization_id,horizon_start=inputs.horizon_start,
            executed_date=inputs.horizon_start[:10],current_slot=1,request_fingerprint=req.fingerprint,
            execution_evidence_id='ER',remaining_demand_slots={t.task_id:t.duration_minutes//30 for t in inputs.tasks},
            workers=tuple(workers))
        record_execution_review(session,req,prefix,reviewer_id='human',evidence_reference='actual payroll decomposition',reviewed_at=now)
        session.commit()
        bound=req.with_execution_prefix(prefix)
        candidate,_=solve_target(bound,TARGET)
        assert candidate is not None
        persist_validated_candidate(session,organization_id=inputs.organization_id,run_id='RUN',
            forecast_snapshot_id='F1',scenario_set_id='SS1',scenario_ids_by_name=mapping,
            request=bound,target=TARGET,candidate_or_validated=candidate)
        session.commit()
        yield session,factory,req,prefix,bound,payload,now
    engine.dispose()


def source(ctx, name):
    session,_,_,_,bound,_,now=ctx
    org=bound.materialize()[0].organization_id
    session.add(MonitoringSource(event_id=name,organization_id=org,run_id='RUN',execution_evidence_id='ER',
        forecast_id='F1',document_id='DOC',request_json=bound.model_dump_json(),target_json=TARGET.model_dump_json(),
        source_json='{}',created_at=now))
    session.commit()
    return org


def test_review_exact_decomposition_provenance_and_immutability(ctx):
    session,_,req,prefix,_,_,now=ctx
    loaded=reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER')
    assert loaded.workers[0].realized_productive_pay_paise==400
    assert loaded.workers[0].applied_guarantee_paise==150
    assert loaded.workers[0].applied_allowance_paise==50
    with pytest.raises(ValueError,match='Immutable reviewed'):
        reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='fabricated')
    with pytest.raises(ValueError,match='Caller overrides'):
        reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER',applied_guarantees_paise={})
    bad=prefix.model_copy(update={'execution_evidence_id':'BAD','workers':(prefix.workers[0].model_copy(update={'realized_productive_pay_paise':600}),*prefix.workers[1:])})
    with pytest.raises(ValueError,match='decomposition'):
        record_execution_review(session,req,bad,reviewer_id='human',evidence_reference='doc',reviewed_at=now)
    session.execute(update(WorkerSlotExecution).where(WorkerSlotExecution.slot_exec_id==prefix.workers[0].worker_id).values(earned_pay_paise=601))
    session.commit()
    with pytest.raises(ValueError,match='decomposition'):
        load_execution_review(session,req,organization_id=prefix.organization_id,evidence_id='ER',current_slot=1)
    session.rollback()
    with pytest.raises(IntegrityError,match='immutable'):
        session.execute(text("UPDATE execution_reviews SET reviewer_id='forged'"))
    session.rollback()


def test_atomic_claim_live_lease_expiry_and_stale_owner(ctx):
    session,factory,*_=ctx
    org=source(ctx,'E1')
    submit_durable_monitoring_job(session,organization_id=org,event_id='E1',job_id='J1')
    first=start_durable_monitoring_job(session,organization_id=org,job_id='J1')
    token=first.lease_token
    with factory() as other:
        assert recover_interrupted_monitoring_jobs(other,organization_id=org)==[]
        with pytest.raises(ValueError,match='not claimable'):
            start_durable_monitoring_job(other,organization_id=org,job_id='J1')
        with pytest.raises(ValueError,match='owned'):
            fail_durable_monitoring_job(other,organization_id=org,job_id='J1',error_message='steal')
        other.execute(update(MonitoringJob).where(MonitoringJob.job_id=='J1').values(lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
        other.commit()
        assert recover_interrupted_monitoring_jobs(other,organization_id=org)==['J1']
        second=start_durable_monitoring_job(other,organization_id=org,job_id='J1')
        assert second.lease_token!=token and second.attempt_count==2
        with pytest.raises(ValueError,match='owned'):
            fail_durable_monitoring_job(session,organization_id=org,job_id='J1',error_message='stale owner')
        fail_durable_monitoring_job(other,organization_id=org,job_id='J1',error_message='real failure')


def test_source_binding_fifo_flag_rejection_and_atomic_handler_rollback(ctx):
    session,factory,*_=ctx
    org=source(ctx,'E1')
    with pytest.raises(ValueError,match='source'):
        submit_durable_monitoring_job(session,organization_id=org,event_id='missing',job_id='bad')
    session.rollback()
    for index in range(1,4):
        if index>1: source(ctx,f'E{index}')
        submit_durable_monitoring_job(session,organization_id=org,event_id=f'E{index}',job_id=f'J{index}')
    assert json.loads(session.get(MonitoringJob,'J1').queued_follow_up_json)==['E2','E3']
    def false_success(job):
        session.add(Organization(organization_id='ROLLBACK',organization_name='no durable side effect',industry_id=ctx[2].materialize()[0].industry_id))
        return True
    result=process_queued_monitoring_jobs(session,organization_id=org,handler=false_success)
    assert result['failed']==['J1'] and result['completed']==[]
    assert session.get(Organization,'ROLLBACK') is None
    queued=session.scalars(select(MonitoringJob).where(MonitoringJob.status=='queued')).one()
    assert queued.event_id==queued.source_event_id=='E2'
    assert json.loads(queued.queued_follow_up_json)==['E3']
    assert not submit_durable_monitoring_job(session,organization_id=org,event_id='E3',job_id='duplicate')['accepted']


def test_actual_http_poll_normalize_validate_persist_and_cadence(ctx):
    session,_,_,prefix,_,payload,now=ctx
    seen=[]
    def respond(req):
        seen.append(req.url.host)
        return httpx.Response(200,json=payload) if 'open-meteo' in req.url.host else httpx.Response(200,content=CONTENT)
    transport=httpx.MockTransport(respond)
    args=dict(organization_id=prefix.organization_id,run_id='RUN',document_id='DOC',
        execution_evidence_id='ER',target=TARGET,forecast_transport=transport,regulatory_transport=transport)
    result=retrieve_monitoring_sources(session,**args,now=now)
    assert result['status']=='retrieved' and len(seen)==2
    done=process_queued_monitoring_jobs(session,organization_id=prefix.organization_id,
        handler=lambda job:execute_source_bound_job(session,job))
    assert not done['errors'],done['errors']
    assert len(done['completed'])==1,done
    job=session.get(MonitoringJob,result['event_id'])
    assert job.result_run_id and session.get(OptimizationRun,job.result_run_id).run_status=='validated_simulation'
    plan=session.scalars(select(CandidatePlan).where(CandidatePlan.run_id==job.result_run_id)).one()
    assert plan.validation_status=='validated_simulation' and plan.recommendation_status=='none'
    assert retrieve_monitoring_sources(session,**args,now=now+timedelta(minutes=14))['status']=='not_due'
    retrieve_monitoring_sources(session,**args,now=now+timedelta(minutes=15))
    assert len(seen)==3 and seen[-1]=='caqm.nic.in'


def test_changed_document_is_durable_unverified_and_blocks_execution(ctx):
    session,_,_,prefix,_,payload,now=ctx
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload) if 'open-meteo' in req.url.host else httpx.Response(200,content=b'changed unreviewed order'))
    result=retrieve_monitoring_sources(session,organization_id=prefix.organization_id,run_id='RUN',document_id='DOC',
        execution_evidence_id='ER',target=TARGET,forecast_transport=transport,regulatory_transport=transport,now=now)
    assert result['status']=='review_required'
    assert session.get(RegulatoryDocument,'DOC').document_hash==hashlib.sha256(CONTENT).hexdigest()
    done=process_queued_monitoring_jobs(session,organization_id=prefix.organization_id,
        handler=lambda job:execute_source_bound_job(session,job))
    assert done['completed']==[] and done['failed']==[result['event_id']]
    assert session.scalars(select(CandidatePlan).where(CandidatePlan.run_id=='RUN')).one().pareto_status=='stale_invalidated'


@pytest.mark.parametrize('kind',['suspension_floor','suspension_additive'])
def test_reviewed_suspension_exact_amount_and_no_blanket_entitlement(ctx,kind):
    session,_,req,prefix,_,_,now=ctx
    wid=prefix.workers[0].worker_id
    record_intervention_authorization(session,authorization_id='AUTH',organization_id=prefix.organization_id,
        worker_id=wid,kind=kind,amount_paise=1000,valid_from=prefix.horizon_start,
        valid_until='2026-01-15T10:00:00+05:30',reviewer_id='human',evidence_reference='contract section 5',reviewed_at=now)
    session.commit()
    with pytest.raises(ValueError,match='conflicts'):
        evaluate_counterfactual_intervention(req,TARGET,kind='verified_paid_suspension',session=session,
            suspension_evidence_id='AUTH',worker_entitlements={wid:1001})
    result=evaluate_counterfactual_intervention(req,TARGET,kind='verified_paid_suspension',session=session,
        suspension_evidence_id='AUTH')
    actual=Candidate.model_validate_json(result.counterfactual_validated.candidate_json)
    assert actual.actual_pay_paise[wid]>=1000
    assert actual.actual_pay_paise[prefix.workers[1].worker_id]<=200
    assert result.verified_evidence_refs==('AUTH',)


def test_0006_populated_upgrade_preserves_rows_and_full_parity(tmp_path):
    path=tmp_path/'legacy.db';migrate(path,'0005')
    engine=create_sqlite_engine(f'sqlite:///{path}');factory=create_session_factory(engine)
    data,_=fixture();now=datetime.now(timezone.utc)
    with factory() as session:
        _seed_b04_db(session,data,now)
        session.add(WorkerSlotExecution(slot_exec_id='OLD',organization_id=data['organization_id'],
            worker_id=data['workers'][0]['worker_id'],executed_date='2026-01-15',slot_index=0,
            activity_state='break',location_zone_id='A',realized_exposure_scaled=17,earned_pay_paise=1234))
        session.commit()
    migrate(path,'head')
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn),Base.metadata)==[]
        assert conn.execute(text('PRAGMA foreign_key_check')).all()==[]
        assert conn.execute(text('SELECT earned_pay_paise FROM worker_slot_executions')).scalar_one()==1234
        assert conn.execute(text('SELECT count(*) FROM execution_reviews')).scalar_one()==0
    engine.dispose()


def test_0006_unsafe_organization_fk_rejects_before_ddl(tmp_path):
    path=tmp_path/'unsafe.db';migrate(path,'0005')
    engine=create_sqlite_engine(f'sqlite:///{path}');factory=create_session_factory(engine)
    data,_=fixture()
    with factory() as session:
        _seed_b04_db(session,data,datetime.now(timezone.utc))
        session.add(Organization(organization_id='OTHER',organization_name='Other',industry_id=data['industry_id']))
        session.commit()
        session.add(TaskExecution(execution_id='WRONG',organization_id='OTHER',task_id=data['tasks'][0]['task_id'],
            worker_id=data['workers'][0]['worker_id'],executed_date='2026-01-15',executed_minutes=30,verification_status='verified'))
        session.commit()
    with pytest.raises(RuntimeError,match='preflight.*unsafe organization'):
        migrate(path,'head')
    with engine.connect() as conn:
        assert 'execution_reviews' not in inspect(conn).get_table_names()
        assert conn.execute(text('SELECT version_num FROM alembic_version')).scalar_one()=='0005'
        assert conn.execute(text('SELECT count(*) FROM task_executions')).scalar_one()==1
    engine.dispose()


def test_reviewed_backlog_release_consumes_regulatory_evidence(ctx):
    session,_,req,prefix,_,_,now=ctx
    task_id=req.materialize()[0].tasks[0].task_id
    task=session.get(Task,task_id)
    task.scheduled_date='2026-01-14'
    task.original_demand_minutes=30
    session.commit()
    with pytest.raises(ValueError,match='Authoritative reviewed'):
        evaluate_counterfactual_intervention(req,TARGET,kind='genuine_backlog',task_id=task_id,
            backlog_evidence_id='unknown',session=session)
    record_intervention_authorization(session,authorization_id='RELEASE',organization_id=prefix.organization_id,
        task_id=task_id,kind='backlog_release',valid_from=prefix.horizon_start,
        valid_until='2026-01-15T10:00:00+05:30',reviewer_id='human',evidence_reference='readiness inspection',reviewed_at=now)
    session.commit()
    with pytest.raises(ValueError,match='regulatory_review_id'):
        evaluate_counterfactual_intervention(req,TARGET,kind='genuine_backlog',task_id=task_id,
            backlog_evidence_id='RELEASE',session=session)
    result=evaluate_counterfactual_intervention(req,TARGET,kind='genuine_backlog',task_id=task_id,
        backlog_evidence_id='RELEASE',regulatory_review_id='RR',session=session)
    assert result.counterfactual_validated is not None
    assert 'RELEASE' in result.verified_evidence_refs
    task.status='cancelled';session.commit()
    with pytest.raises(ValueError,match='releasable unresolved'):
        evaluate_counterfactual_intervention(req,TARGET,kind='genuine_backlog',task_id=task_id,
            backlog_evidence_id='RELEASE',regulatory_review_id='RR',session=session)


def test_scoped_fk_and_immutable_job_binding(ctx):
    session,_,req,prefix,*_=ctx
    org=source(ctx,'E1'); source(ctx,'E2')
    submit_durable_monitoring_job(session,organization_id=org,event_id='E1',job_id='J1')
    with pytest.raises(IntegrityError,match='immutable'):
        session.execute(text("UPDATE monitoring_jobs SET event_id='E2',source_event_id='E2' WHERE job_id='J1'"))
    session.rollback()
    session.add(Organization(organization_id='OTHER',organization_name='Other',industry_id=req.materialize()[0].industry_id))
    session.commit()
    session.add(TaskExecution(execution_id='CROSS',organization_id='OTHER',task_id=req.materialize()[0].tasks[0].task_id,
        worker_id=prefix.workers[0].worker_id,executed_date=prefix.executed_date,executed_minutes=30,verification_status='verified'))
    with pytest.raises(IntegrityError,match='FOREIGN KEY'):
        session.commit()
    session.rollback()


def test_concurrent_claim_only_one_owner(ctx):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    session,factory,*_=ctx
    org=source(ctx,'RACE')
    submit_durable_monitoring_job(session,organization_id=org,event_id='RACE',job_id='J')
    barrier=Barrier(2)
    def claim():
        with factory() as other:
            barrier.wait(timeout=5)
            try:
                return start_durable_monitoring_job(other,organization_id=org,job_id='J').lease_token
            except ValueError:
                return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(claim) for _ in range(2)]
        results=[f.result(timeout=10) for f in futures]
    assert sum(r is not None for r in results)==1


def test_result_and_followup_promotion_rollback_together(ctx,monkeypatch):
    session,_,_,prefix,_,payload,now=ctx
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload) if 'open-meteo' in req.url.host else httpx.Response(200,content=CONTENT))
    result=retrieve_monitoring_sources(session,organization_id=prefix.organization_id,run_id='RUN',document_id='DOC',
        execution_evidence_id='ER',target=TARGET,forecast_transport=transport,regulatory_transport=transport,now=now)
    job=start_durable_monitoring_job(session,organization_id=prefix.organization_id,job_id=result['event_id'])
    outcome=execute_source_bound_job(session,job)
    job.result_run_id=outcome['run_id']
    from smogshift.services import monitoring
    def fail(*args,**kwargs):
        raise RuntimeError('promotion failure')
    monkeypatch.setattr(monitoring,'_promote_follow_up_events',fail)
    with pytest.raises(RuntimeError,match='promotion failure'):
        complete_durable_monitoring_job(session,organization_id=prefix.organization_id,job_id=job.job_id)
    assert session.get(OptimizationRun,outcome['run_id']) is None
    assert session.get(MonitoringJob,result['event_id']).status=='running'


@pytest.mark.parametrize('delta,invalidated',[(24.9,False),(25.0,True)])
def test_retrieved_material_threshold_and_unknown_metadata_gate(ctx,delta,invalidated):
    session,_,_,prefix,_,payload,now=ctx
    payload['hourly']['pm2_5']=[1+delta]*3
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload)
        if 'open-meteo' in req.url.host else httpx.Response(200,content=CONTENT))
    result=retrieve_monitoring_sources(session,organization_id=prefix.organization_id,run_id='RUN',document_id='DOC',
        execution_evidence_id='ER',target=TARGET,forecast_transport=transport,regulatory_transport=transport,now=now)
    evidence=json.loads(session.get(MonitoringSource,(result['event_id'],prefix.organization_id)).source_json)
    assert evidence['forecast_ingestion_required'] is True
    assert evidence['material_change'] is invalidated
    plan=session.scalars(select(CandidatePlan).where(CandidatePlan.run_id=='RUN')).one()
    assert (plan.pareto_status=='stale_invalidated') is invalidated
    # The endpoint omitted model_run_at: no guessed metadata or copied verification.
    assert session.scalars(select(ForecastSnapshot)).all()==[session.get(ForecastSnapshot,'F1')]


def test_retrieval_failure_is_durable_and_invalidates_without_false_success(ctx):
    session,_,_,prefix,_,_,now=ctx
    transport=httpx.MockTransport(lambda req:httpx.Response(403))
    result=retrieve_monitoring_sources(session,organization_id=prefix.organization_id,run_id='RUN',document_id='DOC',
        execution_evidence_id='ER',target=TARGET,forecast_transport=transport,regulatory_transport=transport,now=now)
    evidence=json.loads(session.get(MonitoringSource,(result['event_id'],prefix.organization_id)).source_json)
    assert evidence['source_failure'] is True and 'HTTPStatusError' in evidence['forecast_error']
    done=process_queued_monitoring_jobs(session,organization_id=prefix.organization_id,
        handler=lambda job:execute_source_bound_job(session,job))
    assert done['failed']==[result['event_id']] and done['completed']==[]
    assert session.scalars(select(CandidatePlan).where(CandidatePlan.run_id=='RUN')).one().pareto_status=='stale_invalidated'


def test_cached_job_cannot_overwrite_another_sessions_followup(ctx):
    session,factory,*_=ctx
    org=source(ctx,'E1')
    source(ctx,'E2');source(ctx,'E3')
    submit_durable_monitoring_job(session,organization_id=org,event_id='E1',job_id='J')
    cached=session.get(MonitoringJob,'J')
    assert cached.queued_follow_up_json=='[]'
    with factory() as other:
        submit_durable_monitoring_job(other,organization_id=org,event_id='E2',job_id='J2')
    submit_durable_monitoring_job(session,organization_id=org,event_id='E3',job_id='J3')
    assert json.loads(session.get(MonitoringJob,'J').queued_follow_up_json)==['E2','E3']


def test_forecast_promotion_nullable_model_run_at_and_unreviewed_rejection(ctx):
    """Test missing model_run_at, unreviewed metadata rejection, and valid automatic promotion."""
    session, _, _, prefix, _, payload, now = ctx
    payload["hourly"]["pm2_5"] = [30.0, 30.0, 30.0]
    payload["latitude"] = 28.61
    payload["longitude"] = 77.21
    assert "model_run_at" not in payload
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=payload)
        if "open-meteo" in req.url.host
        else httpx.Response(200, content=CONTENT)
    )

    # 1. Without reviewed provider native resolution/interval -> unreviewed metadata blocks execution
    unrev = retrieve_monitoring_sources(
        session,
        organization_id=prefix.organization_id,
        run_id="RUN",
        document_id="DOC",
        execution_evidence_id="ER",
        target=TARGET,
        forecast_transport=transport,
        regulatory_transport=transport,
        now=now - timedelta(minutes=62),
    )
    assert unrev["status"] == "review_required"
    done_unrev = process_queued_monitoring_jobs(
        session,
        organization_id=prefix.organization_id,
        handler=lambda job: execute_source_bound_job(session, job),
    )
    assert done_unrev["failed"] == [unrev["event_id"]] and done_unrev["completed"] == []

    # 2. Invalid/non-positive reviewed provider metadata -> rejected
    with pytest.raises(ValueError, match="must be positive"):
        retrieve_monitoring_sources(
            session,
            organization_id=prefix.organization_id,
            run_id="RUN",
            document_id="DOC",
            execution_evidence_id="ER",
            target=TARGET,
            forecast_transport=transport,
            regulatory_transport=transport,
            now=now - timedelta(minutes=31),
            reviewed_native_resolution_km=0.0,
            reviewed_native_interval_minutes=60,
        )

    # 3. With reviewed provider native resolution & interval and missing model_run_at -> promoted & executed
    prom = retrieve_monitoring_sources(
        session,
        organization_id=prefix.organization_id,
        run_id="RUN",
        document_id="DOC",
        execution_evidence_id="ER",
        target=TARGET,
        forecast_transport=transport,
        regulatory_transport=transport,
        now=now,
        reviewed_native_resolution_km=40.0,
        reviewed_native_interval_minutes=60,
    )
    assert prom["status"] == "retrieved"
    src = session.get(MonitoringSource, (prom["event_id"], prefix.organization_id))
    promoted_fs = session.get(ForecastSnapshot, src.forecast_id)
    assert promoted_fs is not None and promoted_fs.forecast_id != "F1"
    assert promoted_fs.model_run_at is None
    assert promoted_fs.native_resolution_km == 40.0 and promoted_fs.native_interval_minutes == 60
    assert session.get(ForecastSnapshot, "F1").model_run_at is not None

    done_prom = process_queued_monitoring_jobs(
        session,
        organization_id=prefix.organization_id,
        handler=lambda job: execute_source_bound_job(session, job),
    )
    assert not done_prom["errors"], done_prom["errors"]
    assert done_prom["completed"] == [prom["event_id"]]
    job = session.get(MonitoringJob, prom["event_id"])
    assert job.result_run_id and session.get(OptimizationRun, job.result_run_id).run_status == "validated_simulation"


def test_r01_legacy_unbound_active_jobs_isolated_without_losing_followups(ctx):
    """R01: Legacy pre-0006 unbound queued/running jobs are isolated and their valid follow-ups promoted."""
    from sqlalchemy import text

    session, *_ = ctx
    org = source(ctx, "E_NEW")
    source(ctx, "E_PROMOTE")
    session.execute(
        text(
            "INSERT INTO monitoring_jobs "
            "(job_id, organization_id, event_id, status, queued_follow_up_json, attempt_count, created_at, updated_at, "
            "source_event_id, lease_token, lease_expires_at) "
            "VALUES ('J_LEG_RUN', :org, 'E_LEG_RUN', 'running', '[\"E_PROMOTE\"]', 1, '2026-01-15T00:00:00Z', '2026-01-15T00:00:00Z', NULL, NULL, NULL)"
        ),
        {"org": org},
    )
    session.execute(
        text(
            "INSERT INTO monitoring_jobs "
            "(job_id, organization_id, event_id, status, queued_follow_up_json, attempt_count, created_at, updated_at, "
            "source_event_id, lease_token, lease_expires_at) "
            "VALUES ('J_LEG_Q', :org, 'E_LEG_Q', 'queued', '[]', 0, '2026-01-15T00:01:00Z', '2026-01-15T00:01:00Z', NULL, NULL, NULL)"
        ),
        {"org": org},
    )
    session.commit()

    sub = submit_durable_monitoring_job(session, organization_id=org, event_id="E_NEW", job_id="J_NEW")
    assert sub == {"accepted": True, "coalesced": False, "job_id": "J_NEW"}

    res = process_queued_monitoring_jobs(session, organization_id=org, handler=lambda _j: {"ok": True})
    assert session.get(MonitoringJob, "J_LEG_RUN").status == "failed"
    assert session.get(MonitoringJob, "J_LEG_RUN").last_error == "legacy_unbound_isolated"
    assert session.get(MonitoringJob, "J_LEG_Q").status == "failed"
    assert session.get(MonitoringJob, "J_LEG_Q").last_error == "legacy_unbound_isolated"
    promoted = session.scalars(
        select(MonitoringJob).where(MonitoringJob.organization_id == org, MonitoringJob.event_id == "E_PROMOTE")
    ).one()
    assert promoted.status == "queued" and promoted.source_event_id == "E_PROMOTE"


def test_r02_r03_prohibited_future_slots_multizone_and_subtenth_quantization(tmp_path):
    """R02 & R03: Preserve prohibited future slots matching bound request, indoor/outdoor zones, and sub-tenth readings."""
    from smogshift.database.models import RegulatoryRule

    db_file = tmp_path / "r02_r03.db"
    migrate(db_file, "head")
    eng = create_sqlite_engine(f"sqlite:///{db_file}")
    Factory = create_session_factory(eng)
    now = datetime.now(timezone.utc)
    data, raw_policy = fixture(two_zones=True)
    data["zones"][1]["zone_type"] = "indoor"
    data["tasks"][1]["zone_type"] = "indoor"
    data["forecast_reference"] = "F1"
    data["scenario_set_version"] = "SS1"
    data["regulatory_reference"] = "RR_BAN"
    # Give indoor zone distinct concentration and outdoor zones 12.34 ug/m3 -> 123 tenths
    outdoor_ids = {z["zone_id"] for z in data["zones"] if z["zone_type"] == "outdoor"}
    indoor_ids = {z["zone_id"] for z in data["zones"] if z["zone_type"] == "indoor"}
    assert outdoor_ids and indoor_ids
    for sc in data["scenarios"]:
        for zid in outdoor_ids:
            sc["pm25_tenths_ug_m3"][zid] = [123] * data["slot_count"]
        for zid in indoor_ids:
            sc["pm25_tenths_ug_m3"][zid] = [400] * data["slot_count"]
    # Prohibit slot 2..slot_count-1 for an outdoor task
    out_task_idx = next(i for i, t in enumerate(data["tasks"]) if t["zone_id"] in outdoor_ids)
    elig = ["eligible", "eligible"] + ["prohibited"] * (data["slot_count"] - 2)
    data["tasks"][out_task_idx]["eligibility"] = elig
    for sc_name in raw_policy["tasks"][out_task_idx]["scenario_eligibility"]["value"]:
        raw_policy["tasks"][out_task_idx]["scenario_eligibility"]["value"][sc_name] = [
            e == "eligible" for e in elig
        ]
    base_req = make_request(data, raw_policy, mode="robust")
    inputs, policy = base_req.materialize()
    # Build slot-0 prefix
    prefix_workers = tuple(
        WorkerExecutionPrefix(
            worker_id=w.worker_id, boundary_zone_id=w.home_zone_id,
            accumulated_work_slots=0, accumulated_rest_slots=1,
            realized_productive_pay_paise=0, applied_guarantee_paise=0, applied_allowance_paise=0,
            slots=(ExecutionPrefixSlot(slot=0, state="break", zone_id=w.home_zone_id, realized_exposure_scaled=12),),
            worked_slots=(), outdoor_work_slots=(), rest_reset_slots=(),
        )
        for w in inputs.workers
    )
    prefix = ExecutionPrefixContract(
        organization_id=inputs.organization_id, horizon_start=inputs.horizon_start,
        executed_date=inputs.horizon_start[:10], current_slot=1,
        request_fingerprint=base_req.base_fingerprint, execution_evidence_id="ER_R02",
        remaining_demand_slots={t.task_id: t.duration_minutes // 30 for t in inputs.tasks},
        workers=prefix_workers,
    )
    bound_req = base_req.with_execution_prefix(prefix)

    payload = {
        "timezone": "UTC",
        "hourly_units": {"pm2_5": "ug/m3"},
        "hourly": {
            "time": ["2026-01-15T02:00", "2026-01-15T03:00", "2026-01-15T04:00"],
            "pm2_5": [12.34, 12.34, 12.34],
        },
    }
    with Factory() as session:
        sc_map = _seed_b04_db(session, data, now)
        session.get(ForecastSnapshot, "F1").raw_payload_hash = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        session.add(RegulatoryDocument(
            document_id="DOC", authority="CAQM", document_title="Order", document_number="1",
            issued_at="2026-01-01", effective_from="2026-01-01", jurisdiction_id="DELHI_NCR",
            official_url="https://caqm.nic.in/o.pdf", document_hash=hashlib.sha256(CONTENT).hexdigest(),
            retrieved_at=now, verification_status="verified",
        ))
        session.flush()
        session.add(RegulatoryRule(
            rule_id="RULE_ALLOW", document_id="DOC", industry_id=inputs.industry_id,
            task_category="general", effect="allow", applicable_zone_types='["outdoor","indoor"]',
            effective_from="2026-01-01", citation_location="1", rule_version="v1",
        ))
        session.add(RegulatoryRule(
            rule_id="RULE_BAN", document_id="DOC", industry_id=inputs.industry_id,
            task_category="general", effect="prohibit", applicable_zone_types='["outdoor"]',
            effective_from="2026-01-01", citation_location="2", rule_version="v1",
        ))
        session.flush()
        cov = {}
        for idx_t, t in enumerate(inputs.tasks):
            if idx_t == out_task_idx:
                cov[t.task_id] = [["RULE_ALLOW"], ["RULE_ALLOW"], ["RULE_BAN"], ["RULE_BAN"]]
            else:
                cov[t.task_id] = [["RULE_ALLOW"]] * 4
        _record_review(
            session, review_id="RR_BAN", organization_id=inputs.organization_id, site_id=inputs.site_id,
            jurisdiction_id="DELHI_NCR", reviewer_id="human", evidence_reference="ban", reviewed_at=now,
            valid_from=inputs.horizon_start, valid_until="2026-01-15T10:00:00+05:30",
            document_hashes={"DOC": hashlib.sha256(CONTENT).hexdigest()},
            rule_outcomes={
                "RULE_ALLOW": {"activation": "active", "conditional": "not_applicable", "evidence": "ok"},
                "RULE_BAN": {"activation": "active", "conditional": "not_applicable", "evidence": "ban"},
            },
            coverage=cov,
        )
        for w in inputs.workers:
            session.add(WorkerSlotExecution(
                slot_exec_id=f"SE_{w.worker_id}", organization_id=inputs.organization_id,
                worker_id=w.worker_id, executed_date=prefix.executed_date, slot_index=0,
                activity_state="break", location_zone_id=w.home_zone_id,
                realized_exposure_scaled=12, earned_pay_paise=0,
            ))
        session.flush()
        record_execution_review(session, base_req, prefix, reviewer_id="human", evidence_reference="log", reviewed_at=now)
        cand, _ = solve_target(bound_req, TARGET)
        assert cand is not None
        persist_validated_candidate(
            session, organization_id=inputs.organization_id, run_id="RUN",
            forecast_snapshot_id="F1", scenario_set_id="SS1", scenario_ids_by_name=sc_map,
            request=bound_req, target=TARGET, candidate_or_validated=cand,
        )
        session.commit()

        transport = httpx.MockTransport(
            lambda req: httpx.Response(200, json=payload) if "open-meteo" in req.url.host else httpx.Response(200, content=CONTENT)
        )
        ret = retrieve_monitoring_sources(
            session, organization_id=inputs.organization_id, run_id="RUN", document_id="DOC",
            execution_evidence_id="ER_R02", target=TARGET, forecast_transport=transport,
            regulatory_transport=transport, now=now, reviewed_native_resolution_km=40.0,
            reviewed_native_interval_minutes=60,
        )
        assert session.scalars(select(CandidatePlan).where(CandidatePlan.run_id == "RUN")).one().pareto_status != "stale_invalidated"
        done = process_queued_monitoring_jobs(
            session, organization_id=inputs.organization_id, handler=lambda job: execute_source_bound_job(session, job)
        )
        assert not done["errors"], done["errors"]
        assert done["completed"] == [ret["event_id"]]


def test_r04_lease_contention_yields_cleanly_in_monitoring_loop(ctx):
    """R04: Contending monitor worker yields cleanly on live lease without crashing or stealing."""
    from smogshift.monitor.main import run_monitoring_loop

    session, factory, *_ = ctx
    org = source(ctx, "E_CONT1")
    source(ctx, "E_CONT2")
    submit_durable_monitoring_job(session, organization_id=org, event_id="E_CONT1", job_id="J_CONT1")
    submit_durable_monitoring_job(session, organization_id=org, event_id="E_CONT2", job_id="J_CONT2")
    # Worker A holds a live lease on J_CONT1
    owner_job = start_durable_monitoring_job(session, organization_id=org, job_id="J_CONT1")

    # Worker B runs a monitoring loop tick concurrently: must NOT crash on IntegrityError/ValueError
    res = run_monitoring_loop(
        session_factory=factory,
        tick_fn=lambda s: process_queued_monitoring_jobs(s, organization_id=org, handler=lambda _j: {"ok": True}),
        max_cycles=1,
        sleep_fn=lambda _s: None,
    )
    assert len(res) == 1 and res[0]["completed"] == []
    # Winning owner's lease is untouched
    still = session.get(MonitoringJob, "J_CONT1")
    assert still.status == "running" and still.lease_token == owner_job.lease_token


def test_r05_run_monitoring_cycle_ignores_unverified_caller_drift(ctx):
    """R05: run_monitoring_cycle derives invalidation solely from persisted MonitoringSource evidence."""
    from smogshift.monitor.main import run_monitoring_cycle

    session, _, req, prefix, _, _, now = ctx
    org = prefix.organization_id
    session.add(
        MonitoringSource(
            event_id="EV_CALM", organization_id=org, run_id="RUN", forecast_id="F1",
            document_id="DOC", request_json=req.model_dump_json(), target_json=TARGET.model_dump_json(),
            source_json=json.dumps({"max_pm25_delta_ug_m3": 5.0, "material_change": False}),
            created_at=now,
        )
    )
    session.commit()

    # Caller supplies bogus drift >= 25 and bogus reg hash mismatch -> MUST NOT invalidate
    cycle = run_monitoring_cycle(
        session,
        organization_id=org,
        run_id="RUN",
        forecast_id="F1",
        document_id="DOC",
        prev_pm25_ug_m3=[10.0],
        curr_pm25_ug_m3=[200.0],
        prev_reg_hash="h_old",
        curr_reg_hash="h_spoofed",
        event_id="EV_CALM",
        job_id="J_CALM",
    )
    assert cycle["assessment"].material_change is False
    assert cycle["invalidated_plans"] == 0
    assert session.scalars(select(CandidatePlan).where(CandidatePlan.run_id == "RUN")).one().pareto_status != "stale_invalidated"


def test_r06_zero_amount_reviewed_suspension_entitlement_consumed(ctx):
    """R06: Non-negative (amount_paise == 0) reviewed suspension authorization succeeds end-to-end."""
    session, _, req, prefix, _, _, now = ctx
    wid = prefix.workers[0].worker_id
    record_intervention_authorization(
        session,
        authorization_id="AUTH_ZERO",
        organization_id=prefix.organization_id,
        worker_id=wid,
        kind="suspension_floor",
        amount_paise=0,
        valid_from=prefix.horizon_start,
        valid_until="2026-01-15T10:00:00+05:30",
        reviewer_id="human",
        evidence_reference="zero floor agreement",
        reviewed_at=now,
    )
    session.commit()
    res = evaluate_counterfactual_intervention(
        req, TARGET, kind="verified_paid_suspension", session=session, suspension_evidence_id="AUTH_ZERO"
    )
    assert res.counterfactual_validated is not None
    assert res.verified_evidence_refs == ("AUTH_ZERO",)
