"""B03 reviewed regulatory evidence and immutable operational bindings."""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

def upgrade():
    op.execute("""
    CREATE TABLE regulatory_reviews (
        review_id VARCHAR(64) NOT NULL,
        organization_id VARCHAR(64) NOT NULL,
        site_id VARCHAR(64) NOT NULL,
        jurisdiction_id VARCHAR(64) NOT NULL,
        reviewer_id VARCHAR(128) NOT NULL,
        evidence_reference TEXT NOT NULL,
        reviewed_at DATETIME NOT NULL,
        valid_from VARCHAR(32) NOT NULL,
        valid_until VARCHAR(32) NOT NULL,
        evidence_json TEXT NOT NULL,
        source_version VARCHAR(64) NOT NULL,
        PRIMARY KEY (review_id),
        FOREIGN KEY(organization_id) REFERENCES organizations (organization_id),
        FOREIGN KEY(site_id) REFERENCES worksites (site_id)
    )
    """)
    op.execute("CREATE TRIGGER trg_regulatory_reviews_update BEFORE UPDATE ON regulatory_reviews BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")
    op.execute("CREATE TRIGGER trg_regulatory_reviews_delete BEFORE DELETE ON regulatory_reviews BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")
    op.execute("""
    CREATE TABLE regulatory_changes (
        change_id VARCHAR(64) NOT NULL,
        jurisdiction_id VARCHAR(64) NOT NULL,
        source_document_id VARCHAR(64) NOT NULL,
        affected_document_id VARCHAR(64) NOT NULL,
        relationship VARCHAR(32) NOT NULL,
        evidence_reference TEXT NOT NULL,
        PRIMARY KEY (change_id),
        CONSTRAINT ck_reg_change_kind CHECK (relationship IN ('supersedes','revokes')),
        FOREIGN KEY(source_document_id) REFERENCES regulatory_documents (document_id),
        FOREIGN KEY(affected_document_id) REFERENCES regulatory_documents (document_id)
    )
    """)
    op.execute("CREATE TRIGGER trg_regulatory_changes_update BEFORE UPDATE ON regulatory_changes BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")
    op.execute("CREATE TRIGGER trg_regulatory_changes_delete BEFORE DELETE ON regulatory_changes BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")
    op.execute("""
    CREATE TABLE operational_bindings (
        snapshot_id VARCHAR(64) NOT NULL,
        review_id VARCHAR(64) NOT NULL,
        scenario_set_id VARCHAR(64) NOT NULL,
        source_version VARCHAR(64) NOT NULL,
        PRIMARY KEY (snapshot_id),
        FOREIGN KEY(snapshot_id) REFERENCES snapshots (snapshot_id),
        FOREIGN KEY(review_id) REFERENCES regulatory_reviews (review_id),
        FOREIGN KEY(scenario_set_id) REFERENCES scenario_sets (scenario_set_id)
    )
    """)
    op.execute("CREATE TRIGGER trg_operational_bindings_update BEFORE UPDATE ON operational_bindings BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")
    op.execute("CREATE TRIGGER trg_operational_bindings_delete BEFORE DELETE ON operational_bindings BEGIN SELECT RAISE(ABORT, 'Reviewed evidence and bindings are immutable'); END;")

def downgrade():
    raise RuntimeError("Restore the pre-upgrade backup to preserve reviewed evidence")
