"""Knowledge ingestion runs, source snapshots and cleaned chunks."""
from alembic import op

revision = "knowledge_005"
down_revision = "knowledge_004"


def upgrade():
    for table, body in {
        "pipeline_run": """space_id BIGINT NOT NULL, request_key VARCHAR(100) NOT NULL,
            snapshot JSON NOT NULL, fingerprint CHAR(64) NOT NULL, status VARCHAR(24) NOT NULL,
            finished_at DATETIME(6), UNIQUE(space_id,request_key), INDEX(status,id),
            FOREIGN KEY(space_id) REFERENCES kb_space(id)""",
        "pipeline_node": """run_id BIGINT NOT NULL, document_id BIGINT NOT NULL, stage CHAR(1) NOT NULL,
            status VARCHAR(24) NOT NULL, result JSON, started_at DATETIME(6), finished_at DATETIME(6),
            UNIQUE(run_id,document_id,stage), FOREIGN KEY(run_id) REFERENCES kb_pipeline_run(id),
            FOREIGN KEY(document_id) REFERENCES kb_document(id)""",
        "capture": """run_id BIGINT NOT NULL, document_id BIGINT NOT NULL, locator TEXT,
            storage_key VARCHAR(100) NOT NULL, sha256 CHAR(64) NOT NULL, byte_count BIGINT NOT NULL,
            FOREIGN KEY(run_id) REFERENCES kb_pipeline_run(id), FOREIGN KEY(document_id) REFERENCES kb_document(id),
            INDEX(run_id,document_id)""",
        "chunk": """capture_id BIGINT NOT NULL, seq INT NOT NULL, section VARCHAR(500), body MEDIUMTEXT NOT NULL,
            locations JSON NOT NULL, tokens INT NOT NULL, sha256 CHAR(64) NOT NULL, flags JSON NOT NULL,
            UNIQUE(capture_id,seq), INDEX(sha256), FOREIGN KEY(capture_id) REFERENCES kb_capture(id)"""
    }.items():
        op.execute(f"""CREATE TABLE IF NOT EXISTS kb_{table} (id BIGINT PRIMARY KEY AUTO_INCREMENT,
           created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), {body})
           ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("采集历史与原文证据需保留")
