"""Usage ledger and query embeddings. Only digests, IDs and metering survive."""
from alembic import op

revision="knowledge_008"
down_revision="knowledge_007"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS kb_query (
        id BIGINT PRIMARY KEY AUTO_INCREMENT,space_id BIGINT NOT NULL,request_key VARCHAR(100) NOT NULL,
        fingerprint CHAR(64) NOT NULL,snapshot_hash CHAR(64) NOT NULL,status VARCHAR(16) NOT NULL,
        result JSON,created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(space_id) REFERENCES kb_space(id), UNIQUE(space_id,request_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS kb_query_vector (
        space_id BIGINT NOT NULL,cache_key CHAR(64) NOT NULL,features MEDIUMBLOB NOT NULL,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(space_id) REFERENCES kb_space(id),PRIMARY KEY(space_id,cache_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留问答用量与索引记录")
