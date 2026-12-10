"""IMP-023 authenticated API lifecycle. Preserve 0001–0006 and historical records."""
from alembic import op
revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
CREATE TABLE api_credentials (
	token_hash VARCHAR(64) NOT NULL,
	actor_id VARCHAR(64) NOT NULL,
	organization_id VARCHAR(64) NOT NULL,
	roles_json TEXT NOT NULL,
	expires_at DATETIME NOT NULL,
	revoked BOOLEAN NOT NULL,
	PRIMARY KEY (token_hash),
	CONSTRAINT ck_api_credential CHECK (length(token_hash)=64 AND json_valid(roles_json)),
	FOREIGN KEY(organization_id) REFERENCES organizations (organization_id)
)
""")
    op.execute("""
CREATE TABLE api_snapshot_bindings (
	snapshot_id VARCHAR(64) NOT NULL,
	organization_id VARCHAR(64) NOT NULL,
	request_json TEXT NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	scenario_set_id VARCHAR(64) NOT NULL,
	parent_snapshot_id VARCHAR(64),
	intervention_id VARCHAR(64),
	hypothetical BOOLEAN NOT NULL,
	PRIMARY KEY (snapshot_id),
	CONSTRAINT fk_api_snapshot_org FOREIGN KEY(snapshot_id, organization_id) REFERENCES snapshots (snapshot_id, organization_id),
	CONSTRAINT fk_api_snapshot_parent_org FOREIGN KEY(parent_snapshot_id, organization_id) REFERENCES snapshots (snapshot_id, organization_id),
	CONSTRAINT ck_api_snapshot_request CHECK (json_valid(request_json) AND length(request_hash)=64),
	FOREIGN KEY(scenario_set_id) REFERENCES scenario_sets (scenario_set_id)
)
""")
    op.execute("""
CREATE TABLE api_jobs (
	job_id VARCHAR(64) NOT NULL,
	organization_id VARCHAR(64) NOT NULL,
	actor_id VARCHAR(64) NOT NULL,
	operation VARCHAR(32) NOT NULL,
	idempotency_key VARCHAR(128) NOT NULL,
	request_hash VARCHAR(64) NOT NULL,
	payload_json TEXT NOT NULL,
	snapshot_id VARCHAR(64),
	result_run_id VARCHAR(64),
	status VARCHAR(16) NOT NULL,
	lease_token VARCHAR(64),
	lease_expires_at DATETIME,
	attempts INTEGER NOT NULL,
	result_json TEXT NOT NULL,
	error_code VARCHAR(64),
	created_at DATETIME NOT NULL,
	updated_at DATETIME NOT NULL,
	PRIMARY KEY (job_id),
	CONSTRAINT uq_api_job_idempotency UNIQUE (organization_id, operation, idempotency_key),
	CONSTRAINT fk_api_job_snapshot_org FOREIGN KEY(snapshot_id, organization_id) REFERENCES snapshots (snapshot_id, organization_id),
	CONSTRAINT fk_api_job_result_org FOREIGN KEY(result_run_id, organization_id) REFERENCES optimization_runs (run_id, organization_id),
	CONSTRAINT ck_api_job_status CHECK (status IN ('queued','running','completed','partial','failed','cancelled')),
	CONSTRAINT ck_api_job_json CHECK (json_valid(payload_json) AND json_valid(result_json)),
	FOREIGN KEY(organization_id) REFERENCES organizations (organization_id)
)
""")
    op.execute("""
CREATE TABLE api_audit_events (
	event_id VARCHAR(64) NOT NULL,
	organization_id VARCHAR(64),
	actor_id VARCHAR(64),
	action VARCHAR(64) NOT NULL,
	target_id VARCHAR(128),
	outcome VARCHAR(32) NOT NULL,
	versions_json TEXT NOT NULL,
	created_at DATETIME NOT NULL,
	PRIMARY KEY (event_id),
	CONSTRAINT ck_api_audit_versions CHECK (json_valid(versions_json)),
	FOREIGN KEY(organization_id) REFERENCES organizations (organization_id)
)
""")
    for table in ("api_snapshot_bindings","api_audit_events"):
        for action in ("UPDATE","DELETE"):
            op.execute(f"CREATE TRIGGER immutable_{table}_{action.lower()} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT, 'API evidence is immutable'); END")
    op.execute("CREATE TRIGGER immutable_api_job_request BEFORE UPDATE OF organization_id,actor_id,operation,idempotency_key,request_hash,payload_json,snapshot_id ON api_jobs BEGIN SELECT RAISE(ABORT, 'API job request is immutable'); END")


def downgrade():
    raise RuntimeError("Restore a pre-upgrade backup; API audit evidence cannot be discarded")
