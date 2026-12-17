from alembic import op

revision = "diagnosis_003"
down_revision = "keywords_002"

tables = {
    "diagnosis_run": """project_id BIGINT NOT NULL, owner_id BIGINT DEFAULT 1, status VARCHAR(24),
        request_key VARCHAR(100), fingerprint CHAR(64), snapshot JSON, state JSON, version INT DEFAULT 1,
        UNIQUE(project_id,request_key), INDEX(status,id), FOREIGN KEY(project_id) REFERENCES monitor_project(id)""",
    "diagnosis_run_source": """monitor_run_id BIGINT, signature CHAR(64), UNIQUE(diagnosis_id,monitor_run_id),
        FOREIGN KEY(monitor_run_id) REFERENCES monitor_run(id)""",
    "diagnosis_node": "node VARCHAR(8), status VARCHAR(24), output JSON, tokens INT DEFAULT 0, elapsed_ms INT, INDEX(diagnosis_id,node)",
    "diagnosis_report": "sections JSON, UNIQUE(diagnosis_id)",
    "diagnosis_web_page": "brand_id BIGINT, url TEXT, body MEDIUMTEXT, status VARCHAR(24), meta JSON, INDEX(brand_id,created_at)",
    "diagnosis_issue": "payload JSON",
    "diagnosis_evidence": "issue_id BIGINT, payload JSON, FOREIGN KEY(issue_id) REFERENCES diagnosis_issue(id)",
    "optimization_task": """issue_id BIGINT UNIQUE, status VARCHAR(32), version INT DEFAULT 1, payload JSON, history JSON,
        FOREIGN KEY(issue_id) REFERENCES diagnosis_issue(id)"""
}


def upgrade():
    for name, body in tables.items():
        fk = "" if name=="diagnosis_run" else "diagnosis_id BIGINT NOT NULL, FOREIGN KEY(diagnosis_id) REFERENCES diagnosis_run(id),"
        op.execute(f"""CREATE TABLE IF NOT EXISTS {name} (id BIGINT PRIMARY KEY AUTO_INCREMENT,
            created_at DATETIME(6) DEFAULT CURRENT_TIMESTAMP(6), {fk}{body}) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""")


def downgrade():
    raise RuntimeError("诊断历史不可自动删除")
