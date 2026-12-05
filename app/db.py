"""数据库装配：生产 PostgreSQL 16，测试也跑同一个真库（不用 SQLite 顶替）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """所有业务表的公共元数据。"""


def utcnow() -> datetime:
    """统一用带时区的 UTC 时间，避免各库默认值不一致。"""

    return datetime.now(timezone.utc)


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def create_engine_from_url(url: str, *, echo: bool = False):
    kwargs: dict[str, object] = {
        "echo": echo,
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 5,
        "pool_recycle": 1800,
        "connect_args": {"options": "-c timezone=UTC"},
    }
    return create_engine(url, **kwargs)


def build_session_factory(engine) -> sessionmaker[Session]:
    # expire_on_commit=False：合并结果在 commit 之后仍可直接序列化返回，
    # 不再触发一次隐式 SELECT，也就不会在只读副本延迟时返回旧快照。
    return sessionmaker(bind=engine, expire_on_commit=False, autoflush=False, future=True)
