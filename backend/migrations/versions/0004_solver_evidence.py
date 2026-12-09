"""B04: preserve stage precision and immutable request/policy/source evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    # Existing rows retain unknown metadata; no historical evidence is fabricated.
    with op.batch_alter_table("solver_stage_results") as batch:
        batch.drop_constraint("ck_stage_status", type_="check")
        batch.create_check_constraint("ck_stage_status",
            "solver_status IN ('OPTIMAL','FEASIBLE','INFEASIBLE','UNKNOWN','MODEL_INVALID','SKIPPED')")
        batch.add_column(sa.Column("stage_name", sa.String(32), nullable=True))
        batch.add_column(sa.Column("direction", sa.String(3), nullable=True))
        batch.add_column(sa.Column("detail", sa.Text(), nullable=True))
        batch.add_column(sa.Column("elapsed_seconds", sa.Float(), nullable=True))
        batch.alter_column("proven_bound", existing_type=sa.Integer(), type_=sa.Float())
        batch.create_check_constraint("ck_stage_direction", "direction IS NULL OR direction IN ('min','max')")
    op.create_table("solver_run_bindings",
        sa.Column("run_id", sa.String(64), primary_key=True),
        sa.Column("organization_id", sa.String(64), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("request_json", sa.Text(), nullable=False),
        sa.Column("engine_version", sa.String(32), nullable=False),
        sa.Column("ortools_version", sa.String(32), nullable=False),
        sa.Column("source_json", sa.Text(), nullable=False),
        sa.Column("evidence_json", sa.Text(), nullable=False),
        sa.Column("persisted_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["run_id","organization_id"],
            ["optimization_runs.run_id","optimization_runs.organization_id"], name="fk_solver_binding_run_org"),
        sa.CheckConstraint("json_valid(request_json) AND json_valid(source_json) AND json_valid(evidence_json)",
                           name="ck_solver_binding_json"))
    for action in ("UPDATE","DELETE"):
        op.execute(f"""CREATE TRIGGER trg_solver_binding_{action.lower()} BEFORE {action}
            ON solver_run_bindings BEGIN SELECT RAISE(ABORT, 'Solver bindings are immutable'); END""")
        op.execute(f"""CREATE TRIGGER trg_bound_run_{action.lower()} BEFORE {action}
            ON optimization_runs WHEN EXISTS (SELECT 1 FROM solver_run_bindings WHERE run_id=OLD.run_id)
            BEGIN SELECT RAISE(ABORT, 'Bound solver runs are immutable'); END""")
    op.execute("""CREATE TRIGGER trg_solver_binding_match BEFORE INSERT ON solver_run_bindings
        WHEN NOT EXISTS (SELECT 1 FROM optimization_runs r WHERE r.run_id=NEW.run_id
            AND r.organization_id=NEW.organization_id AND r.input_snapshot_hash=NEW.request_hash
            AND r.mode=json_extract(NEW.request_json,'$.mode')
            AND r.random_seed=json_extract(NEW.request_json,'$.seed')
            AND r.solver_version=NEW.engine_version)
        BEGIN SELECT RAISE(ABORT, 'Solver request binding mismatch'); END""")


def downgrade():
    raise RuntimeError("Restore the pre-0004 backup; do not discard persisted solver evidence")

