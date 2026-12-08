"""Organization-scoped access to tenant-owned rows; caller supplies the established scope."""
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from smogshift.core.contracts import WageProjection
from smogshift.core.inputs import OptimizationInput
from smogshift.database.models import Base, CandidatePlan, OptimizationRun, Snapshot, WageProjectionRecord
from smogshift.services.snapshots import create_validated_snapshot, require_optimization_ready


class OrganizationRepository:
    def __init__(self, session: Session, organization_id: str):
        if not isinstance(organization_id, str) or not organization_id.strip():
            raise ValueError("Organization scope is required")
        self._session = session
        self._organization_id = organization_id

    def _query(self, model):
        if not isinstance(model, type) or not issubclass(model, Base) or not hasattr(model, "organization_id"):
            raise ValueError("Expected an organization-owned model")
        return select(model).where(model.organization_id == self._organization_id)

    def list(self, model):
        query = self._query(model)
        return self._session.scalars(query.order_by(*inspect(model).primary_key)).all()

    def get(self, model, record_id):
        query = self._query(model)
        key, = inspect(model).primary_key
        return self._session.scalars(query.where(key == record_id)).one_or_none()

    def save_input(self, snapshot_id: str, payload: dict) -> Snapshot:
        return create_validated_snapshot(self._session, snapshot_id, self._organization_id, payload)

    def ready_input(self, snapshot_id: str) -> OptimizationInput:
        snapshot = self.get(Snapshot, snapshot_id)
        if snapshot is None:
            raise LookupError("Snapshot unavailable in this organization")
        return require_optimization_ready(snapshot)

    def ready_operational_input(self, snapshot_id: str, *, now=None) -> OptimizationInput:
        from smogshift.services.snapshots import require_operational_ready
        snapshot = self.get(Snapshot, snapshot_id)
        if snapshot is None:
            raise LookupError("Snapshot unavailable in this organization")
        return require_operational_ready(self._session, snapshot, self._organization_id, now=now)

    def _plan_inputs(self, plan_id: str) -> OptimizationInput | None:
        plan = self.get(CandidatePlan, plan_id)
        if plan is None:
            raise LookupError("Plan unavailable in this organization")
        run = self.get(OptimizationRun, plan.run_id)
        query = self._query(Snapshot).where(Snapshot.content_sha256 == run.input_snapshot_hash,
                                           Snapshot.validation_status == "validated")
        snapshot = self._session.scalars(query).first()
        return require_optimization_ready(snapshot) if snapshot is not None else None

    def add_projection(self, projection_id: str, plan_id: str, projection: WageProjection) -> WageProjectionRecord:
        """Bind a known-pay projection to the frozen worker and H23 floor, in integer paise."""
        inputs = self._plan_inputs(plan_id)
        worker = next((w for w in inputs.workers if w.worker_id == projection.worker_id), None) if inputs else None
        if worker is None or worker.pay_type == "unknown" or worker.rate_paise is None or worker.guaranteed_pay_paise is None:
            raise ValueError("Known frozen pay terms are required for a projection")
        if worker.baseline_pay_paise != projection.baseline_pay_paise or projection.owed_pay_paise < worker.guaranteed_pay_paise:
            raise ValueError("Projection disagrees with the frozen baseline or owed guarantee")
        record = WageProjectionRecord(
            wage_proj_id=projection_id, organization_id=self._organization_id, plan_id=plan_id,
            worker_id=worker.worker_id, expected_pay_paise=projection.baseline_pay_paise,
            owed_pay_paise=projection.owed_pay_paise, projected_retained_pay_paise=projection.projected_pay_paise,
            potential_income_gap_paise=projection.income_loss_paise,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def plan_pay_ratios(self, plan_id: str) -> dict[str, float | None]:
        """D106 percentages require known projections for the complete frozen worker cohort."""
        inputs = self._plan_inputs(plan_id)
        unavailable = {"bpr_pct": None, "wpr_pct": None}
        if inputs is None:
            return unavailable
        baselines = {w.worker_id: w.baseline_pay_paise for w in inputs.workers}
        rows = self._session.scalars(self._query(WageProjectionRecord).where(
            WageProjectionRecord.plan_id == plan_id)).all()
        if any(w.pay_type == "unknown" or w.rate_paise is None or w.pay_terms_reference is None or w.guaranteed_pay_paise is None for w in inputs.workers):
            return unavailable
        guarantees = {w.worker_id: w.guaranteed_pay_paise for w in inputs.workers}
        if any(r.worker_id not in guarantees or r.owed_pay_paise < guarantees[r.worker_id] for r in rows):
            return unavailable
        if {r.worker_id: r.expected_pay_paise for r in rows} != baselines:
            return unavailable
        total = sum(baselines.values())
        if not total:
            return unavailable
        return {"bpr_pct": 100 * sum(r.capped_baseline_preserved_paise for r in rows) / total,
                "wpr_pct": 100 * sum(r.projected_retained_pay_paise for r in rows) / total}
