"""证据文件比对：不靠肉眼，按关键字段逐条断言。

用法：
    python scripts/verify_evidence.py
退出码 0 = 四份证据与当前实现一致；1 = 有字段对不上（打印差异）。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, ok, detail))


def read(name: str) -> str:
    path = EVIDENCE / name
    if not path.exists():
        check(name, False, "文件不存在")
        return ""
    return path.read_text(encoding="utf-8")


def main() -> int:
    tests = read("tests.txt")
    transcript = read("http-transcript.txt")
    version = read("pg-version.txt")
    ddl = read("pg-ddl.sql")

    lines = [line for line in tests.splitlines() if line.strip()]
    summary = lines[-1] if lines else ""
    matched = re.search(r"(\d+) passed(?:, (\d+) failed)?", summary)
    check("tests.txt 末行有 passed 汇总", bool(matched), summary.strip()[-80:])
    check(
        "tests.txt 无 failed",
        bool(matched) and int((matched.group(2) or 0) if matched else 1) == 0,
        summary.strip()[-80:],
    )
    check(
        "tests.txt 用例数 ≥ 50",
        bool(matched) and int(matched.group(1)) >= 50,
        matched.group(1) if matched else "0",
    )

    for field, expected in (
        ('"migrated_total": 2', True),
        ('"deduped_total": 2', True),
        ('"children_reparented": 1', True),
        ('"already_merged": true', True),
        ('"matched_by": "alias"', True),
        ('"code": "cross_dictionary_merge"', True),
    ):
        check(f"http-transcript 命中 {field}", (field in transcript) is expected, "")

    check("http-transcript 有两次合并（幂等）", transcript.count('"ok": true') >= 2, "")
    check("pg-version.txt 是 PostgreSQL 16", "PostgreSQL 16." in version, version.strip()[:60])
    for index in (
        "uq_enterprise_tag_live",
        "uq_supply_demand_tag_live",
        "uq_capability_card_tag_live",
        "uq_activity_tag_live",
    ):
        check(f"pg-ddl 含部分唯一索引 {index}", index in ddl and "deleted_at IS NULL" in ddl, "")
    check("pg-ddl 含 12 张业务表", ddl.count("CREATE TABLE") >= 12, str(ddl.count("CREATE TABLE")))

    failed = [c for c in CHECKS if not c[1]]
    for name, ok, detail in CHECKS:
        print(f"{'PASS' if ok else 'FAIL'}  {name}{('  [' + detail + ']') if detail else ''}")
    print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} 项通过")
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
