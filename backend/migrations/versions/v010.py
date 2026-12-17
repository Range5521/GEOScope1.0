"""Agent 1007 durable batches and traceable inputs."""
from alembic import op

revision = "content_010"
down_revision = "content_009"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS content_reference (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL,
        brand_id BIGINT NOT NULL, owner_id BIGINT NOT NULL, origin VARCHAR(24) NOT NULL,
        sample_id BIGINT, title VARCHAR(300) NOT NULL, url TEXT, cited BOOLEAN,
        excerpt TEXT, digest CHAR(64) NOT NULL, created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id), FOREIGN KEY(brand_id) REFERENCES monitor_brand(id),
        UNIQUE(owner_id,project_id,brand_id,digest)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_batch (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, project_id BIGINT NOT NULL, owner_id BIGINT NOT NULL,
        brand_id BIGINT NOT NULL, request_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL,
        fingerprint CHAR(64) NOT NULL, created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id), FOREIGN KEY(brand_id) REFERENCES monitor_brand(id),
        UNIQUE(owner_id,project_id,request_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_job (
        task_id BIGINT PRIMARY KEY, batch_id BIGINT NOT NULL, input_json JSON NOT NULL,
        node VARCHAR(32) NOT NULL, attempt INT DEFAULT 0, lease_until DATETIME(6),
        message TEXT, trace JSON NOT NULL, result_json JSON, tokens INT DEFAULT 0,
        FOREIGN KEY(task_id) REFERENCES content_generation_task(id),
        FOREIGN KEY(batch_id) REFERENCES content_batch(id), INDEX(lease_until)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("请备份并保留内容批次、来源和证据")
