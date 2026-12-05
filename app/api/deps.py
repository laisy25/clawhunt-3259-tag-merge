"""HTTP 层依赖：租户/站点/操作人来自请求头，缺省落配置默认值。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Iterator

from fastapi import Header, Request
from sqlalchemy.orm import Session

from ..config import Settings


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def get_session(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


@dataclass(frozen=True)
class RequestContext:
    org_id: uuid.UUID
    site_id: uuid.UUID
    actor: str


def context(
    request: Request,
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    x_site_id: str | None = Header(default=None, alias="X-Site-Id"),
    x_actor: str | None = Header(default=None, alias="X-Actor"),
) -> RequestContext:
    settings = _settings(request)
    return RequestContext(
        org_id=uuid.UUID(x_org_id) if x_org_id else settings.default_org_id,
        site_id=uuid.UUID(x_site_id) if x_site_id else settings.default_site_id,
        actor=(x_actor or settings.default_actor)[:64],
    )
