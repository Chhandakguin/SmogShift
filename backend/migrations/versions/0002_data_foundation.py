"""B02-C financial integrity and validated snapshots. SQLite Round 1."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    connection = op.get_bind()
    # Migration runs under BEGIN IMMEDIATE: another writer cannot race this preflight.
    populated = []
    for table, key in (("worker_pay_terms", "pay_terms_id"), ("wage_projections", "wage_proj_id"),
                       ("disruption_ledger", "event_id")):
        first = connection.exec_driver_sql(f"SELECT {key} FROM {table} ORDER BY {key} LIMIT 1").first()
        if first is not None:
            populated.append(f"{table} (first {key}: {first[0]})")
    if populated:
        raise RuntimeError("Explicit financial reconciliation required: " + ", ".join(populated))

    with op.batch_alter_table("worker_pay_terms") as batch:
        batch.add_column(sa.Column("verification_reference", sa.String(255), nullable=True))
        batch.alter_column("rate_paise", nullable=True)
        batch.alter_column("normal_paid_minutes", nullable=True)
        batch.alter_column("guaranteed_pay_paise", nullable=True)
        batch.alter_column("paid_break_policy", nullable=True)
        batch.alter_column("partial_day_policy", nullable=True)
        batch.create_check_constraint(
            "ck_term_amounts",
            "(rate_paise IS NULL OR (typeof(rate_paise) = 'integer' AND rate_paise >= 0)) AND "
            "(normal_paid_minutes IS NULL OR (typeof(normal_paid_minutes) = 'integer' AND normal_paid_minutes >= "
            "0)) AND (guaranteed_pay_paise IS NULL OR (typeof(guaranteed_pay_paise) = 'integer' AND "
            "guaranteed_pay_paise >= 0))",
        )
        batch.create_check_constraint(
            "ck_term_verified",
            "verification_status <> 'verified' OR (coalesce(length(trim(verification_reference)), 0) > 0 AND "
            "pay_type IN ('daily','hourly','salaried','piece','other') AND rate_paise IS NOT NULL AND "
            "guaranteed_pay_paise IS NOT NULL AND normal_paid_minutes > 0 AND normal_paid_minutes IS NOT NULL AND "
            "coalesce(length(trim(paid_break_policy)), 0) > 0 AND coalesce(length(trim(partial_day_policy)), 0) > "
            "0)",
        )
    with op.batch_alter_table("wage_projections") as batch:
        batch.create_unique_constraint("uq_projection_plan_worker", ["plan_id", "worker_id"])
        batch.add_column(sa.Column("capped_baseline_preserved_paise", sa.Integer(), sa.Computed("min(expected_pay_paise, projected_retained_pay_paise)"), nullable=False))
        batch.add_column(sa.Column("loss_ratio_bps", sa.Float(), sa.Computed("CASE WHEN expected_pay_paise > 0 THEN (10000.0 * potential_income_gap_paise) / expected_pay_paise END"), nullable=True))
        batch.create_check_constraint(
            "ck_projection_amounts",
            "typeof(expected_pay_paise) = 'integer' AND expected_pay_paise >= 0 AND typeof(owed_pay_paise) = "
            "'integer' AND owed_pay_paise >= 0 AND typeof(projected_retained_pay_paise) = 'integer' AND "
            "projected_retained_pay_paise >= 0 AND typeof(potential_income_gap_paise) = 'integer' AND "
            "potential_income_gap_paise >= 0",
        )
        batch.create_check_constraint(
            "ck_projection_h23_d106",
            "projected_retained_pay_paise >= owed_pay_paise AND potential_income_gap_paise = max(0, "
            "expected_pay_paise - projected_retained_pay_paise)",
        )
    with op.batch_alter_table("disruption_ledger") as batch:
        batch.alter_column("estimated_income_gap_paise", nullable=True)
        batch.create_check_constraint(
            "ck_ledger_gap",
            "estimated_income_gap_paise IS NULL OR (typeof(estimated_income_gap_paise) = 'integer' AND "
            "estimated_income_gap_paise >= 0)",
        )
    with op.batch_alter_table("snapshots") as batch:
        batch.drop_constraint("ck_snapshot_draft_only", type_="check")
        batch.create_check_constraint(
            "ck_snapshot_status",
            "validation_status = 'draft' OR (validation_status = 'validated' AND schema_version = 'v5.0' AND "
            "length(content_sha256) = 64 AND json_valid(canonical_payload_json) AND "
            "coalesce(json_extract(canonical_payload_json, '$.organization_id') = organization_id, 0))",
        )
    for operation in ("UPDATE", "DELETE"):
        op.execute(f"CREATE TRIGGER trg_snapshots_no_{operation.lower()} BEFORE {operation} ON snapshots "
                   "BEGIN SELECT RAISE(ABORT, 'Snapshots are immutable'); END;")


def downgrade() -> None:
    raise RuntimeError("Restore the pre-upgrade backup to preserve historical financial and snapshot data.")
