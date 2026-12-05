"""事务性发件箱与进程内事件总线。

合并成功后要发 `taxonomy.tag_merged`：事件行与标签状态、引用迁移写在同一个事务里，
提交成功后才真正投递给订阅方；投递失败不回滚业务，事件留在 outbox 里由
`relay_pending` 补发（至少一次），业务侧按 event id 去重。
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from .db import utcnow
from .models import DomainEvent

TAG_MERGED_EVENT = "taxonomy.tag_merged"
TAG_ASSIGNED_EVENT = "taxonomy.tag_assigned"

Handler = Callable[[dict[str, Any]], None]


@dataclass
class EventBus:
    """进程内分发：把 outbox 里的事件交给订阅方，并留下痕迹供测试与排障。"""

    _handlers: dict[str, list[Handler]] = field(default_factory=lambda: defaultdict(list))
    dispatched: list[dict[str, Any]] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)

    def subscribe(self, name: str, handler: Handler) -> None:
        self._handlers[name].append(handler)

    def handler_count(self, name: str) -> int:
        return len(self._handlers.get(name, ()))

    def deliver(self, event: dict[str, Any]) -> None:
        """单个事件投递；任何订阅方抛错都只记录，不向外传播（业务已提交）。"""

        name = event.get("name", "")
        delivered = False
        for handler in self._handlers.get(name, ()):
            try:
                handler(event)
                delivered = True
            except Exception as exc:  # noqa: BLE001 - 订阅方失败不能影响已提交的业务
                self.errors.append({"event_id": event.get("id"), "handler": getattr(handler, "__name__", str(handler)), "error": repr(exc)})
        if delivered or not self._handlers.get(name):
            self.dispatched.append(event)


@dataclass
class Outbox:
    """一次业务事务内的发件箱。`emit` 只写库，`dispatch` 在 commit 之后调用。"""

    session: Session
    pending: list[DomainEvent] = field(default_factory=list)

    def emit(
        self,
        *,
        name: str,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        payload: dict[str, Any],
        org_id: uuid.UUID,
        site_id: uuid.UUID,
        occurred_at: datetime | None = None,
    ) -> DomainEvent:
        event = DomainEvent(
            org_id=org_id,
            site_id=site_id,
            name=name,
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            payload=payload,
            occurred_at=occurred_at or utcnow(),
        )
        self.session.add(event)
        self.session.flush()
        self.pending.append(event)
        return event

    def dispatch(self, bus: EventBus | None = None) -> list[dict[str, Any]]:
        """把已提交的事件投递给总线，并回写 published_at / attempts。"""

        bus = bus or EventBus()
        delivered: list[dict[str, Any]] = []
        for event in self.pending:
            body = event_body(event)
            bus.deliver(body)
            delivered.append(body)
        if self.pending:
            now = utcnow()
            self.session.execute(
                update(DomainEvent)
                .where(DomainEvent.id.in_([e.id for e in self.pending]))
                .values(published_at=now, attempts=DomainEvent.attempts + 1)
            )
            self.session.commit()
            self.pending.clear()
        return delivered


def event_body(event: DomainEvent) -> dict[str, Any]:
    return {
        "id": str(event.id),
        "name": event.name,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": str(event.aggregate_id),
        "org_id": str(event.org_id),
        "site_id": str(event.site_id),
        "occurred_at": event.occurred_at.isoformat() if event.occurred_at else None,
        "payload": event.payload or {},
    }


def relay_pending(session: Session, bus: EventBus, *, limit: int = 100) -> int:
    """补发未投递事件（多实例安全：FOR UPDATE SKIP LOCKED）。返回处理条数。"""

    rows = session.execute(
        select(DomainEvent)
        .where(DomainEvent.published_at.is_(None))
        .order_by(DomainEvent.occurred_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    ).scalars()
    events = list(rows)
    for event in events:
        bus.deliver(event_body(event))
        event.published_at = utcnow()
        event.attempts = (event.attempts or 0) + 1
    if events:
        session.commit()
    return len(events)


def outbox_backlog(session: Session) -> int:
    return int(
        session.execute(
            text("SELECT count(*) FROM domain_event WHERE published_at IS NULL")
        ).scalar_one()
    )
