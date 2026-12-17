import json
import os
import re
from pathlib import Path
from contextlib import contextmanager
from functools import lru_cache
from dotenv import load_dotenv
from sqlalchemy import URL, create_engine, text
from alembic.config import Config
from alembic import command

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", interpolate=False)
DB = os.getenv("MYSQL_DATABASE","geo_monitor")
TEST = os.getenv("MYSQL_TEST_DATABASE","geo_monitor_test")


@lru_cache
def engine(database):
    if not os.getenv("MYSQL_USER") or not re.fullmatch("[a-zA-Z0-9_]+", DB) or TEST == DB:
        raise RuntimeError("请检查 backend/.env 的 MySQL 设置")
    url = URL.create("mysql+pymysql", username=os.environ["MYSQL_USER"],
                     password=os.getenv("MYSQL_PASSWORD"), host=os.getenv("MYSQL_HOST","127.0.0.1"),
                     port=int(os.getenv("MYSQL_PORT","3306")), database=database, query={"charset":"utf8mb4"})
    return create_engine(url,pool_pre_ping=True,hide_parameters=True,
                         connect_args={"connect_timeout":4,"init_command":"SET time_zone = '+00:00'"})


def migrate(name):
    if not re.fullmatch("[a-zA-Z0-9_]+",name) or name not in (DB,TEST):
        raise ValueError("数据库名称无效")
    with engine(None).begin() as c:
        if not c.scalar(text("SELECT COUNT(*) FROM information_schema.schemata WHERE schema_name=:n"),dict(n=name)):
            c.exec_driver_sql(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_bin")
    config=Config()
    config.set_main_option("script_location", str(ROOT/"migrations"))
    with engine(name).begin() as c:
        config.attributes["connection"]=c
        command.upgrade(config,"head")


def encode(value):
    return json.dumps(value,ensure_ascii=False,default=str,sort_keys=True)


class Store:
    def __init__(self, connection):
        self.conn=connection

    def execute(self, sql, **params):
        return self.conn.execute(text(sql),params)

    def rows(self, sql, **params):
        return [dict(r) for r in self.execute(sql, **params).mappings()]

    def one(self, sql, **params):
        result=self.execute(sql,**params).mappings().first()
        return dict(result) if result else None

    def add(self, table, **fields):
        cols=",".join(fields)
        vals=",".join(":"+k for k in fields)
        return self.execute(f"INSERT INTO monitor_{table} ({cols}) VALUES ({vals})",**fields).lastrowid


@contextmanager
def transaction():
    with engine(DB).begin() as c:
        yield Store(c)


if __name__=="__main__":
    import sys
    migrate(TEST if "--test" in sys.argv else DB)
    print("MySQL migration OK")

