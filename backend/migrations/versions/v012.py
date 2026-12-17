"""Platform drafts with independent revisions and image tasks."""
from alembic import op

revision = "content_012"
down_revision = "content_011"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS content_variant (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,review_id BIGINT NOT NULL,
        platform VARCHAR(24) NOT NULL, revision INT NOT NULL DEFAULT 0,
        status VARCHAR(32) NOT NULL, payload JSON,report JSON,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        updated_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
        UNIQUE(review_id,platform), FOREIGN KEY(review_id) REFERENCES content_review(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_variant_version (
        variant_id BIGINT NOT NULL, revision INT NOT NULL, payload JSON NOT NULL,
        fingerprint CHAR(64) NOT NULL, report JSON,created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        PRIMARY KEY(variant_id,revision),FOREIGN KEY(variant_id) REFERENCES content_variant(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")
    op.execute("""CREATE TABLE IF NOT EXISTS content_variant_job (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,variant_id BIGINT NOT NULL, operation VARCHAR(24) NOT NULL,
        request_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL,options_json JSON NOT NULL,
        status VARCHAR(24) NOT NULL,node VARCHAR(60) NOT NULL,lease_until DATETIME(6),
        provider_ids JSON NOT NULL,message VARCHAR(500),tokens INT NOT NULL DEFAULT 0,
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        UNIQUE(variant_id,request_key), INDEX(status,id),
        FOREIGN KEY(variant_id) REFERENCES content_variant(id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("保留平台稿、素材引用与审核历史")
