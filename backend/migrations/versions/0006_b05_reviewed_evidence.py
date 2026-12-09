"""IMP-022 reviewed evidence, scoped execution and fenced monitoring.
Historical rows remain unverified. Unsafe organization references block before DDL.
"""
from alembic import op
import sqlalchemy as sa
revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None
LINKS = {'task_executions': [('task_id', 'tasks', 'task_id', 'fk_task_exec_task_org'), ('worker_id', 'workers', 'worker_id', 'fk_task_exec_worker_org'), ('plan_id', 'candidate_plans', 'plan_id', 'fk_task_exec_plan_org')], 'worker_slot_executions': [('worker_id', 'workers', 'worker_id', 'fk_slot_exec_worker_org'), ('task_id', 'tasks', 'task_id', 'fk_slot_exec_task_org'), ('plan_id', 'candidate_plans', 'plan_id', 'fk_slot_exec_plan_org'), ('location_zone_id', 'work_zones', 'zone_id', 'fk_slot_exec_zone_org')]}

def upgrade():
    bind = op.get_bind()
    for table, links in LINKS.items():
        for col, parent, pk, name in links:
            invalid = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table} c LEFT JOIN {parent} p ON c.{col}=p.{pk} AND c.organization_id=p.organization_id WHERE c.{col} IS NOT NULL AND p.{pk} IS NULL")).scalar_one()
            if invalid:
                raise RuntimeError(f"0006 preflight: {table}.{col} has {invalid} unsafe organization references; explicit reconciliation required")
    op.execute('\nCREATE TABLE execution_reviews (\n\tevidence_id VARCHAR(64) NOT NULL, \n\torganization_id VARCHAR(64) NOT NULL, \n\trequest_json TEXT NOT NULL, \n\tprefix_json TEXT NOT NULL, \n\trecords_json TEXT NOT NULL, \n\treviewer_id VARCHAR(128) NOT NULL, \n\tevidence_reference TEXT NOT NULL, \n\treviewed_at DATETIME NOT NULL, \n\tPRIMARY KEY (evidence_id), \n\tCONSTRAINT uq_execution_review_org UNIQUE (evidence_id, organization_id), \n\tCONSTRAINT ck_execution_review_json CHECK (json_valid(request_json) AND json_valid(prefix_json) AND json_valid(records_json)), \n\tFOREIGN KEY(organization_id) REFERENCES organizations (organization_id)\n)\n\n')
    op.execute("\nCREATE TABLE intervention_authorizations (\n\tauthorization_id VARCHAR(64) NOT NULL, \n\torganization_id VARCHAR(64) NOT NULL, \n\tworker_id VARCHAR(64), \n\ttask_id VARCHAR(64), \n\tkind VARCHAR(32) NOT NULL, \n\tamount_paise INTEGER, \n\tvalid_from VARCHAR(32) NOT NULL, \n\tvalid_until VARCHAR(32) NOT NULL, \n\treviewer_id VARCHAR(128) NOT NULL, \n\tevidence_reference TEXT NOT NULL, \n\treviewed_at DATETIME NOT NULL, \n\tPRIMARY KEY (authorization_id), \n\tCONSTRAINT fk_intervention_worker_org FOREIGN KEY(worker_id, organization_id) REFERENCES workers (worker_id, organization_id), \n\tCONSTRAINT fk_intervention_task_org FOREIGN KEY(task_id, organization_id) REFERENCES tasks (task_id, organization_id), \n\tCONSTRAINT ck_intervention_kind CHECK (kind IN ('suspension_floor','suspension_additive','backlog_release')), \n\tCONSTRAINT ck_intervention_scope CHECK ((kind='backlog_release' AND task_id IS NOT NULL AND worker_id IS NULL AND amount_paise IS NULL) OR (kind!='backlog_release' AND worker_id IS NOT NULL AND task_id IS NULL AND typeof(amount_paise)='integer' AND amount_paise>=0)), \n\tFOREIGN KEY(organization_id) REFERENCES organizations (organization_id)\n)\n\n")
    op.execute('\nCREATE TABLE monitoring_sources (\n\tevent_id VARCHAR(64) NOT NULL, \n\torganization_id VARCHAR(64) NOT NULL, \n\trun_id VARCHAR(64) NOT NULL, \n\texecution_evidence_id VARCHAR(64), \n\tforecast_id VARCHAR(64) NOT NULL, \n\tdocument_id VARCHAR(64) NOT NULL, \n\trequest_json TEXT NOT NULL, \n\ttarget_json TEXT NOT NULL, \n\tsource_json TEXT NOT NULL, \n\tcreated_at DATETIME NOT NULL, \n\tPRIMARY KEY (event_id, organization_id), \n\tCONSTRAINT fk_monitor_source_run_org FOREIGN KEY(run_id, organization_id) REFERENCES optimization_runs (run_id, organization_id), \n\tCONSTRAINT fk_monitor_execution_org FOREIGN KEY(execution_evidence_id, organization_id) REFERENCES execution_reviews (evidence_id, organization_id), \n\tCONSTRAINT ck_monitor_source_json CHECK (json_valid(request_json) AND json_valid(target_json) AND json_valid(source_json)), \n\tFOREIGN KEY(organization_id) REFERENCES organizations (organization_id), \n\tFOREIGN KEY(forecast_id) REFERENCES forecast_snapshots (forecast_id), \n\tFOREIGN KEY(document_id) REFERENCES regulatory_documents (document_id)\n)\n\n')
    if bind.dialect.name == "sqlite":
        bind.exec_driver_sql("COMMIT")
        bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
        try:
            with op.batch_alter_table("forecast_snapshots") as batch:
                batch.alter_column("model_run_at", existing_type=sa.String(32), nullable=True)
        finally:
            bind.exec_driver_sql("PRAGMA foreign_keys=ON")
    else:
        with op.batch_alter_table("forecast_snapshots") as batch:
            batch.alter_column("model_run_at", existing_type=sa.String(32), nullable=True)
    for table, links in LINKS.items():
        with op.batch_alter_table(table) as batch:
            for col, parent, pk, name in links:
                batch.create_foreign_key(name,parent,[col,"organization_id"],[pk,"organization_id"])
    with op.batch_alter_table("monitoring_jobs") as batch:
        batch.add_column(sa.Column("source_event_id",sa.String(64),nullable=True))
        batch.add_column(sa.Column("lease_token",sa.String(64),nullable=True))
        batch.add_column(sa.Column("lease_expires_at",sa.DateTime(timezone=True),nullable=True))
        batch.add_column(sa.Column("result_run_id",sa.String(64),nullable=True))
        batch.create_check_constraint("ck_monitor_event_binding","source_event_id IS NULL OR source_event_id=event_id")
        batch.create_foreign_key("fk_monitor_source_org","monitoring_sources",["source_event_id","organization_id"],["event_id","organization_id"])
        batch.create_foreign_key("fk_monitor_result_org","optimization_runs",["result_run_id","organization_id"],["run_id","organization_id"])
    op.execute("CREATE TRIGGER immutable_monitor_job_source BEFORE UPDATE OF source_event_id,event_id,organization_id ON monitoring_jobs WHEN OLD.source_event_id IS NOT NULL AND (NEW.source_event_id IS NOT OLD.source_event_id OR NEW.event_id IS NOT OLD.event_id OR NEW.organization_id IS NOT OLD.organization_id) BEGIN SELECT RAISE(ABORT, 'job source binding is immutable'); END")
    op.create_index("uq_monitor_running_org","monitoring_jobs",["organization_id"],unique=True,sqlite_where=sa.text("status='running' AND lease_token IS NOT NULL"))
    for table in ("execution_reviews","intervention_authorizations","monitoring_sources"):
        for action in ("UPDATE","DELETE"):
            op.execute(f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'reviewed evidence is immutable'); END")


def downgrade():
    raise RuntimeError("0006 retains immutable evidence; restore an explicitly reconciled pre-upgrade backup")
