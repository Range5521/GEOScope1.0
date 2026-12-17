"""Phase 6. Durable schedule, confirmation audit and publication receipts."""
from alembic import op

revision = "content_014"
down_revision = "content_013"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS publish_task (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, article_id BIGINT NOT NULL, platform VARCHAR(24) NOT NULL,
        variant_id BIGINT NOT NULL, variant_revision INT NOT NULL, fingerprint CHAR(64) NOT NULL,
        due_at DATETIME(6) NOT NULL, wake_at DATETIME(6), status VARCHAR(32) NOT NULL,
        revision INT NOT NULL DEFAULT 1, account_id BIGINT, reservation_key VARCHAR(100),
        approval_hash CHAR(64), message VARCHAR(500), created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
        UNIQUE(article_id,platform), INDEX(wake_at,status),
        FOREIGN KEY(article_id) REFERENCES content_article(id),
        FOREIGN KEY(variant_id,variant_revision) REFERENCES content_variant_version(variant_id,revision),
        FOREIGN KEY(account_id) REFERENCES publish_account(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_event (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, task_id BIGINT NOT NULL, action VARCHAR(32) NOT NULL,
        request_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL, fingerprint CHAR(64) NOT NULL,
        status VARCHAR(32) NOT NULL, account_id BIGINT, detail JSON NOT NULL,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        UNIQUE(task_id,request_key), FOREIGN KEY(task_id) REFERENCES publish_task(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_record (
        task_id BIGINT PRIMARY KEY, platform VARCHAR(24) NOT NULL, work_id VARCHAR(100) NOT NULL,
        url VARCHAR(512) NOT NULL, account_id BIGINT NOT NULL, author_id VARCHAR(128) NOT NULL,
        verified_by BIGINT NOT NULL, published_at DATETIME(6) NOT NULL, verified_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        UNIQUE(platform,work_id),FOREIGN KEY(task_id) REFERENCES publish_task(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留发布任务与历史回执，回退前请备份")
