"""测试夹具：真实 PostgreSQL 16 + 真实 Alembic 迁移 + 真实 FastAPI 应用。

不 mock 数据库、不 create_all 绕过迁移：会话级建库并 `alembic upgrade head`，
每个用例前 TRUNCATE 全部业务表。四次验收都在真库上跑，回滚用例靠数据库触发器真实失败。
"""

from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path
from typing import Iterator

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.config import Settings  # noqa: E402
from app.db import build_session_factory, create_engine_from_url  # noqa: E402
from app.events import EventBus  # noqa: E402
from app.main import create_app  # noqa: E402

PG = {
    "host": os.environ.get("TAXONOMY_TEST_PG_HOST", "127.0.0.1"),
    "port": int(os.environ.get("TAXONOMY_TEST_PG_PORT", "55831")),
    "user": os.environ.get("TAXONOMY_TEST_PG_USER", "postgres"),
}
DB_NAME = os.environ.get("TAXONOMY_TEST_DB", "taxonomy3259_test")
MIGRATION_DB_NAME = os.environ.get("TAXONOMY_TEST_MIG_DB", "taxonomy3259_mig")
DATABASE_URL = f"postgresql+psycopg://{PG['user']}@{PG['host']}:{PG['port']}/{DB_NAME}"
MIGRATION_URL = f"postgresql+psycopg://{PG['user']}@{PG['host']}:{PG['port']}/{MIGRATION_DB_NAME}"

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER_ORG_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

TABLES = (
    "domain_event",
    "taxonomy_tag_merge",
    "activity_tag",
    "capability_card_tag",
    "supply_demand_item_tag",
    "member_enterprise_tag",
    "activity",
    "capability_card",
    "supply_demand_item",
    "member_enterprise",
    "taxonomy_tag",
    "taxonomy_dictionary",
)


def admin_connect() -> psycopg.Connection:
    return psycopg.connect(dbname="postgres", autocommit=True, **PG)


def recreate_database(name: str) -> None:
    with admin_connect() as admin, admin.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
            (name,),
        )
        cur.execute(f'DROP DATABASE IF EXISTS "{name}"')
        cur.execute(f'CREATE DATABASE "{name}"')


def alembic_config(url: str) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    os.environ["TAXONOMY_DATABASE_URL"] = url
    return config


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    recreate_database(DB_NAME)
    command.upgrade(alembic_config(DATABASE_URL), "head")
    yield DATABASE_URL


@pytest.fixture(scope="session")
def migration_url() -> Iterator[str]:
    """迁移用例专用库：允许 downgrade/upgrade 折腾而不影响其它用例。"""

    recreate_database(MIGRATION_DB_NAME)
    yield MIGRATION_URL


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    eng = create_engine_from_url(database_url)
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def factory(engine: Engine) -> sessionmaker[Session]:
    return build_session_factory(engine)


@pytest.fixture(autouse=True)
def clean_tables(engine: Engine) -> Iterator[None]:
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {', '.join(TABLES)} CASCADE"))
    yield


@pytest.fixture()
def session(factory: sessionmaker[Session]) -> Iterator[Session]:
    db = factory()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        database_url=DATABASE_URL,
        default_org_id=ORG_ID,
        default_site_id=SITE_ID,
        default_actor="tester",
        max_merge_chain=8,
        alias_max_length=128,
        event_dispatch_enabled=True,
        statement_timeout_ms=8000,
    )


@pytest.fixture()
def bus() -> EventBus:
    return EventBus()


@pytest.fixture()
def app(settings: Settings, factory: sessionmaker[Session]):
    return create_app(settings=settings, session_factory=factory)


@pytest.fixture()
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
