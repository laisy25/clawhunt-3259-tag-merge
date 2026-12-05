"""引用注册表：覆盖范围、结构自检、非法注册与未登记类型。"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from app.references import (
    REGISTRY,
    ReferenceRegistry,
    ReferenceTable,
    UnregisteredReferenceType,
    build_default_registry,
)
from app.services import assign_tags, reference_counts

from .helpers import ORG_ID, SITE_ID, new_dictionary, new_enterprise, new_tag


EXPECTED_TYPES = {
    "member_enterprise",
    "supply_demand_item",
    "capability_card",
    "activity",
}


def test_registry_covers_four_business_object_types():
    assert set(REGISTRY.object_types()) == EXPECTED_TYPES
    assert REGISTRY.table_names() == (
        "member_enterprise_tag",
        "supply_demand_item_tag",
        "capability_card_tag",
        "activity_tag",
    )
    described = REGISTRY.describe()
    assert [item["object_type"] for item in described] == list(REGISTRY.object_types())
    assert all(item["object_fk"] != "tag_id" for item in described)


def test_registry_validate_passes_on_migrated_schema(session):
    problems = REGISTRY.validate(session, expected_object_types=EXPECTED_TYPES)
    assert problems == []


def test_registry_validate_detects_missing_table(session):
    class GhostModel:
        __tablename__ = "ghost_reference_table"
        object_fk = "thing_id"

    registry = build_default_registry()
    registry.register(ReferenceTable(object_type="ghost", label="幽灵对象", model=GhostModel))
    problems = registry.validate(session)
    assert problems and problems[0]["object_type"] == "ghost"
    assert problems[0]["problem"] == "引用表不存在"


def test_registry_validate_detects_missing_partial_unique_index(session):
    class NoIndexModel:
        __tablename__ = "activity_tag"  # 真表，但换一个不存在的对象外键
        object_fk = "enterprise_id"

    registry = ReferenceRegistry()
    registry.register(ReferenceTable(object_type="mismatch", label="错配对象", model=NoIndexModel))
    problems = registry.validate(session)
    assert problems and "部分唯一索引" in problems[0]["problem"]


def test_registry_rejects_duplicate_registration():
    registry = build_default_registry()
    spec = registry.specs()[0]
    with pytest.raises(ValueError):
        registry.register(spec)
    # 显式 replace 才允许覆盖
    assert registry.register(spec, replace=True) is spec


def test_registry_rejects_bad_identifier():
    class BadModel:
        __tablename__ = "Bad-Table"
        object_fk = "thing_id"

    with pytest.raises(ValueError):
        ReferenceTable(object_type="bad", label="坏表名", model=BadModel)

    class TagIdFk:
        __tablename__ = "ok_table"
        object_fk = "tag_id"

    with pytest.raises(ValueError):
        ReferenceTable(object_type="bad2", label="外键撞名", model=TagIdFk)


def test_unregistered_object_type_raises():
    with pytest.raises(UnregisteredReferenceType):
        REGISTRY.get("opportunity")


def test_assign_unregistered_object_type_raises(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="a", name="甲")
    enterprise = new_enterprise(session)
    session.commit()

    with pytest.raises(UnregisteredReferenceType):
        assign_tags(
            session,
            org_id=ORG_ID,
            site_id=SITE_ID,
            object_type="opportunity",
            object_id=enterprise.id,
            tag_ids=[source.id],
        )


def test_reference_counts_follow_registry(session):
    dictionary = new_dictionary(session)
    tag = new_tag(session, dictionary.id, code="a", name="甲")
    enterprise = new_enterprise(session)
    session.commit()
    assign_tags(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        object_type="member_enterprise",
        object_id=enterprise.id,
        tag_ids=[tag.id],
    )

    counts = reference_counts(session, ORG_ID, tag.id)
    assert set(counts) == EXPECTED_TYPES
    assert counts["member_enterprise"] == 1
    assert counts["activity"] == 0


def test_registry_table_has_foreign_key_to_tag(session):
    for spec in REGISTRY.specs():
        row = session.execute(
            text(
                """
                SELECT c.conname
                  FROM pg_constraint c
                  JOIN pg_class t ON t.oid = c.conrelid
                 WHERE t.relname = :table
                   AND c.contype = 'f'
                   AND pg_get_constraintdef(c.oid) LIKE '%REFERENCES taxonomy_tag%'
                """
            ),
            {"table": spec.table_name},
        ).all()
        assert row, spec.table_name


def test_no_unregistered_tag_reference_tables(session):
    """把「注册表之外没有其它引用表」变成可跑的证据：

    扫库内所有带 tag_id 外键、且表名以 _tag 结尾的表，与注册表逐一对齐。
    """

    rows = session.execute(
        text(
            """
            SELECT c.table_name
              FROM information_schema.columns c
             WHERE c.table_schema = current_schema()
               AND c.column_name = 'tag_id'
               AND c.table_name LIKE '%_tag'
             ORDER BY c.table_name
            """
        )
    ).scalars().all()

    assert set(rows) == set(REGISTRY.table_names())
    assert len(rows) == len(REGISTRY) == 4
