"""测试公用动作：造数据、查引用、装故障触发器。"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.seed import (
    DEFAULT_ORG_ID,
    DEFAULT_SITE_ID,
    link_tag,
    make_dictionary,
    make_object,
    make_tag,
)

ORG_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")
OTHER_ORG_ID = uuid.UUID("33333333-3333-3333-3333-333333333333")

REF_TABLES = {
    "member_enterprise": ("member_enterprise_tag", "enterprise_id"),
    "supply_demand_item": ("supply_demand_item_tag", "item_id"),
    "capability_card": ("capability_card_tag", "card_id"),
    "activity": ("activity_tag", "activity_id"),
}

def new_dictionary(session: Session, *, code: str = "industry", name: str = "行业标签", org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    dictionary = make_dictionary(session, org_id=org_id, site_id=site_id, code=code, name=name)
    session.flush()
    return dictionary


def new_tag(
    session: Session,
    dictionary_id: uuid.UUID,
    *,
    code: str,
    name: str,
    parent_id: uuid.UUID | None = None,
    aliases: list[str] | None = None,
    org_id: uuid.UUID = ORG_ID,
    site_id: uuid.UUID = SITE_ID,
):
    tag = make_tag(
        session,
        org_id=org_id,
        site_id=site_id,
        dictionary_id=dictionary_id,
        code=code,
        name=name,
        parent_id=parent_id,
        aliases=aliases,
    )
    session.flush()
    return tag


def new_enterprise(session: Session, *, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    return make_object(session, "member_enterprise", org_id=org_id, site_id=site_id)


def new_item(session: Session, *, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    return make_object(session, "supply_demand_item", org_id=org_id, site_id=site_id)


def new_card(session: Session, *, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    return make_object(session, "capability_card", org_id=org_id, site_id=site_id)


def new_activity(session: Session, *, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    return make_object(session, "activity", org_id=org_id, site_id=site_id)


def attach(session: Session, *, object_type: str, object_id: uuid.UUID, tag_id: uuid.UUID, org_id: uuid.UUID = ORG_ID, site_id: uuid.UUID = SITE_ID):
    return link_tag(
        session, object_type=object_type, object_id=object_id, tag_id=tag_id, org_id=org_id, site_id=site_id
    )


def live_reference_tags(session: Session, *, object_type: str, object_id: uuid.UUID, org_id: uuid.UUID = ORG_ID) -> list[str]:
    table, fk = REF_TABLES[object_type]
    rows = session.execute(
        text(
            f"SELECT tag_id FROM {table} "
            f"WHERE org_id = :org AND {fk} = :obj AND deleted_at IS NULL ORDER BY created_at"
        ),
        {"org": str(org_id), "obj": str(object_id)},
    ).scalars().all()
    return [str(r) for r in rows]


def count_live_references(session: Session, *, tag_id: uuid.UUID, org_id: uuid.UUID = ORG_ID) -> dict[str, int]:
    out: dict[str, int] = {}
    for object_type, (table, _fk) in REF_TABLES.items():
        out[object_type] = int(
            session.execute(
                text(
                    f"SELECT count(*) FROM {table} "
                    f"WHERE org_id = :org AND tag_id = :tag AND deleted_at IS NULL"
                ),
                {"org": str(org_id), "tag": str(tag_id)},
            ).scalar_one()
        )
    return out


def count_all_reference_rows(session: Session, *, tag_id: uuid.UUID, org_id: uuid.UUID = ORG_ID) -> dict[str, int]:
    """含软删行：回滚后行数应与合并前完全一致。"""

    out: dict[str, int] = {}
    for object_type, (table, _fk) in REF_TABLES.items():
        out[object_type] = int(
            session.execute(
                text(f"SELECT count(*) FROM {table} WHERE org_id = :org AND tag_id = :tag"),
                {"org": str(org_id), "tag": str(tag_id)},
            ).scalar_one()
        )
    return out


def find_duplicate_live_rows(session: Session) -> list[dict[str, Any]]:
    """全库扫一遍：同一对象对同一标签是否残留多条有效引用。"""

    duplicates: list[dict[str, Any]] = []
    for object_type, (table, fk) in REF_TABLES.items():
        rows = session.execute(
            text(
                f"SELECT {fk}, tag_id, count(*) AS c FROM {table} "
                f"WHERE deleted_at IS NULL GROUP BY {fk}, tag_id HAVING count(*) > 1"
            )
        ).all()
        for row in rows:
            duplicates.append({"object_type": object_type, "object_id": str(row[0]), "tag_id": str(row[1]), "count": int(row[2])})
    return duplicates


def tag_row(session: Session, tag_id: uuid.UUID) -> dict[str, Any]:
    row = session.execute(
        text(
            "SELECT status, merged_into_id, merged_at, merged_by, aliases FROM taxonomy_tag WHERE id = :id"
        ),
        {"id": str(tag_id)},
    ).one()
    return {
        "status": row[0],
        "merged_into_id": str(row[1]) if row[1] else None,
        "merged_at": row[2],
        "merged_by": row[3],
        "aliases": list(row[4] or []),
    }


def install_failing_trigger(session: Session, table: str, *, name: str = "trg_merge_fault") -> None:
    """在引用表上装一个必抛错的触发器：模拟迁移中途数据库侧失败。"""

    session.execute(
        text(
            f"""
            CREATE OR REPLACE FUNCTION merge_fault_abort() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'merge fault injection on %', TG_TABLE_NAME
                    USING ERRCODE = 'P0001';
            END;
            $$ LANGUAGE plpgsql
            """
        )
    )
    session.execute(
        text(
            f"CREATE TRIGGER {name} BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION merge_fault_abort()"
        )
    )
    session.commit()


def drop_failing_trigger(session: Session, table: str, *, name: str = "trg_merge_fault") -> None:
    session.execute(text(f"DROP TRIGGER IF EXISTS {name} ON {table}"))
    session.execute(text("DROP FUNCTION IF EXISTS merge_fault_abort() CASCADE"))
    session.commit()


def event_rows(session: Session, name: str = "taxonomy.tag_merged") -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            "SELECT id, name, aggregate_id, payload, published_at, attempts "
            "FROM domain_event WHERE name = :name ORDER BY occurred_at"
        ),
        {"name": name},
    ).all()
    return [
        {
            "id": str(r[0]),
            "name": r[1],
            "aggregate_id": str(r[2]),
            "payload": r[3],
            "published_at": r[4],
            "attempts": r[5],
        }
        for r in rows
    ]


def merge_log_rows(session: Session) -> list[dict[str, Any]]:
    rows = session.execute(
        text(
            "SELECT id, source_tag_id, target_tag_id, migrated, deduped, aliases_added, "
            "children_reparented, event_id FROM taxonomy_tag_merge ORDER BY created_at"
        )
    ).all()
    return [
        {
            "id": str(r[0]),
            "source_tag_id": str(r[1]),
            "target_tag_id": str(r[2]),
            "migrated": r[3],
            "deduped": r[4],
            "aliases_added": list(r[5] or []),
            "children_reparented": r[6],
            "event_id": str(r[7]) if r[7] else None,
        }
        for r in rows
    ]


__all__ = [
    "ORG_ID",
    "SITE_ID",
    "OTHER_ORG_ID",
    "REF_TABLES",
    "new_dictionary",
    "new_tag",
    "new_enterprise",
    "new_item",
    "new_card",
    "new_activity",
    "attach",
    "live_reference_tags",
    "count_live_references",
    "count_all_reference_rows",
    "find_duplicate_live_rows",
    "tag_row",
    "install_failing_trigger",
    "drop_failing_trigger",
    "event_rows",
    "merge_log_rows",
    "DEFAULT_ORG_ID",
    "DEFAULT_SITE_ID",
]
