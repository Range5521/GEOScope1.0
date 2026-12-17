"""监测中心的初始 MySQL 8.4 表结构。"""
from alembic import op

revision="monitor_001"
down_revision=None

TABLES={
"project":"""owner_id BIGINT NOT NULL DEFAULT 1, name VARCHAR(150) NOT NULL, category VARCHAR(150),
revision INT NOT NULL DEFAULT 1, archived_at DATETIME(6), active_run_id BIGINT, INDEX(owner_id,archived_at)""",
"brand":"""project_id BIGINT NOT NULL, role VARCHAR(16), name VARCHAR(150), domain VARCHAR(255),
origin VARCHAR(16), status VARCHAR(16) DEFAULT 'active', first_item_id BIGINT, merged_into BIGINT,
FOREIGN KEY(project_id) REFERENCES monitor_project(id), INDEX(project_id,status)""",
"brand_name":"""project_id BIGINT NOT NULL, brand_id BIGINT NOT NULL, normalized_name VARCHAR(255) COLLATE utf8mb4_bin NOT NULL,
display_name VARCHAR(150), FOREIGN KEY(brand_id) REFERENCES monitor_brand(id), UNIQUE(project_id,normalized_name)""",
"question":"""project_id BIGINT NOT NULL, body TEXT NOT NULL, normalized_hash CHAR(64) NOT NULL, enabled BOOLEAN DEFAULT TRUE,
FOREIGN KEY(project_id) REFERENCES monitor_project(id), UNIQUE(project_id,normalized_hash)""",
"model":"""project_id BIGINT NOT NULL, provider VARCHAR(32), region VARCHAR(32), model_id VARCHAR(100), enabled BOOLEAN DEFAULT TRUE,
FOREIGN KEY(project_id) REFERENCES monitor_project(id), UNIQUE(project_id,provider,region,model_id)""",
"run":"""project_id BIGINT NOT NULL, idempotency_key VARCHAR(100), payload_hash CHAR(64), parent_run_id BIGINT,
status VARCHAR(24) NOT NULL, snapshot JSON NOT NULL, final_brands JSON, finished_at DATETIME(6),
FOREIGN KEY(project_id) REFERENCES monitor_project(id), UNIQUE(project_id,idempotency_key), INDEX(project_id,created_at)""",
"item":"""run_id BIGINT NOT NULL, question_id BIGINT NOT NULL, model_config_id BIGINT NOT NULL,
stage VARCHAR(24), status VARCHAR(24), lease_token CHAR(32), lease_until DATETIME(6), answer_id BIGINT,
FOREIGN KEY(run_id) REFERENCES monitor_run(id), FOREIGN KEY(question_id) REFERENCES monitor_question(id),
FOREIGN KEY(model_config_id) REFERENCES monitor_model(id), UNIQUE(run_id,question_id,model_config_id), INDEX(status,id), INDEX(status,lease_until)""",
"answer":"""original_item_id BIGINT UNIQUE, payload JSON NOT NULL, FOREIGN KEY(original_item_id) REFERENCES monitor_item(id)""",
"analysis":"""item_id BIGINT NOT NULL, agent_id VARCHAR(8), output JSON, FOREIGN KEY(item_id) REFERENCES monitor_item(id),
UNIQUE(item_id,agent_id)""",
"fact":"""item_id BIGINT NOT NULL, brand_id BIGINT NOT NULL, mention VARCHAR(10), citation VARCHAR(10), prompted BOOLEAN,
is_ordered BOOLEAN,rank_no INT,evidence JSON,FOREIGN KEY(item_id) REFERENCES monitor_item(id),
FOREIGN KEY(brand_id) REFERENCES monitor_brand(id), UNIQUE(item_id,brand_id),INDEX(brand_id,item_id)""",
"attempt":"""item_id BIGINT NOT NULL, stage VARCHAR(24), ended_at DATETIME(6), error_code VARCHAR(64),
FOREIGN KEY(item_id) REFERENCES monitor_item(id), INDEX(item_id,stage)""",
"worker":"""worker_id VARCHAR(80) UNIQUE, heartbeat_at DATETIME(6)"""
}


def upgrade():
    for name,body in TABLES.items():
        op.execute(f"CREATE TABLE IF NOT EXISTS monitor_{name} (id BIGINT PRIMARY KEY AUTO_INCREMENT,created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6),{body}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4")


def downgrade():
    raise RuntimeError("历史监测数据不自动删除")

