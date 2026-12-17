"""Knowledge publication, review threads and transactional index outbox."""
from alembic import op

revision="knowledge_007"
down_revision="knowledge_006"

TABLES={
    "entity": """space_id BIGINT NOT NULL, category VARCHAR(40) NOT NULL, identifier VARCHAR(100),
        FOREIGN KEY(space_id) REFERENCES kb_space(id), INDEX(space_id,category,identifier)""",
    "entity_alias": """entity_id BIGINT NOT NULL, alias_name VARCHAR(200) NOT NULL,
        FOREIGN KEY(entity_id) REFERENCES kb_entity(id), UNIQUE(entity_id,alias_name), INDEX(alias_name)""",
    "fact": """subject_id BIGINT NOT NULL, slot CHAR(64) NOT NULL,
        FOREIGN KEY(subject_id) REFERENCES kb_entity(id), UNIQUE(subject_id,slot)""",
    "relation": """subject_id BIGINT NOT NULL, object_id BIGINT NOT NULL, slot CHAR(64) NOT NULL,
        FOREIGN KEY(subject_id) REFERENCES kb_entity(id), FOREIGN KEY(object_id) REFERENCES kb_entity(id),
        UNIQUE(subject_id,object_id,slot)""",
    "version": """space_id BIGINT NOT NULL, kind VARCHAR(16) NOT NULL, object_id BIGINT NOT NULL,
        previous_id BIGINT, snapshot JSON NOT NULL, status VARCHAR(20) NOT NULL, visibility VARCHAR(16) NOT NULL,
        FOREIGN KEY(space_id) REFERENCES kb_space(id), FOREIGN KEY(previous_id) REFERENCES kb_version(id),
        INDEX(space_id,kind,object_id,status)""",
    "evidence": """version_id BIGINT NOT NULL, chunk_id BIGINT NOT NULL, quote TEXT NOT NULL, start_pos INT NOT NULL,
        FOREIGN KEY(version_id) REFERENCES kb_version(id), FOREIGN KEY(chunk_id) REFERENCES kb_chunk(id),
        UNIQUE(version_id,chunk_id,start_pos)""",
    "review_task": """candidate_id BIGINT UNIQUE NOT NULL, space_id BIGINT NOT NULL, status VARCHAR(24) NOT NULL,
        revision INT NOT NULL DEFAULT 1, quality JSON, version_id BIGINT, error VARCHAR(128), attempts INT DEFAULT 0,
        FOREIGN KEY(space_id) REFERENCES kb_space(id), FOREIGN KEY(candidate_id) REFERENCES kb_candidate(id),
        FOREIGN KEY(version_id) REFERENCES kb_version(id), INDEX(status,id)""",
    "audit_log": """task_id BIGINT NOT NULL, actor BIGINT NOT NULL, request_key VARCHAR(100), revision INT NOT NULL,
        action_name VARCHAR(32) NOT NULL, details JSON NOT NULL, FOREIGN KEY(task_id) REFERENCES kb_review_task(id),
        UNIQUE(task_id,request_key)""",
    "checkpoint": """thread_id VARCHAR(128) NOT NULL UNIQUE, codec VARCHAR(50) NOT NULL, contents LONGBLOB NOT NULL""",
    "index_event": """evidence_id BIGINT NOT NULL, operation VARCHAR(10) NOT NULL, collection_name VARCHAR(96) NOT NULL,
        status VARCHAR(20) NOT NULL, attempts INT DEFAULT 0, tokens INT DEFAULT 0, error VARCHAR(128),
        retry_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), features MEDIUMBLOB,
        FOREIGN KEY(evidence_id) REFERENCES kb_evidence(id), UNIQUE(evidence_id,operation,collection_name),
        INDEX(status,retry_at)"""
}


def upgrade():
    for name,body in TABLES.items():
        op.execute(f"""CREATE TABLE IF NOT EXISTS kb_{name} (id BIGINT PRIMARY KEY AUTO_INCREMENT,
            created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), {body})
            ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留正式知识与核验记录")
