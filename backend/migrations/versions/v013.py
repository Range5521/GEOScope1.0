"""Platform settings, shared identities, ordered pools and durable reservations."""
from alembic import op

revision = "content_013"
down_revision = "content_012"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS publish_account (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, owner_id BIGINT NOT NULL, platform VARCHAR(24) NOT NULL,
        external_id VARCHAR(128) NOT NULL, name VARCHAR(80) NOT NULL, quota INT NOT NULL,
        enabled BOOLEAN NOT NULL DEFAULT TRUE, auth_mode VARCHAR(16) NOT NULL DEFAULT 'manual',
        verified_at DATETIME(6), expires_at DATETIME(6), created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        UNIQUE(owner_id,platform,external_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_account_pool (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,owner_id BIGINT NOT NULL,project_id BIGINT NOT NULL,
        brand_id BIGINT NOT NULL,platform VARCHAR(24) NOT NULL,enabled BOOLEAN NOT NULL DEFAULT TRUE,
        last_account_id BIGINT, revision INT NOT NULL DEFAULT 0,
        UNIQUE(owner_id,project_id,brand_id,platform),
        FOREIGN KEY(project_id) REFERENCES monitor_project(id), FOREIGN KEY(brand_id) REFERENCES monitor_brand(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_account_binding (
        pool_id BIGINT NOT NULL,account_id BIGINT NOT NULL,position_no INT NOT NULL,enabled BOOLEAN NOT NULL DEFAULT TRUE,
        PRIMARY KEY(pool_id,account_id),FOREIGN KEY(pool_id) REFERENCES publish_account_pool(id),
        FOREIGN KEY(account_id) REFERENCES publish_account(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_reservation (
        id BIGINT AUTO_INCREMENT PRIMARY KEY, pool_id BIGINT NOT NULL,account_id BIGINT NOT NULL,
        task_key VARCHAR(100) NOT NULL, status VARCHAR(24) NOT NULL, lease_until DATETIME(6),
        receipt VARCHAR(255),created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), published_at DATETIME(6),
        UNIQUE(pool_id,task_key), UNIQUE(receipt), INDEX(account_id,status,published_at), INDEX(pool_id,status),
        FOREIGN KEY(pool_id) REFERENCES publish_account_pool(id),FOREIGN KEY(account_id) REFERENCES publish_account(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS publish_oauth (
        nonce CHAR(64) PRIMARY KEY, owner_id BIGINT NOT NULL,project_id BIGINT NOT NULL,
        brand_id BIGINT NOT NULL,expires_at DATETIME(6) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留账号池和历史回执，回退前请备份")
