"""验收 1：合并后所有引用都指向目标标签，且没有重复引用。"""

from __future__ import annotations

import uuid

import pytest

from app.events import TAG_MERGED_EVENT, EventBus
from app.services import merge_tag
from sqlalchemy import text

from .helpers import (
    ORG_ID,
    SITE_ID,
    attach,
    count_live_references,
    event_rows,
    find_duplicate_live_rows,
    live_reference_tags,
    merge_log_rows,
    new_activity,
    new_card,
    new_dictionary,
    new_enterprise,
    new_item,
    new_tag,
    tag_row,
)


def build_fixture(session):
    """一套最小但覆盖四类对象的数据：两个对象同时挂着源标签与目标标签。"""

    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="new-energy", name="新能源", aliases=["绿能"])
    target = new_tag(
        session, dictionary.id, code="clean-energy", name="清洁能源", aliases=["洁净能源"]
    )
    child = new_tag(
        session, dictionary.id, code="energy-storage", name="储能", parent_id=source.id
    )
    unrelated = new_tag(session, dictionary.id, code="digital", name="数字化")

    enterprise = new_enterprise(session)
    item = new_item(session)
    card = new_card(session)
    activity = new_activity(session)

    # 企业与活动已经同时挂着目标标签 —— 合并后必须去重
    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=source.id)
    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=target.id)
    attach(session, object_type="supply_demand_item", object_id=item.id, tag_id=source.id)
    attach(session, object_type="capability_card", object_id=card.id, tag_id=source.id)
    attach(session, object_type="activity", object_id=activity.id, tag_id=source.id)
    attach(session, object_type="activity", object_id=activity.id, tag_id=target.id)
    # 无关标签的引用不应被合并影响
    attach(session, object_type="capability_card", object_id=card.id, tag_id=unrelated.id)
    session.commit()

    return {
        "dictionary": dictionary,
        "source": source,
        "target": target,
        "child": child,
        "unrelated": unrelated,
        "enterprise": enterprise,
        "item": item,
        "card": card,
        "activity": activity,
    }


def test_merge_migrates_references_of_all_registered_object_types(session):
    data = build_fixture(session)

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    assert result["ok"] is True
    assert result["already_merged"] is False
    assert result["migrated"] == {
        "member_enterprise": 0,
        "supply_demand_item": 1,
        "capability_card": 1,
        "activity": 0,
    }
    assert result["deduped"] == {
        "member_enterprise": 1,
        "supply_demand_item": 0,
        "capability_card": 0,
        "activity": 1,
    }
    assert result["migrated_total"] == 2
    assert result["deduped_total"] == 2

    # 四类对象身上，有效引用只剩目标标签
    for object_type, key in (
        ("member_enterprise", "enterprise"),
        ("supply_demand_item", "item"),
        ("capability_card", "card"),
        ("activity", "activity"),
    ):
        live = live_reference_tags(
            session, object_type=object_type, object_id=data[key].id
        )
        assert str(data["target"].id) in live, object_type
        assert str(data["source"].id) not in live, object_type

    # 全库范围内没有任何对象对同一标签存在两条有效引用
    assert find_duplicate_live_rows(session) == []
    # 源标签名下不再有有效引用
    assert sum(count_live_references(session, tag_id=data["source"].id).values()) == 0


def test_merge_dedupes_object_that_already_has_target_tag(session):
    data = build_fixture(session)

    merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    rows = session.execute(
        text(
            "SELECT count(*) FROM member_enterprise_tag "
            "WHERE org_id = :org AND enterprise_id = :obj AND tag_id = :tag AND deleted_at IS NULL"
        ),
        {
            "org": str(ORG_ID),
            "obj": str(data["enterprise"].id),
            "tag": str(data["target"].id),
        },
    ).scalar_one()
    assert int(rows) == 1

    # 重复的那条不是物理删除，而是软删留痕，便于审计「合并去重了多少条」
    soft_deleted = session.execute(
        text(
            "SELECT count(*) FROM member_enterprise_tag "
            "WHERE org_id = :org AND enterprise_id = :obj AND tag_id = :tag AND deleted_at IS NOT NULL"
        ),
        {
            "org": str(ORG_ID),
            "obj": str(data["enterprise"].id),
            "tag": str(data["source"].id),
        },
    ).scalar_one()
    assert int(soft_deleted) == 1


def test_merge_sets_source_status_and_records_target(session):
    data = build_fixture(session)

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
        actor="tester",
    )

    source = tag_row(session, data["source"].id)
    assert source["status"] == "merged"
    assert source["merged_into_id"] == str(data["target"].id)
    assert source["merged_at"] is not None
    assert source["merged_by"] == "tester"
    assert result["source"]["status"] == "merged"

    # 目标标签不受影响，仍是 active
    assert tag_row(session, data["target"].id)["status"] == "active"


def test_merge_folds_source_name_into_target_aliases(session):
    data = build_fixture(session)

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    aliases = tag_row(session, data["target"].id)["aliases"]
    assert "新能源" in aliases  # 源标签名称
    assert "绿能" in aliases  # 源标签原有别名
    assert "洁净能源" in aliases  # 目标原有别名保留
    assert aliases.count("新能源") == 1
    assert result["aliases_added"] == ["新能源", "绿能"]
    assert result["aliases_total"] == 3
    assert tag_row(session, data["target"].id)["aliases"] == ["洁净能源", "新能源", "绿能"]


def test_merge_emits_tag_merged_event_once(session):
    data = build_fixture(session)
    bus = EventBus()
    received: list[dict] = []
    bus.subscribe(TAG_MERGED_EVENT, received.append)

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
        bus=bus,
    )

    events = event_rows(session)
    assert len(events) == 1
    event = events[0]
    assert event["name"] == TAG_MERGED_EVENT
    assert event["aggregate_id"] == str(data["source"].id)
    assert event["published_at"] is not None
    assert event["payload"]["source_tag_id"] == str(data["source"].id)
    assert event["payload"]["target_tag_id"] == str(data["target"].id)
    assert event["payload"]["migrated_total"] == 2
    assert event["payload"]["deduped_total"] == 2
    assert event["payload"]["aliases_added"] == ["新能源", "绿能"]
    assert result["event"]["id"] == event["id"]

    assert len(received) == 1
    assert received[0]["name"] == TAG_MERGED_EVENT
    assert received[0]["payload"]["target_tag_id"] == str(data["target"].id)
    logs = merge_log_rows(session)
    assert len(logs) == 1
    assert logs[0]["event_id"] == event["id"]


def test_merge_is_idempotent_on_replay(session):
    data = build_fixture(session)
    first = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )
    alias_snapshot = tag_row(session, data["target"].id)["aliases"]

    second = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    assert second["already_merged"] is True
    assert second["migrated_total"] == first["migrated_total"]
    # 回放读到的是当时那次合并的结果，不会再次并入别名
    assert second["aliases_added"] == first["aliases_added"]
    assert tag_row(session, data["target"].id)["aliases"] == alias_snapshot
    assert len(event_rows(session)) == 1
    assert len(merge_log_rows(session)) == 1
    assert find_duplicate_live_rows(session) == []


def test_merge_reparents_child_tags_to_target(session):
    data = build_fixture(session)

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    assert result["children_reparented"] == 1
    parent = session.execute(
        text("SELECT parent_id FROM taxonomy_tag WHERE id = :id"),
        {"id": str(data["child"].id)},
    ).scalar_one()
    assert str(parent) == str(data["target"].id)


def test_assign_after_merge_redirects_old_tag_to_target(session):
    from app.services import assign_tags

    data = build_fixture(session)
    merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    fresh = new_enterprise(session)
    session.commit()
    result = assign_tags(
        session,
        org_id=ORG_ID,
        site_id=SITE_ID,
        object_type="member_enterprise",
        object_id=fresh.id,
        tag_ids=[data["source"].id],
        actor="tester",
        follow_merge=True,
    )

    assert result["redirected"] == [
        {"from": str(data["source"].id), "to": str(data["target"].id)}
    ]
    live = live_reference_tags(
        session, object_type="member_enterprise", object_id=fresh.id
    )
    assert live == [str(data["target"].id)]


def test_assign_to_merged_tag_is_rejected_without_writing(session):
    """合并后默认禁止再用源标签打标：409 且一条引用都不写。"""

    from app.errors import ApiError
    from app.services import assign_tags

    data = build_fixture(session)
    merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )
    fresh = new_enterprise(session)
    session.commit()

    with pytest.raises(ApiError) as excinfo:
        assign_tags(
            session,
            org_id=ORG_ID,
            site_id=SITE_ID,
            object_type="member_enterprise",
            object_id=fresh.id,
            tag_ids=[data["source"].id],
        )

    assert excinfo.value.status_code == 409
    assert excinfo.value.code == "tag_merged"
    assert excinfo.value.details["merged_into_id"] == str(data["target"].id)
    assert live_reference_tags(
        session, object_type="member_enterprise", object_id=fresh.id
    ) == []
    # 源标签名下依然没有任何有效引用
    assert sum(count_live_references(session, tag_id=data["source"].id).values()) == 0


def test_merge_does_not_touch_unrelated_tags(session):
    data = build_fixture(session)

    merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    live = live_reference_tags(
        session, object_type="capability_card", object_id=data["card"].id
    )
    assert str(data["unrelated"].id) in live
    assert tag_row(session, data["unrelated"].id)["status"] == "active"
    assert tag_row(session, data["unrelated"].id)["aliases"] == []


@pytest.mark.parametrize(
    ("object_type", "factory_name", "table"),
    [
        ("member_enterprise", "new_enterprise", "member_enterprise_tag"),
        ("supply_demand_item", "new_item", "supply_demand_item_tag"),
        ("capability_card", "new_card", "capability_card_tag"),
        ("activity", "new_activity", "activity_tag"),
    ],
)
def test_merge_each_object_type_migrates_to_target(session, object_type, factory_name, table):
    """四张引用表逐张验收：每张表都单独断言「源清零、目标承接」。"""

    data = build_fixture(session)
    factory = {
        "new_enterprise": new_enterprise,
        "new_item": new_item,
        "new_card": new_card,
        "new_activity": new_activity,
    }[factory_name]
    fresh = factory(session)
    attach(session, object_type=object_type, object_id=fresh.id, tag_id=data["source"].id)
    session.commit()

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )

    assert result["migrated"][object_type] >= 1
    live = live_reference_tags(session, object_type=object_type, object_id=fresh.id)
    assert live == [str(data["target"].id)]
    assert int(
        session.execute(
            text(f"SELECT count(*) FROM {table} WHERE org_id = :org AND tag_id = :tag AND deleted_at IS NULL"),
            {"org": str(ORG_ID), "tag": str(data["source"].id)},
        ).scalar_one()
    ) == 0
