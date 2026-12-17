"""Candidate knowledge and resumable extraction jobs."""
from alembic import op

revision="knowledge_006"
down_revision="knowledge_005"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS kb_extraction (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, run_id BIGINT NOT NULL, request_key VARCHAR(100) NOT NULL,
        status VARCHAR(20) NOT NULL, stage CHAR(1) NOT NULL, snapshot JSON NOT NULL, usage_data JSON NOT NULL,
        error VARCHAR(255), created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), finished_at DATETIME(6),
        FOREIGN KEY(run_id) REFERENCES kb_pipeline_run(id), UNIQUE(run_id,request_key), INDEX(status,id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS kb_candidate (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, extraction_id BIGINT NOT NULL, chunk_id BIGINT NOT NULL,
        kind VARCHAR(20) NOT NULL, payload JSON NOT NULL, resolution JSON, created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(extraction_id) REFERENCES kb_extraction(id), FOREIGN KEY(chunk_id) REFERENCES kb_chunk(id),
        INDEX(extraction_id,kind), INDEX(chunk_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留知识候选与来源记录")
