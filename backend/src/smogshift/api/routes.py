"""Authenticated B06 routes. All heavy solves are queued for the isolated worker."""
import base64
import binascii
import csv
import io
import json
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy import select

from smogshift.database.models import (ApiJob, ApiSnapshotBinding, CandidatePlan, RegulatoryDocument,
    RegulatoryReview, RegulatoryRule, Snapshot, Task, WageProjectionRecord, Worksite)
from smogshift.database.repository import OrganizationRepository
from smogshift.services import imports
from smogshift.services.regulatory_review import record_review
from smogshift.solver.contracts import SolveRequest
from .contracts import (ImportRequest, ImportResponse, SnapshotRequest, SnapshotResponse, RunRequest,
    JobResponse, PlansResponse, ValidationResponse, ApprovalRequest, WageResponse, WageRow,
    RegulatoryReviewRequest, ReviewResponse, RefreshRequest, InterventionRequest, ErrorResponse,
    RegulatoryDocumentResponse, RegulatoryRuleResponse, RegulatoryEvidenceResponse, IdentityResponse)
from .security import ApiError, audit, db_session, require_roles, scoped
from .workflows import create_snapshot, bound_snapshot, validated_plan, plan_response
from .jobs import enqueue, job_response, finish

router=APIRouter(responses={code:{"model":ErrorResponse} for code in (401,403,404,409,413,422,429)})
read=require_roles("supervisor","reviewer","approver")
write=require_roles("supervisor")
review=require_roles("reviewer")
approve=require_roles("approver")


@router.post("/imports/validate",response_model=ImportResponse,tags=["Imports"])
def validate_import(body: ImportRequest,actor=Depends(write),session=Depends(db_session)):
    suffix=Path(body.filename).suffix.lower()
    if suffix not in {".csv",".xlsx"}:
        raise ApiError(422,"unsupported_file_type","Only CSV and XLSX imports are supported")
    try:
        content=base64.b64decode(body.content_base64,validate=True)
    except (ValueError,binascii.Error):
        raise ApiError(422,"invalid_encoding","Import content must be valid base64") from None
    if not content or len(content)>2_000_000:
        raise ApiError(413,"file_size","Import must contain 1–2,000,000 bytes")
    if suffix==".csv":
        reader=csv.reader(io.StringIO(content.decode("utf-8-sig")))
        columns=next(reader,[])
        if not columns or any(not c.strip() for c in columns) or len(columns)!=len(set(columns)):
            raise ApiError(422,"invalid_columns","Import column names must be distinct nonempty strings")
        for index,_ in enumerate(reader):
            if index>=5000: raise ApiError(422,"import_shape","Import exceeds 5,000 rows")
    if suffix==".xlsx":
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                entries=archive.infolist()
                if len(entries)>2000 or sum(e.file_size for e in entries)>20_000_000:
                    raise ApiError(413,"expanded_file_size","Expanded spreadsheet exceeds limits")
                if any("vbaProject" in e.filename or "externalLinks/" in e.filename for e in entries):
                    raise ApiError(422,"active_spreadsheet","Macros and external workbook links are not accepted")
        except zipfile.BadZipFile:
            raise ApiError(422,"invalid_spreadsheet","Invalid XLSX archive") from None
        from openpyxl import load_workbook
        workbook=load_workbook(io.BytesIO(content),read_only=True,data_only=True,keep_links=False)
        try:
            sheet=workbook.active
            if sheet.max_row>5001 or sheet.max_column>100:
                raise ApiError(422,"import_shape","Spreadsheet exceeds row/column limits")
            columns=list(next(sheet.iter_rows(max_row=1,values_only=True)))
            if any(not isinstance(c,str) or not c.strip() for c in columns) or len(columns)!=len(set(columns)):
                raise ApiError(422,"invalid_columns","Import column names must be distinct nonempty strings")
        finally: workbook.close()
    with tempfile.TemporaryDirectory(prefix="smogshift-import-") as directory:
        path=Path(directory)/("upload"+suffix)
        path.write_bytes(content)
        frame=imports.load_tabular_file(path)
    if len(frame)>5000 or len(frame.columns)>100 or len(set(frame.columns))!=len(frame.columns):
        raise ApiError(422,"import_shape","Import exceeds row/column limits or has duplicate columns")
    kind="task" if body.kind=="backlog" else body.kind
    mapping=body.mapping or imports.propose_column_mapping(list(frame.columns),kind=kind)
    token=imports.mapping_review_token(list(frame.columns),mapping)
    if not body.confirmed:
        preview=frame.head(20).astype(object).where(frame.head(20).notna(),None).to_dict(orient="records")
        return ImportResponse(status="review_required",mapping=mapping,review_token=token,rows=preview)
    validate=imports.validate_worker_import if kind=="worker" else imports.validate_task_import
    rows=validate(frame,confirmed=True,mapping=mapping,review_token=body.review_token)
    if body.kind=="backlog":
        from datetime import date
        reviewed_frame=frame.rename(columns=mapping)
        if "scheduled_date" not in reviewed_frame.columns:
            raise ApiError(422,"backlog_date_required","Every backlog task requires a scheduled date")
        for row,scheduled_date in zip(rows,reviewed_frame["scheduled_date"],strict=True):
            if not isinstance(scheduled_date,str):
                raise ApiError(422,"backlog_date_required","Every backlog task requires a scheduled date")
            row["scheduled_date"]=date.fromisoformat(scheduled_date).isoformat()
    audit(session,actor,"import.validated",versions={"mapping":token,"kind":body.kind,"row_count":len(rows)})
    session.commit()
    return ImportResponse(status="validated",mapping=mapping,review_token=token,rows=rows)


@router.post("/planning/snapshots",response_model=SnapshotResponse,status_code=201,tags=["Planning"])
def snapshots(body: SnapshotRequest,actor=Depends(write),session=Depends(db_session)):
    if body.budget.total_seconds>30:
        raise ApiError(422,"budget_limit","The API reference solve budget is at most 30 seconds")
    request=SolveRequest.bind(body.inputs,body.policy,mode=body.mode,seed=body.seed,budget=body.budget,max_targets=body.max_targets)
    if body.execution_prefix is not None:
        request=request.with_execution_prefix(body.execution_prefix)
    snapshot=create_snapshot(session,actor,request,body.scenario_set_id)
    session.commit()
    return SnapshotResponse(snapshot_id=snapshot.snapshot_id,content_sha256=snapshot.content_sha256,request_hash=request.fingerprint)


@router.get("/planning/snapshots/{snapshot_id}",response_model=SnapshotResponse,tags=["Planning"])
def get_snapshot(snapshot_id: str,actor=Depends(read),session=Depends(db_session)):
    snapshot,binding,request=bound_snapshot(session,snapshot_id,actor)
    return SnapshotResponse(snapshot_id=snapshot_id,content_sha256=snapshot.content_sha256,
        request_hash=request.fingerprint,hypothetical=binding.hypothetical)


@router.post("/planning/runs",response_model=JobResponse,status_code=202,tags=["Planning"])
def runs(body: RunRequest,idempotency_key: str=Header(alias="Idempotency-Key"),actor=Depends(write),session=Depends(db_session)):
    _,binding,_=bound_snapshot(session,body.snapshot_id,actor)
    if binding.hypothetical:
        raise ApiError(409,"hypothetical_snapshot","Hypothetical snapshots cannot enter the normal planning workflow")
    return job_response(enqueue(session,actor,"optimization",body.model_dump(),idempotency_key,body.snapshot_id))


@router.get("/planning/runs/{job_id}",response_model=JobResponse,tags=["Planning"])
def get_run(job_id: str,actor=Depends(read),session=Depends(db_session)):
    job=scoped(session,ApiJob,"job_id",job_id,actor)
    if job.operation=="intervention" and job.status=="completed":
        from smogshift.solver.contracts import Candidate
        from smogshift.solver.validator import validate_candidate
        result=json.loads(job.result_json)
        _,binding,request=bound_snapshot(session,result["snapshot_id"],actor)
        candidate=Candidate.model_validate_json(json.dumps(result["candidate"]))
        report=validate_candidate(request,candidate,expected_target=candidate.target)
        if not binding.hypothetical or binding.intervention_id!=job.job_id or not report.is_valid:
            raise ApiError(409,"candidate_invalid","Hypothetical result failed independent validation")
    return job_response(job)


@router.post("/planning/runs/{job_id}/cancel",response_model=JobResponse,tags=["Planning"])
def cancel_run(job_id: str,actor=Depends(write),session=Depends(db_session)):
    from sqlalchemy import update
    job=scoped(session,ApiJob,"job_id",job_id,actor)
    if job.status not in {"queued","running"}:
        raise ApiError(409,"job_terminal","Completed jobs cannot be cancelled")
    count=session.execute(update(ApiJob).where(ApiJob.job_id==job_id,ApiJob.organization_id==actor.organization_id,
        ApiJob.status.in_(["queued","running"])).values(status="cancelled",lease_token=None,lease_expires_at=None,
        updated_at=datetime.now(timezone.utc))).rowcount
    if count!=1:
        raise ApiError(409,"job_terminal","Job completed before cancellation")
    audit(session,actor,"job.cancelled",job_id);session.commit();session.refresh(job)
    return job_response(job)


@router.get("/planning/runs/{job_id}/plans",response_model=PlansResponse,tags=["Plans"])
def plans(job_id: str,actor=Depends(read),session=Depends(db_session)):
    job=scoped(session,ApiJob,"job_id",job_id,actor)
    if job.status not in {"completed","partial"} or not job.result_run_id:
        return PlansResponse(job_id=job_id,plans=[])
    ids=session.scalars(select(CandidatePlan.plan_id).where(CandidatePlan.organization_id==actor.organization_id,
        CandidatePlan.run_id==job.result_run_id,CandidatePlan.validation_status=="validated_simulation").order_by(CandidatePlan.plan_id)).all()
    return PlansResponse(job_id=job_id,plans=[plan_response(session,plan_id,actor) for plan_id in ids])


@router.post("/plans/{plan_id}/validate",response_model=ValidationResponse,tags=["Plans"])
def validate_plan(plan_id: str,actor=Depends(review),session=Depends(db_session)):
    plan,request,_=validated_plan(session,plan_id,actor)
    audit(session,actor,"plan.revalidated",plan_id,versions={"request":request.fingerprint})
    session.commit()
    return ValidationResponse(plan_id=plan_id,valid=True,violations=[])


@router.post("/plans/{plan_id}/approve",response_model=ValidationResponse,tags=["Plans"])
def approve_plan(plan_id: str,body: ApprovalRequest,actor=Depends(approve),session=Depends(db_session)):
    # The accepted engine emits simulation-only candidates. Authentication cannot promote them.
    plan,request,_=validated_plan(session,plan_id,actor)
    code="stale_request" if body.expected_request_hash!=request.fingerprint else "simulation_only"
    audit(session,actor,"plan.approval",plan_id,"denied",{"request":request.fingerprint})
    session.commit()
    raise ApiError(409,code,"Operational approval is blocked for simulation or stale candidates")


@router.get("/plans/{plan_id}/wageshield",response_model=WageResponse,tags=["WageShield"])
def wages(plan_id: str,actor=Depends(read),session=Depends(db_session)):
    plan,request,candidate=validated_plan(session,plan_id,actor)
    inputs,_=request.materialize()
    rows=session.scalars(select(WageProjectionRecord).where(WageProjectionRecord.organization_id==actor.organization_id,
        WageProjectionRecord.plan_id==plan_id).order_by(WageProjectionRecord.worker_id)).all()
    if {r.worker_id for r in rows}!={w.worker_id for w in inputs.workers}:
        raise ApiError(409,"financial_evidence_invalid","Wage projection cohort is incomplete")
    workers={w.worker_id:w for w in inputs.workers}
    for row in rows:
        worker=workers[row.worker_id]
        if (row.expected_pay_paise,row.owed_pay_paise,row.projected_retained_pay_paise,row.capped_baseline_preserved_paise)!=(
            worker.baseline_pay_paise,worker.guaranteed_pay_paise,candidate.actual_pay_paise[row.worker_id],candidate.capped_pay_paise[row.worker_id]):
            raise ApiError(409,"financial_evidence_invalid","Persisted earnings differ from validated accounting")
    ratios=OrganizationRepository(session,actor.organization_id).plan_pay_ratios(plan_id)
    return WageResponse(plan_id=plan_id,projections=[WageRow(**{field:getattr(r,field) for field in WageRow.model_fields}) for r in rows],**ratios)


@router.get("/regulations/evidence",response_model=RegulatoryEvidenceResponse,tags=["Regulatory evidence"])
def regulatory_evidence(site_id: str,actor=Depends(review),session=Depends(db_session)):
    site=scoped(session,Worksite,"site_id",site_id,actor)
    documents=session.scalars(select(RegulatoryDocument).where(RegulatoryDocument.jurisdiction_id==site.jurisdiction_id)
        .order_by(RegulatoryDocument.document_id)).all()
    rules=session.scalars(select(RegulatoryRule).where(RegulatoryRule.document_id.in_([d.document_id for d in documents]))
        .order_by(RegulatoryRule.rule_id)).all()
    reviews=session.scalars(select(RegulatoryReview).where(RegulatoryReview.organization_id==actor.organization_id,
        RegulatoryReview.site_id==site_id).order_by(RegulatoryReview.reviewed_at.desc()).limit(20)).all()
    return RegulatoryEvidenceResponse(site_id=site_id,
        documents=[RegulatoryDocumentResponse(**{f:getattr(d,f) for f in RegulatoryDocumentResponse.model_fields}) for d in documents],
        rules=[RegulatoryRuleResponse(**{f:getattr(r,f) for f in RegulatoryRuleResponse.model_fields}) for r in rules],
        reviews=[ReviewResponse(review_id=r.review_id,source_version=r.source_version) for r in reviews])


@router.post("/regulations/reviews",response_model=ReviewResponse,status_code=201,tags=["Regulatory evidence"])
def regulatory_review(body: RegulatoryReviewRequest,actor=Depends(review),session=Depends(db_session)):
    site=scoped(session,Worksite,"site_id",body.site_id,actor)
    for task_id in body.coverage:
        task=scoped(session,Task,"task_id",task_id,actor)
        if task.site_id!=site.site_id:
            raise ApiError(422,"review_scope","Task is outside the reviewed site")
    # Explicit transaction surrounds the service savepoint and audit write.
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")
    for document_id,expected_hash in body.document_hashes.items():
        document=session.get(RegulatoryDocument,document_id,populate_existing=True)
        if document is None or document.jurisdiction_id!=site.jurisdiction_id or document.document_hash!=expected_hash:
            raise ApiError(409,"regulatory_source_changed","Reviewed document hash or jurisdiction changed")
        # S03: tenant reviewers must not mutate shared RegulatoryDocument.verification_status;
        # their authority is the organization-scoped RegulatoryReview recorded below.
    session.flush()
    row=record_review(session,review_id=uuid4().hex,organization_id=actor.organization_id,site_id=site.site_id,
        jurisdiction_id=site.jurisdiction_id,reviewer_id=actor.actor_id,reviewed_at=datetime.now(timezone.utc),
        **body.model_dump(exclude={"site_id"}))
    audit(session,actor,"regulatory.reviewed",row.review_id,versions={"regulatory":row.source_version})
    session.commit()
    return ReviewResponse(review_id=row.review_id,source_version=row.source_version)


@router.post("/regulations/refresh",response_model=JobResponse,status_code=202,tags=["Regulatory evidence"])
def refresh(body: RefreshRequest,idempotency_key: str=Header(alias="Idempotency-Key"),actor=Depends(review),session=Depends(db_session)):
    site=scoped(session,Worksite,"site_id",body.site_id,actor)
    doc=session.get(RegulatoryDocument,body.document_id)
    if doc is None or doc.jurisdiction_id!=site.jurisdiction_id:
        raise ApiError(404,"not_found","Official document not found in site jurisdiction")
    return job_response(enqueue(session,actor,"regulatory_refresh",body.model_dump(),idempotency_key))


@router.post("/interventions/evaluate",response_model=JobResponse,status_code=202,tags=["Interventions"])
def intervention(body: InterventionRequest,idempotency_key: str=Header(alias="Idempotency-Key"),actor=Depends(write),session=Depends(db_session)):
    _,binding,request=bound_snapshot(session,body.snapshot_id,actor)
    if binding.hypothetical:
        raise ApiError(409,"hypothetical_parent","Use an original snapshot as intervention parent")
    return job_response(enqueue(session,actor,"intervention",body.model_dump(mode="json"),idempotency_key,body.snapshot_id))


@router.get("/identity/profile", response_model=IdentityResponse, tags=["Identity"])
def identity_profile(actor=Depends(read)):
    """Return actual authenticated actor identity, organization and assigned roles."""
    return IdentityResponse(actor_id=actor.actor_id, organization_id=actor.organization_id, roles=sorted(actor.roles))
