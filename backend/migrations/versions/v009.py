"""Manual drafts, immutable revisions and synchronous task receipts."""
from alembic import op

revision = "content_009"
down_revision = "knowledge_008"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS content_article (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, owner_id BIGINT NOT NULL,
        project_id BIGINT NOT NULL, brand_id BIGINT NOT NULL, question_id BIGINT,
        current_version_id BIGINT, status VARCHAR(24) NOT NULL DEFAULT 'draft',
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id),
        FOREIGN KEY(brand_id) REFERENCES monitor_brand(id),
        FOREIGN KEY(question_id) REFERENCES monitor_question(id),
        INDEX(owner_id,project_id,updated_at,id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_version (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, article_id BIGINT NOT NULL,
        revision INT NOT NULL, parent_id BIGINT, restored_from BIGINT,
        title VARCHAR(200) NOT NULL, body_md MEDIUMTEXT NOT NULL,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(article_id) REFERENCES content_article(id),
        FOREIGN KEY(parent_id) REFERENCES content_version(id),
        FOREIGN KEY(restored_from) REFERENCES content_version(id),
        UNIQUE(article_id,revision)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_generation_task (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, owner_id BIGINT NOT NULL,
        project_id BIGINT NOT NULL, request_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL,
        fingerprint CHAR(64) NOT NULL, mode VARCHAR(24) NOT NULL,
        status VARCHAR(24) NOT NULL, version_id BIGINT,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id),
        FOREIGN KEY(version_id) REFERENCES content_version(id),
        UNIQUE(owner_id,project_id,request_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留内容资产和版本记录，请先备份并按文档回退应用")
