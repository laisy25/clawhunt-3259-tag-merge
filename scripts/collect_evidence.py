"""生成证据文件：PostgreSQL 版本、pytest 全量输出、真实库表结构。

用法（在本仓库根目录）：
    python scripts/collect_evidence.py
需要环境变量（或默认值）：
    TAXONOMY_TEST_PG_HOST / TAXONOMY_TEST_PG_PORT / TAXONOMY_TEST_PG_USER
    TAXONOMY_PG_BIN  —— PostgreSQL 16 的 bin 目录
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
PG_BIN = Path(os.environ.get("TAXONOMY_PG_BIN", r"C:\Users\36315\Documents\deepseek-harness\default-workspace\_pg\ext\pgsql\bin"))
PG = {
    "host": os.environ.get("TAXONOMY_TEST_PG_HOST", "127.0.0.1"),
    "port": os.environ.get("TAXONOMY_TEST_PG_PORT", "55831"),
    "user": os.environ.get("TAXONOMY_TEST_PG_USER", "postgres"),
    "db": os.environ.get("TAXONOMY_TEST_DB", "taxonomy3259_test"),
}


def write(name: str, text: str) -> None:
    path = EVIDENCE / name
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(ROOT)} ({len(text)} chars)")


def psql(sql: str) -> str:
    result = subprocess.run(
        [
            str(PG_BIN / "psql.exe"),
            "-h", PG["host"], "-p", PG["port"], "-U", PG["user"], "-d", PG["db"],
            "-tAc", sql,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr)
    return result.stdout.strip()


def collect_pg_version() -> None:
    server = psql("SELECT version();")
    encoding = psql("SELECT pg_encoding_to_char(encoding) || ' / collate=' || datcollate || ' / ctype=' || datctype FROM pg_database WHERE datname = current_database();")
    write("pg-version.txt", f"{server}\nencoding: {encoding}\n")


def collect_tests() -> None:
    env = dict(os.environ)
    env.setdefault("TAXONOMY_TEST_PG_PORT", PG["port"])
    env["PYTHONIOENCODING"] = "utf-8"
    result = subprocess.run(
        [sys.executable, "-m", "pytest"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    output = (result.stdout or "") + (result.stderr or "")
    write("tests.txt", output)
    if result.returncode != 0:
        raise SystemExit("pytest 未全绿，证据不生成")


def collect_ddl() -> None:
    result = subprocess.run(
        [
            str(PG_BIN / "pg_dump.exe"),
            "-h", PG["host"], "-p", PG["port"], "-U", PG["user"], "-d", PG["db"],
            "--schema-only", "--no-owner", "--no-privileges", "--no-comments",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if result.returncode != 0:
        raise SystemExit(result.stderr)
    write("pg-ddl.sql", result.stdout)


if __name__ == "__main__":
    EVIDENCE.mkdir(exist_ok=True)
    collect_pg_version()
    collect_tests()
    collect_ddl()
