"""B06 isolated worker execution using accepted solver and service interfaces."""
import json
from datetime import datetime, timezone
from sqlalchemy import select
from smogshift.database import create_sqlite_engine, create_session_factory
from smogshift.database.models import ApiJob, ApiSnapshotBinding, RegulatoryDocument, Worksite
from smogshift.api.jobs import fence, finish
from smogshift.api.security import Principal, ApiError
from smogshift.api.workflows import bound_snapshot, scenario_mapping, create_snapshot
from smogshift.solver.cpsat_model import solve
from smogshift.solver.persistence import filter_and_persist_pareto
from smogshift.services.interventions import evaluate_counterfactual_intervention
from smogshift.api.contracts import InterventionRequest


def execute_claim(session_factory,job_id,token,*,regulatory_transport=None):
    """Worker-only entry point; all final writes are in one lease-fenced transaction."""
    with session_factory() as session:
        job=session.get(ApiJob,job_id)
        if job is None or job.status!="running" or job.lease_token!=token:
            return
        actor=Principal(job.actor_id,job.organization_id,frozenset())
        payload=json.loads(job.payload_json)
        operation=job.operation
        try:
            if operation=="regulatory_refresh":
                from smogshift.services.regulatory import fetch_caqm_document, extract_document_text
                site=session.get(Worksite,payload["site_id"])
                doc=session.get(RegulatoryDocument,payload["document_id"])
                if site is None or site.organization_id!=actor.organization_id or doc is None or doc.jurisdiction_id!=site.jurisdiction_id:
                    raise ValueError("Regulatory refresh scope mismatch")
                url,old_hash=doc.official_url,doc.document_hash
                session.rollback()  # Never hold a DB transaction across external HTTP.
                fetched=fetch_caqm_document(url,transport=regulatory_transport)
                content=extract_document_text(fetched["content_bytes"])
                fence(session,job_id,token)
                current=session.get(RegulatoryDocument,payload["document_id"],populate_existing=True)
                if current is None or current.official_url!=url or current.document_hash!=old_hash:
                    raise ValueError("Regulatory source changed during retrieval")
                if fetched["document_hash"]!=old_hash:
                    from sqlalchemy import update
                    from smogshift.database.models import CandidatePlan
                    session.execute(update(CandidatePlan).where(CandidatePlan.organization_id==actor.organization_id)
                        .values(pareto_status="stale_invalidated"))
                finish(session,job_id,token,status="completed",result={"document_id":payload["document_id"],
                    "official_url":url,"previous_hash":old_hash,"retrieved_hash":fetched["document_hash"],
                    "retrieved_at":fetched["retrieved_at"].isoformat(),"verification_status":"pending",
                    "text_excerpt":content[:16000],"changed":fetched["document_hash"]!=old_hash})
                return

            _,binding,request=bound_snapshot(session,job.snapshot_id,actor)
            scenario_set_id=binding.scenario_set_id
            source_snapshot_id=job.snapshot_id
            mapping=scenario_mapping(session,scenario_set_id)
            session.rollback()
            if operation=="optimization":
                started=datetime.now(timezone.utc)
                execution=solve(request)
                statuses=[s.status for a in execution.target_attempts for s in a.stages]
                if not execution.candidates_for_validation:
                    finish(session,job_id,token,status="failed",error="no_validated_candidate",
                        result={"solver_statuses":statuses,"solver_result_status":execution.status})
                    return
                fence(session,job_id,token)
                # Recheck pinned content/coefficients after solving before accepting any writes.
                _,_,current=bound_snapshot(session,source_snapshot_id,actor)
                if current.fingerprint!=request.fingerprint:
                    raise ValueError("Snapshot changed while solving")
                targets=tuple({c.target.model_dump_json():c.target for c in execution.candidates_for_validation}.values())
                result=filter_and_persist_pareto(session,organization_id=actor.organization_id,run_id=job_id,
                    forecast_snapshot_id=request.materialize()[0].forecast_reference,scenario_set_id=scenario_set_id,
                    scenario_ids_by_name=mapping,request=request,candidates=execution.candidates_for_validation,
                    targets=targets,execution=execution,execution_started_at=started)
                accepted=result["persisted_plan_ids"]
                status=("partial" if result["rejected"] or any(s in {"UNKNOWN","FEASIBLE"} for s in statuses) else "completed") if accepted else "failed"
                finish(session,job_id,token,status=status,run_id=job_id,error=None if accepted else "no_validated_candidate",
                    result={"solver_statuses":statuses,"plan_ids":accepted,"simulation_only":True,"recommendation":None})
            elif operation=="intervention":
                intervention=InterventionRequest.model_validate_json(json.dumps(payload))
                result=evaluate_counterfactual_intervention(request,intervention.target,session=session,
                    **intervention.model_dump(exclude={"snapshot_id","confirmed","target"}))
                if result.counterfactual_validated is None or result.counterfactual_request is None:
                    raise ValueError("No independently validated intervention candidate")
                session.rollback()
                fence(session,job_id,token)
                child=create_snapshot(session,actor,result.counterfactual_request,scenario_set_id,
                    parent=source_snapshot_id,intervention_id=job_id)
                finish(session,job_id,token,status="completed",result={"hypothetical":True,"approval_eligible":False,
                    "parent_snapshot_id":source_snapshot_id,"snapshot_id":child.snapshot_id,
                    "candidate":json.loads(result.counterfactual_validated.candidate_json),
                    "request_hash":result.counterfactual_validated.request_hash,"metric_deltas":result.metric_deltas,
                    "recommendation":None})
            else:
                raise ValueError("Unsupported job operation")
        except Exception as exc:
            session.rollback()
            # No private records or exception payloads are exposed through polling.
            code="validation_failed" if isinstance(exc,(ValueError,ApiError)) else "execution_failed"
            try:
                finish(session,job_id,token,status="failed",error=code)
            except ApiError:
                session.rollback()  # Cancelled/reclaimed owner cannot publish any outcome.


def child_main(database_url,job_id,token):
    engine=create_sqlite_engine(database_url)
    try: execute_claim(create_session_factory(engine),job_id,token)
    finally: engine.dispose()
