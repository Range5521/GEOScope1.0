from alembic import op

revision = "keywords_002"
down_revision = "monitor_001"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS monitor_keyword_run (
        id BIGINT PRIMARY KEY AUTO_INCREMENT,
        project_id BIGINT NOT NULL,
        request_key VARCHAR(100) NOT NULL,
        model VARCHAR(120) NOT NULL,
        status VARCHAR(24) NOT NULL,
        state JSON NOT NULL,
        version INT NOT NULL DEFAULT 1,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        UNIQUE(project_id,request_key), INDEX(status,id),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留关键词历史")
