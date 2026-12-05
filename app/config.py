"""运行配置：全部从环境变量读取，代码里不写死任何连接串、密钥或客户信息。"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass

DEFAULT_ORG_ID = uuid.UUID("3f1c1a52-0000-4000-8000-000000000001")
DEFAULT_SITE_ID = uuid.UUID("3f1c1a52-0000-4000-8000-0000000000a1")


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _str(name: str, default: str) -> str:
    raw = os.environ.get(name)
    return default if raw is None or raw.strip() == "" else raw.strip()


def _uuid(name: str, default: uuid.UUID) -> uuid.UUID:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return uuid.UUID(raw.strip())


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """一个进程一份；测试里由 conftest 直接构造，不读环境。"""

    database_url: str
    default_org_id: uuid.UUID
    default_site_id: uuid.UUID
    default_actor: str
    max_merge_chain: int
    alias_max_length: int
    event_dispatch_enabled: bool
    statement_timeout_ms: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            database_url=_str(
                "TAXONOMY_DATABASE_URL",
                "postgresql+psycopg://postgres@127.0.0.1:5432/taxonomy",
            ),
            default_org_id=_uuid("TAXONOMY_DEFAULT_ORG_ID", DEFAULT_ORG_ID),
            default_site_id=_uuid("TAXONOMY_DEFAULT_SITE_ID", DEFAULT_SITE_ID),
            default_actor=_str("TAXONOMY_DEFAULT_ACTOR", "system"),
            max_merge_chain=_int("TAXONOMY_MAX_MERGE_CHAIN", 8),
            alias_max_length=_int("TAXONOMY_ALIAS_MAX_LENGTH", 128),
            event_dispatch_enabled=_bool("TAXONOMY_EVENT_DISPATCH_ENABLED", True),
            statement_timeout_ms=_int("TAXONOMY_STATEMENT_TIMEOUT_MS", 8000),
        )
