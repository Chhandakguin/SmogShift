"""Neon T03/T04 regression under IMP-022 sources and fenced ownership.
Legacy caller-success and unconditional restart assumptions are intentionally rejected.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import pytest
import httpx
from alembic import command
from alembic.config import Config
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, text, update, MetaData
from smogshift.database import create_session_factory, create_sqlite_engine
from smogshift.database.models import Base, MonitoringJob, MonitoringSource, Organization, WorkerSlotExecution, CandidatePlan
from smogshift.monitor.main import default_monitoring_tick, main as monitor_main, run_monitoring_loop
from smogshift.services.monitoring import (submit_durable_monitoring_job, start_durable_monitoring_job,
    fail_durable_monitoring_job, complete_durable_monitoring_job, recover_interrupted_monitoring_jobs,
    process_queued_monitoring_jobs, reconstruct_execution_prefix, prepare_future_only_reoptimization)
from smogshift.services.monitor_runtime import retrieve_monitoring_sources, execute_source_bound_job
from smogshift.solver.contracts import Slot
from test_b05_imp022 import ctx, TARGET, CONTENT


def _upgrade_fresh_db(db_file):
    cfg=Config(str(Path(__file__).resolve().parents[1]/'alembic.ini'))
    cfg.set_main_option('script_location',str(Path(__file__).resolve().parents[1]/'migrations'))
    cfg.set_main_option('sqlalchemy.url',f'sqlite:///{db_file}')
    command.upgrade(cfg,'head')


def poll(ctx):
    session,_,_,prefix,_,payload,now=ctx
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload)
        if 'open-meteo' in req.url.host else httpx.Response(200,content=CONTENT))
    return retrieve_monitoring_sources(session,organization_id=prefix.organization_id,run_id='RUN',
        document_id='DOC',execution_evidence_id='ER',target=TARGET,
        forecast_transport=transport,regulatory_transport=transport,now=now)['event_id']


def add_event(ctx, template_id, event_id):
    session=ctx[0];org=ctx[3].organization_id
    original=session.get(MonitoringSource,(template_id,org))
    fields={c.name:getattr(original,c.name) for c in original.__table__.columns}
    fields['event_id']=event_id
    session.add(MonitoringSource(**fields));session.commit()
    return submit_durable_monitoring_job(session,organization_id=org,event_id=event_id,job_id=event_id)


def expire(session,job_id):
    session.execute(update(MonitoringJob).where(MonitoringJob.job_id==job_id).values(
        lease_expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    session.commit()


def test_durable_monitoring_job_dedup_and_recovery(ctx):
    session=ctx[0];org=ctx[3].organization_id;event_id=poll(ctx)
    assert not submit_durable_monitoring_job(session,organization_id=org,event_id=event_id,job_id='duplicate')['accepted']
    assert add_event(ctx,event_id,'E2')['coalesced']
    with pytest.raises(ValueError,match='owned'):
        complete_durable_monitoring_job(session,organization_id=org,job_id=event_id)
    job=start_durable_monitoring_job(session,organization_id=org,job_id=event_id)
    with pytest.raises(ValueError,match='persisted validated'):
        complete_durable_monitoring_job(session,organization_id=org,job_id=event_id)
    result=execute_source_bound_job(session,job);job.result_run_id=result['run_id']
    assert complete_durable_monitoring_job(session,organization_id=org,job_id=event_id)==['E2']
    assert session.get(MonitoringJob,event_id).status=='completed'


def test_scheduled_monitoring_cycle_freshness_and_invalidation(ctx,monkeypatch):
    session,factory,_,prefix,_,payload,_=ctx
    from smogshift.services import monitor_runtime as runtime
    real_forecast=runtime.fetch_open_meteo_forecast;real_document=runtime.fetch_caqm_document
    transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload)
        if 'open-meteo' in req.url.host else httpx.Response(200,content=CONTENT))
    monkeypatch.setattr(runtime,'fetch_open_meteo_forecast',lambda lat,lon,**kw:real_forecast(lat,lon,transport=transport))
    monkeypatch.setattr(runtime,'fetch_caqm_document',lambda url,**kw:real_document(url,transport=transport))
    monkeypatch.setenv('SMOGSHIFT_DATABASE_URL',str(session.bind.url))
    monkeypatch.setenv('SMOGSHIFT_MONITOR_ORG_ID',prefix.organization_id)
    monkeypatch.setenv('SMOGSHIFT_MONITOR_RUN_ID','RUN')
    monkeypatch.setenv('SMOGSHIFT_MONITOR_DOCUMENT_ID','DOC')
    monkeypatch.setenv('SMOGSHIFT_MONITOR_TARGET_JSON',TARGET.model_dump_json())
    output=monitor_main(max_cycles=1,sleep_fn=lambda _:None)
    assert output[0]['retrieval']['status']=='retrieved'
    assert len(output[0]['processed']['completed'])==1


def test_reconstruct_execution_prefix_from_db_and_reoptimize(ctx):
    session,_,req,prefix,*_=ctx
    actual=reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER')
    slots=tuple(Slot(worker_id=w.worker_id,slot=s.slot,state=s.state,zone_id=s.zone_id,task_id=s.task_id,roles=s.roles)
        for w in actual.workers for s in w.slots)
    result=prepare_future_only_reoptimization(req,TARGET,current_slot=1,actual_slots=slots,
        completed_task_ids=set(),execution_prefix=actual)
    assert result['replacement_validated'] is not None
    assert result['realized_productive_pay_paise'][actual.workers[0].worker_id]==400
    assert result['approval_status']=='pending_human_review'


def test_reconstruct_execution_prefix_rejects_unverified_and_incomplete_history(ctx):
    session,_,req,prefix,*_=ctx
    with pytest.raises(ValueError,match='reviewed execution evidence'):
        reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='unreviewed')
    session.delete(session.get(WorkerSlotExecution,prefix.workers[0].worker_id));session.commit()
    with pytest.raises(ValueError,match='complete exact persisted'):
        reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER')


def test_reconstruct_execution_prefix_multiple_dates_isolated(ctx):
    session,_,req,prefix,*_=ctx
    row=WorkerSlotExecution(slot_exec_id='old',organization_id=prefix.organization_id,
        worker_id=prefix.workers[0].worker_id,executed_date='2026-01-14',slot_index=1,
        activity_state='break',location_zone_id='A',realized_exposure_scaled=999,earned_pay_paise=999)
    session.add(row);session.commit()
    assert reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER')==prefix
    row.executed_date=prefix.executed_date;session.commit()
    with pytest.raises(ValueError,match='after reviewed cutoff'):
        reconstruct_execution_prefix(session,req,organization_id=prefix.organization_id,current_slot=1,execution_evidence_id='ER')


def test_monitoring_job_recovery_and_scheduler_loop(ctx):
    session,factory,_,prefix,*_=ctx;event_id=poll(ctx)
    start_durable_monitoring_job(session,organization_id=prefix.organization_id,job_id=event_id)
    assert recover_interrupted_monitoring_jobs(session,organization_id=prefix.organization_id)==[]
    expire(session,event_id)
    output=run_monitoring_loop(session_factory=factory,max_cycles=1,sleep_fn=lambda _:None,
        tick_fn=lambda sess:process_queued_monitoring_jobs(sess,organization_id=prefix.organization_id,
            handler=lambda job:execute_source_bound_job(sess,job)))
    assert output[0]['recovered']==[event_id] and output[0]['completed']==[event_id]
    session.expire_all();assert session.get(MonitoringJob,event_id).attempt_count==2


def test_t03_default_monitoring_path_never_falsely_completes_without_handler(ctx,monkeypatch):
    session=ctx[0];org=ctx[3].organization_id;event_id=poll(ctx)
    for name in ('RUN_ID','DOCUMENT_ID','TARGET_JSON'):
        monkeypatch.delenv('SMOGSHIFT_MONITOR_'+name,raising=False)
    result=default_monitoring_tick(session,organization_id=org)
    assert result['status']=='handler_not_configured'
    assert result['queued']==[event_id] and result['completed']==[]


@pytest.mark.parametrize('value',[None,{}, {'foo':'bar'}, 'done', 1, True, {'ok':True},
    {'success':True,'status':'pending'}, {'status':'skipped'}, {'ok':'true'}])
def test_t03_explicit_success_required_and_rollback_on_failure(ctx,value):
    session=ctx[0];org=ctx[3].organization_id;event_id=poll(ctx)
    def handler(job):
        session.add(Organization(organization_id='partial',organization_name='Partial',industry_id=ctx[2].materialize()[0].industry_id))
        session.flush()
        return value
    result=process_queued_monitoring_jobs(session,organization_id=org,handler=handler)
    assert result['failed']==[event_id] and result['completed']==[]
    assert session.get(Organization,'partial') is None
    assert session.get(MonitoringJob,event_id).completed_at is None


def test_t04_durable_followup_multiple_events_and_duplicate_idempotency(ctx):
    session=ctx[0];org=ctx[3].organization_id;first=poll(ctx)
    for event_id in ('E2','E3','E4'):assert add_event(ctx,first,event_id)['coalesced']
    assert not submit_durable_monitoring_job(session,organization_id=org,event_id='E3',job_id='dup')['accepted']
    observed=[]
    for expected in (first,'E2','E3','E4'):
        result=process_queued_monitoring_jobs(session,organization_id=org,
            handler=lambda job:(observed.append(job.event_id),execute_source_bound_job(session,job))[1])
        assert len(result['completed'])==1
        assert observed[-1]==expected
    assert process_queued_monitoring_jobs(session,organization_id=org,handler=lambda job:None)['status']=='idle'


def test_t04_followup_preserved_on_failure_and_rollback_integrity(ctx,monkeypatch):
    session=ctx[0];org=ctx[3].organization_id;first=poll(ctx)
    add_event(ctx,first,'E2');add_event(ctx,first,'E3')
    start_durable_monitoring_job(session,organization_id=org,job_id=first)
    fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='retry',requeue=True)
    assert json.loads(session.get(MonitoringJob,first).queued_follow_up_json)==['E2','E3']
    start_durable_monitoring_job(session,organization_id=org,job_id=first)
    from smogshift.services import monitoring
    def failure(*a,**kw):raise RuntimeError('promotion failure')
    with monkeypatch.context() as patch:
        patch.setattr(monitoring,'_promote_follow_up_events',failure)
        with pytest.raises(RuntimeError,match='promotion failure'):
            fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='terminal')
    assert session.get(MonitoringJob,first).status=='running'
    assert json.loads(session.get(MonitoringJob,first).queued_follow_up_json)==['E2','E3']
    fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='terminal')
    queued=session.scalars(select(MonitoringJob).where(MonitoringJob.status=='queued')).one()
    assert queued.event_id=='E2' and json.loads(queued.queued_follow_up_json)==['E3']


def test_t04_restart_persistence_and_organization_isolation(ctx):
    session,factory,_,prefix,*_=ctx;org=prefix.organization_id;first=poll(ctx)
    add_event(ctx,first,'E2')
    result=process_queued_monitoring_jobs(session,organization_id=org,handler=lambda job:execute_source_bound_job(session,job))
    follow=result['follow_up_jobs'][0]
    start_durable_monitoring_job(session,organization_id=org,job_id=follow);expire(session,follow)
    with factory() as restarted:
        assert process_queued_monitoring_jobs(restarted,organization_id='OTHER',handler=lambda _:True)['completed']==[]
        with pytest.raises(ValueError,match='not claimable'):
            start_durable_monitoring_job(restarted,organization_id='OTHER',job_id=follow)
        result=process_queued_monitoring_jobs(restarted,organization_id=org,handler=lambda job:execute_source_bound_job(restarted,job))
        assert result['recovered']==[follow] and result['completed']==[follow]


def test_t04_fail_durable_monitoring_job_requires_running_status(ctx):
    session=ctx[0];org=ctx[3].organization_id;first=poll(ctx)
    with pytest.raises(ValueError,match='owned'):
        fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='unclaimed')
    start_durable_monitoring_job(session,organization_id=org,job_id=first)
    fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='failure')
    with pytest.raises(ValueError,match='owned'):
        fail_durable_monitoring_job(session,organization_id=org,job_id=first,error_message='twice')


def test_migration_0005_fresh_and_upgrade_from_0004_parity(tmp_path: Path) -> None:
    """Verify 0005 upgrades both fresh DB and 0004 DB cleanly and matches ORM metadata."""
    alembic_ini = str(Path(__file__).resolve().parents[1] / "alembic.ini")
    script_loc = str(Path(__file__).resolve().parents[1] / "migrations")

    fresh_db = tmp_path / "fresh.db"
    cfg_fresh = Config(alembic_ini)
    cfg_fresh.set_main_option("script_location", script_loc)
    cfg_fresh.set_main_option("sqlalchemy.url", f"sqlite:///{fresh_db}")
    command.upgrade(cfg_fresh, "head")

    upgrade_db = tmp_path / "upgrade.db"
    cfg_up = Config(alembic_ini)
    cfg_up.set_main_option("script_location", script_loc)
    cfg_up.set_main_option("sqlalchemy.url", f"sqlite:///{upgrade_db}")
    command.upgrade(cfg_up, "0004")
    command.upgrade(cfg_up, "head")

    eng_fresh = create_sqlite_engine(f"sqlite:///{fresh_db}")
    eng_up = create_sqlite_engine(f"sqlite:///{upgrade_db}")
    meta_fresh = MetaData()
    meta_up = MetaData()
    meta_fresh.reflect(bind=eng_fresh)
    meta_up.reflect(bind=eng_up)

    with eng_fresh.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []
    with eng_up.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []

