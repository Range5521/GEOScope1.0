"""Independent brand libraries and immutable source revisions."""
from alembic import op

revision = "knowledge_004"
down_revision = "diagnosis_003"

TABLES = {
    "space": """owner_id BIGINT NOT NULL DEFAULT 1, name VARCHAR(150) NOT NULL,
        brand VARCHAR(100) NOT NULL, request_key VARCHAR(100) NOT NULL,
        UNIQUE(owner_id,request_key), UNIQUE(owner_id,name)""",
    "space_project": """space_id BIGINT NOT NULL, project_id BIGINT NOT NULL UNIQUE,
        FOREIGN KEY(space_id) REFERENCES kb_space(id), FOREIGN KEY(project_id) REFERENCES monitor_project(id)""",
    "source": """space_id BIGINT NOT NULL, kind VARCHAR(16) NOT NULL,
        title VARCHAR(255) NOT NULL, locator TEXT, identity_hash CHAR(64) NOT NULL,
        FOREIGN KEY(space_id) REFERENCES kb_space(id), UNIQUE(space_id,identity_hash)""",
    "document": """source_id BIGINT NOT NULL, version INT NOT NULL, original_name VARCHAR(255),
        storage_key VARCHAR(100), sha256 CHAR(64), byte_count BIGINT NOT NULL,
        visibility VARCHAR(16) NOT NULL, allow_llm BOOLEAN NOT NULL, allow_embedding BOOLEAN NOT NULL,
        status VARCHAR(24) NOT NULL, FOREIGN KEY(source_id) REFERENCES kb_source(id),
        UNIQUE(source_id,version), INDEX(sha256)""",
    "submission": """space_id BIGINT NOT NULL, request_key VARCHAR(100) NOT NULL,
        fingerprint CHAR(64) NOT NULL, document_id BIGINT NOT NULL,
        FOREIGN KEY(space_id) REFERENCES kb_space(id), FOREIGN KEY(document_id) REFERENCES kb_document(id),
        UNIQUE(space_id,request_key)"""
}


def upgrade():
    for name, body in TABLES.items():
        op.execute(f"""CREATE TABLE IF NOT EXISTS kb_{name} (id BIGINT PRIMARY KEY AUTO_INCREMENT,
             created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), {body})
             ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("知识库原始资料不自动删除")
