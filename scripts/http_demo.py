"""真实 HTTP 记录：起一个 uvicorn（真实端口、真实 PostgreSQL），逐步打合并与解析接口。

不 mock、不 TestClient：报文来自 127.0.0.1 上的真实 HTTP 往返（httpx 设 trust_env=False，
避免本机代理环境变量把回环请求带偏），结果写进 evidence/http-transcript.txt。
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path

import httpx
import psycopg
import uvicorn
from alembic import command
from alembic.config import Config

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.db import build_session_factory, create_engine_from_url  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import DEFAULT_ORG_ID, DEFAULT_SITE_ID, seed_demo  # noqa: E402

PG = {
    "host": os.environ.get("TAXONOMY_TEST_PG_HOST", "127.0.0.1"),
    "port": int(os.environ.get("TAXONOMY_TEST_PG_PORT", "55831")),
    "user": os.environ.get("TAXONOMY_TEST_PG_USER", "postgres"),
}
DEMO_DB = os.environ.get("TAXONOMY_DEMO_DB", "taxonomy3259_demo")
DEMO_URL = f"postgresql+psycopg://{PG['user']}@{PG['host']}:{PG['port']}/{DEMO_DB}"
PORT = int(os.environ.get("TAXONOMY_DEMO_PORT", "58859"))
OUT = ROOT / "evidence" / "http-transcript.txt"

LINES: list[str] = []


def record(response: httpx.Response, *, note: str = "") -> None:
    request = response.request
    body = response.text
    try:
        parsed = json.loads(body)
        body = json.dumps(parsed, ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        pass
    LINES.append(f"{request.method} {request.url.raw_path.decode('utf-8')}")
    if note:
        LINES.append(f"# {note}")
    LINES.append(f"> HTTP {response.status_code}")
    for key in ("content-type", "content-length"):
        if key in response.headers:
            LINES.append(f"> {key}: {response.headers[key]}")
    LINES.append(body)
    LINES.append("")


def reset_demo_database() -> None:
    with psycopg.connect(dbname="postgres", autocommit=True, **PG) as admin, admin.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
            (DEMO_DB,),
        )
        cur.execute(f'DROP DATABASE IF EXISTS "{DEMO_DB}"')
        cur.execute(f'CREATE DATABASE "{DEMO_DB}"')
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    os.environ["TAXONOMY_DATABASE_URL"] = DEMO_URL
    command.upgrade(config, "head")


def seed() -> dict:
    engine = create_engine_from_url(DEMO_URL)
    factory = build_session_factory(engine)
    with factory() as session:
        data = seed_demo(session, org_id=DEFAULT_ORG_ID, site_id=DEFAULT_SITE_ID)
    engine.dispose()
    return data


def main() -> int:
    reset_demo_database()
    data = seed()

    settings = Settings(
        database_url=DEMO_URL,
        default_org_id=DEFAULT_ORG_ID,
        default_site_id=DEFAULT_SITE_ID,
        default_actor="demo",
        max_merge_chain=8,
        alias_max_length=128,
        event_dispatch_enabled=True,
        statement_timeout_ms=8000,
    )
    engine = create_engine_from_url(DEMO_URL)
    app = create_app(settings=settings, engine=engine, session_factory=build_session_factory(engine))

    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning", access_log=False)
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 20
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        raise SystemExit("uvicorn 没起来")

    base = f"http://127.0.0.1:{PORT}"
    tags = data["tags"]
    dictionaries = data["dictionaries"]
    headers = {"X-Org-Id": str(DEFAULT_ORG_ID), "X-Site-Id": str(DEFAULT_SITE_ID), "X-Actor": "demo"}

    try:
        with httpx.Client(base_url=base, timeout=15.0, trust_env=False, headers=headers) as client:
            record(client.get("/api/taxonomy/healthz"), note="注册表自检入口")
            record(
                client.get("/api/taxonomy/tags", params={"dictionary_id": str(dictionaries["industry"])}),
                note="合并前：行业字典里的标签（新能源 / 清洁能源 / 储能）",
            )
            record(
                client.get(f"/api/taxonomy/tags/{tags['new_energy']}/references"),
                note="合并前：源标签「新能源」名下的引用（企业 1、供需 1、能力卡 1、活动 1）",
            )
            record(
                client.post(
                    f"/api/taxonomy/tags/{tags['new_energy']}/merge",
                    json={"into_id": str(tags["clean_energy"])},
                ),
                note="合并：新能源 -> 清洁能源（企业与活动已挂目标标签，应去重）",
            )
            record(
                client.post(
                    f"/api/taxonomy/tags/{tags['new_energy']}/merge",
                    json={"into_id": str(tags["clean_energy"])},
                ),
                note="重复调用：幂等回放，不重复迁移、不重复发事件",
            )
            record(
                client.get(f"/api/taxonomy/tags/{tags['new_energy']}"),
                note="合并后：源标签 status=merged、merged_into_id 指向目标",
            )
            record(
                client.get(f"/api/taxonomy/tags/{tags['clean_energy']}/references"),
                note="合并后：目标标签承接全部 4 条有效引用",
            )
            record(
                client.get(
                    "/api/taxonomy/tags/resolve",
                    params={"dictionary_id": str(dictionaries["industry"]), "name": "新能源"},
                ),
                note="按旧名解析：命中目标标签的别名",
            )
            record(
                client.post(
                    f"/api/taxonomy/tags/{tags['energy_child']}/merge",
                    json={"into_id": str(tags["other_city"])},
                ),
                note="跨字典合并：必须 400（储能在行业字典，异地 在区域字典）",
            )
            record(
                client.get(
                    "/api/taxonomy/tags",
                    params={"dictionary_id": str(dictionaries["industry"]), "keyword": "储能"},
                ),
                note="中文关键字 LIKE 检索（库为 C collate，走 ILIKE + 转义）",
            )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        engine.dispose()

    with psycopg.connect(dbname="postgres", autocommit=True, **PG) as admin, admin.cursor() as cur:
        cur.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s",
            (DEMO_DB,),
        )
        cur.execute(f'DROP DATABASE IF EXISTS "{DEMO_DB}"')

    OUT.parent.mkdir(exist_ok=True)
    header = (
        "# 真实 HTTP 记录（uvicorn @ 127.0.0.1，真实 PostgreSQL 16.9，httpx trust_env=False）\n"
        f"# 演示库：{DEMO_DB}（跑完即删）；数据全部为臆造样本\n\n"
    )
    OUT.write_text(header + "\n".join(LINES), encoding="utf-8", newline="\n")
    print(f"wrote {OUT} ({len(LINES)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
