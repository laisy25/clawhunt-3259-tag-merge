"""标签查询、引用统计与对象打标签（合并之外的读写路径）。"""

from __future__ import annotations

import uuid
from typing import Any, Iterable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import utcnow
from ..errors import conflict, invalid, not_found
from ..events import TAG_ASSIGNED_EVENT, EventBus, Outbox
from ..models import Dictionary, Tag
from ..references import REGISTRY, ReferenceRegistry


def tag_brief(tag: Tag) -> dict[str, Any]:
    return {
        "id": str(tag.id),
        "code": tag.code,
        "name": tag.name,
        "status": tag.status,
        "merged_into_id": str(tag.merged_into_id) if tag.merged_into_id else None,
        "aliases": list(tag.aliases or []),
        "parent_id": str(tag.parent_id) if tag.parent_id else None,
        "dictionary_id": str(tag.dictionary_id),
    }


def load_tag(
    session: Session,
    org_id: uuid.UUID,
    tag_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Tag:
    stmt = select(Tag).where(
        Tag.org_id == org_id, Tag.id == tag_id, Tag.deleted_at.is_(None)
    )
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    tag = session.execute(stmt).scalars().first()
    if tag is None:
        raise not_found(
            "tag_not_found", "标签不存在或不属于当前租户", {"tag_id": str(tag_id)}
        )
    return tag


def resolve_final_target(
    session: Session, org_id: uuid.UUID, tag: Tag, *, max_depth: int = 8
) -> tuple[Tag, list[str]]:
    """顺着 merged_into_id 走到最终标签；带环检测与深度上限。"""

    chain: list[str] = []
    current = tag
    seen: set[uuid.UUID] = set()
    while current.status == "merged" and current.merged_into_id is not None:
        if current.id in seen:
            raise conflict(
                "merged_chain_cycle",
                "标签合并链出现环，请人工修复 merged_into_id",
                {"tag_id": str(tag.id), "chain": chain},
            )
        seen.add(current.id)
        chain.append(str(current.merged_into_id))
        if len(chain) > max_depth:
            raise conflict(
                "merged_chain_too_long",
                "标签合并链过长，请先整理历史合并记录",
                {"tag_id": str(tag.id), "max_depth": max_depth},
            )
        nxt = session.execute(
            select(Tag).where(
                Tag.org_id == org_id,
                Tag.id == current.merged_into_id,
                Tag.deleted_at.is_(None),
            )
        ).scalars().first()
        if nxt is None:
            raise conflict(
                "merged_target_missing",
                "合并目标标签已不存在，请人工修复 merged_into_id",
                {"tag_id": str(tag.id), "merged_into_id": str(current.merged_into_id)},
            )
        current = nxt
    return current, chain


def reference_counts(
    session: Session,
    org_id: uuid.UUID,
    tag_id: uuid.UUID,
    *,
    registry: ReferenceRegistry | None = None,
) -> dict[str, int]:
    """按注册表逐张引用表统计有效引用数（软删的行不算）。"""

    registry = registry or REGISTRY
    counts: dict[str, int] = {}
    for spec in registry.specs():
        value = session.execute(
            text(
                f"SELECT count(*) FROM {spec.table_name} "
                f"WHERE org_id = :org_id AND tag_id = :tag_id AND deleted_at IS NULL"
            ),
            {"org_id": str(org_id), "tag_id": str(tag_id)},
        ).scalar_one()
        counts[spec.object_type] = int(value)
    return counts


def tag_detail(
    session: Session,
    org_id: uuid.UUID,
    tag_id: uuid.UUID,
    *,
    registry: ReferenceRegistry | None = None,
) -> dict[str, Any]:
    registry = registry or REGISTRY
    tag = load_tag(session, org_id, tag_id)
    final, chain = resolve_final_target(session, org_id, tag)
    return {
        "tag": tag_brief(tag),
        "merged_chain": chain,
        "final_target": tag_brief(final) if final.id != tag.id else None,
        "references": reference_counts(session, org_id, tag_id, registry=registry),
        "registry": registry.describe(),
    }


def resolve_tag_by_name(
    session: Session,
    org_id: uuid.UUID,
    *,
    dictionary_id: uuid.UUID,
    name: str,
    registry: ReferenceRegistry | None = None,
) -> dict[str, Any]:
    """按名字或别名找标签：合并后旧名仍然能解析到目标标签。"""

    wanted = (name or "").strip()
    if not wanted:
        raise invalid("invalid_name", "name 不能为空", {})
    base = select(Tag).where(
        Tag.org_id == org_id,
        Tag.dictionary_id == dictionary_id,
        Tag.deleted_at.is_(None),
        # merged 的源标签只作为墓碑保留，不参与名字/别名匹配：
        # 旧名能查到目标，靠的是合并时并入目标 aliases 的那一份。
        Tag.status != "merged",
    )
    tag = session.execute(base.where(Tag.name == wanted)).scalars().first()
    matched_by = "name"
    if tag is None:
        tag = session.execute(base.where(Tag.aliases.contains([wanted]))).scalars().first()
        matched_by = "alias"
    if tag is None:
        raise not_found(
            "tag_not_found",
            "该字典下没有匹配的标签名或别名",
            {"dictionary_id": str(dictionary_id), "name": wanted},
        )
    final, chain = resolve_final_target(session, org_id, tag)
    return {
        "matched_by": matched_by,
        "match": tag_brief(tag),
        "resolved": tag_brief(final),
        "merged_chain": chain,
        "references": reference_counts(session, org_id, final.id, registry=registry),
    }


def list_tags(
    session: Session,
    org_id: uuid.UUID,
    *,
    dictionary_id: uuid.UUID,
    include_merged: bool = False,
    keyword: str | None = None,
) -> dict[str, Any]:
    stmt = select(Tag).where(
        Tag.org_id == org_id,
        Tag.dictionary_id == dictionary_id,
        Tag.deleted_at.is_(None),
    )
    if not include_merged:
        stmt = stmt.where(Tag.status != "merged")
    if keyword:
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        stmt = stmt.where(Tag.name.ilike(like, escape="\\") | Tag.code.ilike(like, escape="\\"))
    tags = list(session.execute(stmt.order_by(Tag.sort_no, Tag.code)).scalars())
    return {
        "total": len(tags),
        "dictionary_id": str(dictionary_id),
        "include_merged": include_merged,
        "items": [tag_brief(t) for t in tags],
    }


def get_dictionary(session: Session, org_id: uuid.UUID, dictionary_id: uuid.UUID) -> Dictionary:
    row = session.execute(
        select(Dictionary).where(
            Dictionary.org_id == org_id,
            Dictionary.id == dictionary_id,
            Dictionary.deleted_at.is_(None),
        )
    ).scalars().first()
    if row is None:
        raise not_found(
            "dictionary_not_found", "字典不存在或不属于当前租户", {"dictionary_id": str(dictionary_id)}
        )
    return row


def object_tag_rows(
    session: Session,
    org_id: uuid.UUID,
    *,
    object_type: str,
    object_id: uuid.UUID,
    registry: ReferenceRegistry | None = None,
) -> list[dict[str, Any]]:
    """某个对象身上的标签（按注册表定位引用表）。"""

    registry = registry or REGISTRY
    spec = registry.get(object_type)
    rows = session.execute(
        text(
            f"SELECT t.id, t.code, t.name, t.status, t.merged_into_id, t.aliases "
            f"FROM {spec.table_name} r JOIN taxonomy_tag t ON t.id = r.tag_id "
            f"WHERE r.org_id = :org_id AND r.{spec.object_fk} = :object_id "
            f"AND r.deleted_at IS NULL ORDER BY t.code"
        ),
        {"org_id": str(org_id), "object_id": str(object_id)},
    ).all()
    return [
        {
            "id": str(r[0]),
            "code": r[1],
            "name": r[2],
            "status": r[3],
            "merged_into_id": str(r[4]) if r[4] else None,
            "aliases": list(r[5] or []),
        }
        for r in rows
    ]


def assign_tags(
    session: Session,
    *,
    org_id: uuid.UUID,
    site_id: uuid.UUID,
    object_type: str,
    object_id: uuid.UUID,
    tag_ids: Iterable[uuid.UUID],
    actor: str = "system",
    registry: ReferenceRegistry | None = None,
    follow_merge: bool = False,
    outbox: Outbox | None = None,
    bus: EventBus | None = None,
) -> dict[str, Any]:
    """给业务对象打标签。

    - 传入已合并（merged）的标签默认 409 `tag_merged`，并回目标 id：合并后不允许再往源标签加引用；
      需要兼容老客户端时可显式 `follow_merge=True`，自动纠正到最终目标标签；
    - 传入已废弃（deprecated）的标签直接 409；
    - 先对标签行加行锁，合并事务与打标签事务因此串行，迁移期间不会冒出新引用。
    """

    registry = registry or REGISTRY
    spec = registry.get(object_type)
    wanted: list[uuid.UUID] = []
    for tag_id in tag_ids:
        if tag_id not in wanted:
            wanted.append(tag_id)
    if not wanted:
        raise invalid("empty_tag_ids", "tag_ids 不能为空", {})

    locked = session.execute(
        select(Tag)
        .where(Tag.org_id == org_id, Tag.id.in_(sorted(wanted, key=str)), Tag.deleted_at.is_(None))
        .order_by(Tag.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalars().all()
    found = {t.id: t for t in locked}
    missing = [str(t) for t in wanted if t not in found]
    if missing:
        raise not_found("tag_not_found", "部分标签不存在或不属于当前租户", {"missing_tag_ids": missing})

    redirected: list[dict[str, str]] = []
    resolved_ids: list[uuid.UUID] = []
    for tag_id in wanted:
        tag = found[tag_id]
        if tag.status == "merged":
            # 合并后的源标签是墓碑：默认直接 409，避免「合并完又冒出新引用」；
            # 老客户端还会拿旧 id 打标时可以显式 follow_merge=True 纠正到目标标签。
            final, _chain = resolve_final_target(session, org_id, tag)
            if not follow_merge:
                raise conflict(
                    "tag_merged",
                    "标签已合并，请改用 merged_into_id 指向的目标标签",
                    {"tag_id": str(tag.id), "merged_into_id": str(final.id)},
                )
            if final.id != tag.id:
                redirected.append({"from": str(tag.id), "to": str(final.id)})
            candidate = final
        else:
            candidate = tag
        if candidate.status == "deprecated":
            raise conflict(
                "tag_deprecated",
                "已废弃的标签不能再被新对象选用，请改用替代标签",
                {"tag_id": str(candidate.id)},
            )
        if candidate.id not in resolved_ids:
            resolved_ids.append(candidate.id)

    now = utcnow()
    inserted = 0
    for tag_id in resolved_ids:
        result = session.execute(
            text(
                f"INSERT INTO {spec.table_name} "
                f"(id, org_id, site_id, {spec.object_fk}, tag_id, created_at, created_by, updated_at) "
                f"VALUES (:id, :org_id, :site_id, :object_id, :tag_id, :now, :actor, :now) "
                f"ON CONFLICT (org_id, {spec.object_fk}, tag_id) WHERE deleted_at IS NULL DO NOTHING"
            ),
            {
                "id": str(uuid.uuid4()),
                "org_id": str(org_id),
                "site_id": str(site_id),
                "object_id": str(object_id),
                "tag_id": str(tag_id),
                "now": now,
                "actor": actor,
            },
        )
        inserted += int(result.rowcount or 0)

    outbox = outbox or Outbox(session)
    outbox.emit(
        name=TAG_ASSIGNED_EVENT,
        aggregate_type=spec.object_type,
        aggregate_id=object_id,
        payload={
            "object_type": spec.object_type,
            "object_id": str(object_id),
            "tag_ids": [str(t) for t in resolved_ids],
            "redirected": redirected,
            "inserted": inserted,
            "actor": actor,
        },
        org_id=org_id,
        site_id=site_id,
    )
    session.commit()
    outbox.dispatch(bus)
    return {
        "object_type": spec.object_type,
        "object_id": str(object_id),
        "tag_ids": [str(t) for t in resolved_ids],
        "redirected": redirected,
        "inserted": inserted,
        "items": object_tag_rows(
            session, org_id, object_type=object_type, object_id=object_id, registry=registry
        ),
    }
