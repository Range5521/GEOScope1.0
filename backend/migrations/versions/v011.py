"""Durable version-specific review and revision chain."""
from alembic import op

revision = "content_011"
down_revision = "content_010"


def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS content_review (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, version_id BIGINT NOT NULL,
        request_key VARCHAR(100) COLLATE utf8mb4_bin NOT NULL,
        previous_id BIGINT UNIQUE, round_no INT NOT NULL DEFAULT 0,
        auto_revise BOOLEAN NOT NULL, semantic BOOLEAN NOT NULL,
        status VARCHAR(24) NOT NULL, node VARCHAR(40) NOT NULL,
        snapshot_hash CHAR(64), report JSON, tokens INT NOT NULL DEFAULT 0,
        lease_until DATETIME(6), message VARCHAR(500), decision_note VARCHAR(500),
        reviewer_id BIGINT, decided_at DATETIME(6),
        created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),
        FOREIGN KEY(version_id) REFERENCES content_version(id),
        FOREIGN KEY(previous_id) REFERENCES content_review(id),
        UNIQUE(version_id,request_key), INDEX(status,id), INDEX(version_id,id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("请先备份并保留内容审核记录")
