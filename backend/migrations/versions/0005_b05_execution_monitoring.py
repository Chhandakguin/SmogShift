"""B05 execution history, ledger transition evidence, and durable monitoring jobs.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tasks", sa.Column("scheduled_date", sa.String(16), nullable=True))
    op.add_column("tasks", sa.Column("original_demand_minutes", sa.Integer(), nullable=True))

    op.add_column("disruption_ledger", sa.Column("realized_income_gap_paise", sa.Integer(), nullable=True))
    op.add_column("disruption_ledger", sa.Column("confirmed_evidence_ref", sa.String(128), nullable=True))
    op.add_column("disruption_ledger", sa.Column("resolved_evidence_ref", sa.String(128), nullable=True))

    op.create_table(
        "task_executions",
        sa.Column("execution_id", sa.String(64), primary_key=True),
        sa.Column("organization_id", sa.String(64), sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.task_id", ondelete="CASCADE"), nullable=False),
        sa.Column("worker_id", sa.String(64), sa.ForeignKey("workers.worker_id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(64), sa.ForeignKey("candidate_plans.plan_id"), nullable=True),
        sa.Column("executed_date", sa.String(16), nullable=False),
        sa.Column("executed_minutes", sa.Integer(), nullable=False),
        sa.Column("verification_status", sa.String(32), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_task_executions_organization_id", "task_executions", ["organization_id"])
    op.create_index("ix_task_executions_task_id", "task_executions", ["task_id"])
    op.create_index("ix_task_executions_worker_id", "task_executions", ["worker_id"])

    op.create_table(
        "worker_slot_executions",
        sa.Column("slot_exec_id", sa.String(64), primary_key=True),
        sa.Column("organization_id", sa.String(64), sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
        sa.Column("worker_id", sa.String(64), sa.ForeignKey("workers.worker_id", ondelete="CASCADE"), nullable=False),
        sa.Column("plan_id", sa.String(64), sa.ForeignKey("candidate_plans.plan_id"), nullable=True),
        sa.Column("executed_date", sa.String(16), nullable=False),
        sa.Column("slot_index", sa.Integer(), nullable=False),
        sa.Column("activity_state", sa.String(32), nullable=False),
        sa.Column("location_zone_id", sa.String(64), sa.ForeignKey("work_zones.zone_id"), nullable=True),
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.task_id"), nullable=True),
        sa.Column("realized_exposure_scaled", sa.Integer(), nullable=False),
        sa.Column("earned_pay_paise", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "worker_id", "executed_date", "slot_index", name="uq_exec_worker_date_slot"),
    )
    op.create_index("ix_worker_slot_executions_organization_id", "worker_slot_executions", ["organization_id"])
    op.create_index("ix_worker_slot_executions_worker_id", "worker_slot_executions", ["worker_id"])

    op.create_table(
        "monitoring_jobs",
        sa.Column("job_id", sa.String(64), primary_key=True),
        sa.Column("organization_id", sa.String(64), sa.ForeignKey("organizations.organization_id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("queued_follow_up_json", sa.Text(), nullable=False),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "event_id", name="uq_monitor_org_event"),
    )
    op.create_index("ix_monitoring_jobs_organization_id", "monitoring_jobs", ["organization_id"])


def downgrade() -> None:
    op.drop_table("monitoring_jobs")
    op.drop_table("worker_slot_executions")
    op.drop_table("task_executions")
    op.drop_column("disruption_ledger", "resolved_evidence_ref")
    op.drop_column("disruption_ledger", "confirmed_evidence_ref")
    op.drop_column("disruption_ledger", "realized_income_gap_paise")
    op.drop_column("tasks", "original_demand_minutes")
    op.drop_column("tasks", "scheduled_date")
