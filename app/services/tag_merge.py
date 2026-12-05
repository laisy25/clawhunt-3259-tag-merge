"""标签合并服务（工单 S2-TAX-004 的核心）。

一次合并 = 一个数据库事务：
  1. 锁源标签与目标标签（按 id 排序加锁，避免两个并发合并互相拖死）；
  2. 校验：同租户、同字典、目标不是自己的子孙、目标未废弃；
  3. 按引用注册表逐表迁移：先把「对象已指向目标」的源引用软删（去重），再整体改 tag_id；
  4. 源标签 name 与它已有的别名并入目标标签 aliases；
  5. 源标签 status=merged、记录 merged_into_id/merged_at/merged_by，子标签改挂到目标；
  6. 写合并流水与 taxonomy.tag_merged 事件（同一个事务）；
  7. 提交成功后分发事件。

中途任何一步失败都整体回滚：源标签仍是 active、引用仍在源标签上、目标别名不变、事件不落库。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from ..db import utcnow
from ..errors import bad_request, conflict, not_found
from ..events import TAG_MERGED_EVENT, EventBus, Outbox
from ..models import Tag, TagMerge
from ..references import REGISTRY, ReferenceRegistry
from .tags import resolve_final_target, tag_brief


def _lock_tags(
    session: Session, org_id: uuid.UUID, tag_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Tag]:
    """按 id 排序一次性加行锁：固定加锁顺序是不死锁的前提。"""

    ordered = sorted(set(tag_ids), key=str)
    rows = session.execute(
        select(Tag)
        .where(Tag.org_id == org_id, Tag.id.in_(ordered), Tag.deleted_at.is_(None))
        .order_by(Tag.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalars().all()
    return {tag.id: tag for tag in rows}


def _assert_not_descendant(
    session: Session, org_id: uuid.UUID, source_id: uuid.UUID, target_id: uuid.UUID
) -> None:
    """目标不能落在源标签的子树里，否则合并后会出现自我包含的层级。"""

    row = session.execute(
        text(
            """
            WITH RECURSIVE subtree AS (
                SELECT id FROM taxonomy_tag WHERE org_id = :org_id AND id = :source_id
                UNION
                SELECT child.id
                  FROM taxonomy_tag child
                  JOIN subtree parent ON child.parent_id = parent.id
                 WHERE child.org_id = :org_id
            )
            SELECT id FROM subtree WHERE id = :target_id LIMIT 1
            """
        ),
        {"org_id": str(org_id), "source_id": str(source_id), "target_id": str(target_id)},
    ).first()
    if row is not None:
        raise bad_request(
            "merge_into_descendant",
            "不能把标签合并进它自己的子标签",
            {"source_tag_id": str(source_id), "target_tag_id": str(target_id)},
        )


def _migrate_reference_table(
    session: Session,
    spec,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    target_id: uuid.UUID,
    now,
) -> tuple[int, int]:
    """把一张引用表里的源标签引用迁到目标标签。返回 (迁移数, 去重软删数)。

    两段式：先软删「对象已经指向目标标签」的重复引用（否则改 tag_id 会撞部分唯一索引），
    再把剩下的整批改指向。两条语句都在同一个事务里，失败一起回滚。
    """

    table = spec.table_name
    fk = spec.object_fk
    params = {
        "org_id": str(org_id),
        "source_id": str(source_id),
        "target_id": str(target_id),
        "now": now,
    }
    deduped = session.execute(
        text(
            f"""
            UPDATE {table} AS src
               SET deleted_at = :now, updated_at = :now
             WHERE src.org_id = :org_id
               AND src.tag_id = :source_id
               AND src.deleted_at IS NULL
               AND EXISTS (
                   SELECT 1 FROM {table} AS dst
                    WHERE dst.org_id = src.org_id
                      AND dst.{fk} = src.{fk}
                      AND dst.tag_id = :target_id
                      AND dst.deleted_at IS NULL)
            """
        ),
        params,
    ).rowcount
    migrated = session.execute(
        text(
            f"""
            UPDATE {table}
               SET tag_id = :target_id, updated_at = :now
             WHERE org_id = :org_id
               AND tag_id = :source_id
               AND deleted_at IS NULL
            """
        ),
        params,
    ).rowcount
    return int(migrated or 0), int(deduped or 0)


def _merge_aliases(
    target: Tag, source: Tag, *, max_length: int
) -> list[str]:
    """源标签的 name 与它已有的别名并入目标；保序、去重、不把目标自己的名字当别名。"""

    existing = [a for a in (target.aliases or []) if a]
    added: list[str] = []
    for candidate in [source.name, *(source.aliases or [])]:
        name = (candidate or "").strip()
        if not name or len(name) > max_length:
            continue
        if name == target.name or name in existing:
            continue
        existing.append(name)
        added.append(name)
    if added:
        target.aliases = existing
    return added


def merge_tag(
    session: Session,
    *,
    org_id: uuid.UUID,
    source_tag_id: uuid.UUID,
    into_tag_id: uuid.UUID,
    actor: str = "system",
    registry: ReferenceRegistry | None = None,
    outbox: Outbox | None = None,
    bus: EventBus | None = None,
    max_merge_chain: int = 8,
    alias_max_length: int = 128,
) -> dict[str, Any]:
    registry = registry or REGISTRY
    source_tag_id = uuid.UUID(str(source_tag_id))
    into_tag_id = uuid.UUID(str(into_tag_id))

    if source_tag_id == into_tag_id:
        raise bad_request(
            "merge_into_self", "不能把标签合并进自己", {"tag_id": str(source_tag_id)}
        )

    outbox = outbox or Outbox(session)
    try:
        tags = _lock_tags(session, org_id, [source_tag_id, into_tag_id])
        if source_tag_id not in tags:
            raise not_found(
                "tag_not_found",
                "源标签不存在或不属于当前租户",
                {"tag_id": str(source_tag_id)},
            )
        if into_tag_id not in tags:
            raise not_found(
                "tag_not_found",
                "目标标签不存在或不属于当前租户",
                {"tag_id": str(into_tag_id)},
            )
        source = tags[source_tag_id]
        requested_target = tags[into_tag_id]

        if source.dictionary_id != requested_target.dictionary_id:
            raise bad_request(
                "cross_dictionary_merge",
                "只能在同一字典内合并标签",
                {
                    "source_dictionary_id": str(source.dictionary_id),
                    "target_dictionary_id": str(requested_target.dictionary_id),
                },
            )

        target, redirected_chain = resolve_final_target(
            session, org_id, requested_target, max_depth=max_merge_chain
        )
        if target.id == source.id:
            raise bad_request(
                "merge_into_self", "不能把标签合并进自己", {"tag_id": str(source.id)}
            )
        if target.dictionary_id != source.dictionary_id:
            raise bad_request(
                "cross_dictionary_merge",
                "只能在同一字典内合并标签",
                {
                    "source_dictionary_id": str(source.dictionary_id),
                    "target_dictionary_id": str(target.dictionary_id),
                },
            )
        if target.status == "deprecated":
            raise conflict(
                "target_deprecated",
                "目标标签已废弃，不能再作为合并目标",
                {"target_tag_id": str(target.id)},
            )

        # 源标签已经合并过：同一目标的重复调用按幂等回放，换目标则拒绝。
        if source.status == "merged":
            source_final, _ = resolve_final_target(
                session, org_id, source, max_depth=max_merge_chain
            )
            if source_final.id == target.id:
                session.commit()  # 只释放行锁，不写任何数据
                return _replay_summary(session, org_id, source, target)
            raise conflict(
                "source_already_merged",
                "源标签已合并到其它标签，不能再合并到新目标",
                {
                    "source_tag_id": str(source.id),
                    "merged_into_id": str(source.merged_into_id) if source.merged_into_id else None,
                    "requested_target_id": str(target.id),
                },
            )
        if source.status == "deprecated":
            raise conflict(
                "source_deprecated",
                "已废弃的标签不能参与合并",
                {"source_tag_id": str(source.id)},
            )

        _assert_not_descendant(session, org_id, source.id, target.id)

        now = utcnow()
        migrated: dict[str, int] = {}
        deduped: dict[str, int] = {}
        for spec in registry.specs():
            moved, duplicates = _migrate_reference_table(
                session,
                spec,
                org_id=org_id,
                source_id=source.id,
                target_id=target.id,
                now=now,
            )
            migrated[spec.object_type] = moved
            deduped[spec.object_type] = duplicates

        aliases_added = _merge_aliases(target, source, max_length=alias_max_length)
        target.updated_at = now

        children = session.execute(
            update(Tag)
            .where(
                Tag.org_id == org_id,
                Tag.parent_id == source.id,
                Tag.id != target.id,
                Tag.deleted_at.is_(None),
            )
            .values(parent_id=target.id, updated_at=now)
        ).rowcount

        source.status = "merged"
        source.merged_into_id = target.id
        source.merged_at = now
        source.merged_by = actor
        source.updated_at = now

        merge_log = TagMerge(
            org_id=org_id,
            site_id=source.site_id,
            dictionary_id=source.dictionary_id,
            source_tag_id=source.id,
            target_tag_id=target.id,
            actor=actor,
            migrated=migrated,
            deduped=deduped,
            aliases_added=aliases_added,
            children_reparented=int(children or 0),
        )
        session.add(merge_log)
        session.flush()

        event = outbox.emit(
            name=TAG_MERGED_EVENT,
            aggregate_type="taxonomy_tag",
            aggregate_id=source.id,
            payload={
                "source_tag_id": str(source.id),
                "target_tag_id": str(target.id),
                "dictionary_id": str(source.dictionary_id),
                "redirected_from": (
                    str(requested_target.id) if requested_target.id != target.id else None
                ),
                "migrated": migrated,
                "deduped": deduped,
                "migrated_total": sum(migrated.values()),
                "deduped_total": sum(deduped.values()),
                "aliases_added": aliases_added,
                "children_reparented": int(children or 0),
                "actor": actor,
                "replay": False,
            },
            org_id=org_id,
            site_id=source.site_id,
        )
        merge_log.event_id = event.id
        session.flush()
        session.commit()
    except Exception:
        session.rollback()
        raise

    outbox.dispatch(bus)

    return {
        "ok": True,
        "already_merged": False,
        "source": tag_brief(source),
        "target": tag_brief(target),
        "redirected_from": (
            str(requested_target.id) if requested_target.id != target.id else None
        ),
        "merged_chain": redirected_chain,
        "dictionary_id": str(source.dictionary_id),
        "migrated": migrated,
        "deduped": deduped,
        "migrated_total": sum(migrated.values()),
        "deduped_total": sum(deduped.values()),
        "aliases_added": aliases_added,
        "aliases_total": len(target.aliases or []),
        "children_reparented": int(children or 0),
        "event": {"id": str(event.id), "name": event.name},
        "merge_log_id": str(merge_log.id),
    }


def _replay_summary(
    session: Session, org_id: uuid.UUID, source: Tag, target: Tag
) -> dict[str, Any]:
    """重复调用同一个合并：按流水回报当时的结果，不再动数据、不再发事件。"""

    log = session.execute(
        select(TagMerge).where(
            TagMerge.org_id == org_id, TagMerge.source_tag_id == source.id
        )
    ).scalars().first()
    migrated = dict(log.migrated) if log else {}
    deduped = dict(log.deduped) if log else {}
    return {
        "ok": True,
        "already_merged": True,
        "source": tag_brief(source),
        "target": tag_brief(target),
        "redirected_from": None,
        "merged_chain": [],
        "dictionary_id": str(source.dictionary_id),
        "migrated": migrated,
        "deduped": deduped,
        "migrated_total": sum(migrated.values()),
        "deduped_total": sum(deduped.values()),
        "aliases_added": list(log.aliases_added) if log else [],
        "aliases_total": len(target.aliases or []),
        "children_reparented": log.children_reparented if log else 0,
        "event": {
            "id": str(log.event_id) if log and log.event_id else None,
            "name": TAG_MERGED_EVENT if log and log.event_id else None,
        },
        "merge_log_id": str(log.id) if log else None,
    }
