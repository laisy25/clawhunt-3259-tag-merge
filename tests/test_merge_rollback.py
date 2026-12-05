"""验收 2：迁移中途失败时整体回滚，源标签状态不变。

故障不是 mock 出来的：在 activity_tag 上装一个 BEFORE UPDATE 必抛错的触发器，
合并按注册表顺序迁到第四张表时数据库侧真实失败，前两张表已经改过的行必须一起回滚。
"""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.references import ReferenceTable, build_default_registry
from app.services import merge_tag

from .helpers import (
    ORG_ID,
    attach,
    count_all_reference_rows,
    count_live_references,
    drop_failing_trigger,
    event_rows,
    find_duplicate_live_rows,
    install_failing_trigger,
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
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="new-energy", name="新能源", aliases=["绿能"])
    target = new_tag(session, dictionary.id, code="clean-energy", name="清洁能源", aliases=["洁净能源"])

    enterprise = new_enterprise(session)
    item = new_item(session)
    card = new_card(session)
    activity = new_activity(session)

    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=source.id)
    attach(session, object_type="supply_demand_item", object_id=item.id, tag_id=source.id)
    attach(session, object_type="capability_card", object_id=card.id, tag_id=source.id)
    attach(session, object_type="activity", object_id=activity.id, tag_id=source.id)
    session.commit()

    return {
        "source": source,
        "target": target,
        "enterprise": enterprise,
        "item": item,
        "card": card,
        "activity": activity,
    }


def snapshot(session, data) -> dict:
    return {
        "source": tag_row(session, data["source"].id),
        "target_aliases": tag_row(session, data["target"].id)["aliases"],
        "refs": count_all_reference_rows(session, tag_id=data["source"].id),
        "live_enterprise": live_reference_tags(
            session, object_type="member_enterprise", object_id=data["enterprise"].id
        ),
        "live_item": live_reference_tags(
            session, object_type="supply_demand_item", object_id=data["item"].id
        ),
        "live_card": live_reference_tags(
            session, object_type="capability_card", object_id=data["card"].id
        ),
        "live_activity": live_reference_tags(
            session, object_type="activity", object_id=data["activity"].id
        ),
        "events": len(event_rows(session)),
        "logs": len(merge_log_rows(session)),
    }


@pytest.mark.parametrize(
    "failing_table",
    ["member_enterprise_tag", "supply_demand_item_tag", "capability_card_tag", "activity_tag"],
)
def test_midway_failure_rolls_back_and_leaves_source_active(session, failing_table):
    """迁移到第 1/2/3/4 张表时失败，整体都要回滚（四张表各跑一遍）。"""

    data = build_fixture(session)
    before = snapshot(session, data)
    assert before["source"]["status"] == "active"

    install_failing_trigger(session, failing_table)
    try:
        with pytest.raises(DBAPIError) as excinfo:
            merge_tag(
                session,
                org_id=ORG_ID,
                source_tag_id=data["source"].id,
                into_tag_id=data["target"].id,
            )
        assert f"merge fault injection on {failing_table}" in str(excinfo.value)
    finally:
        drop_failing_trigger(session, failing_table)

    after = snapshot(session, data)
    # 源标签状态与合并痕迹完全没变
    assert after["source"]["status"] == "active"
    assert after["source"]["merged_into_id"] is None
    assert after["source"]["merged_at"] is None
    assert after["target_aliases"] == before["target_aliases"] == ["洁净能源"]
    # 四张引用表的行数一条不差：失败点之前已经改过的行也回滚了
    assert after["refs"] == before["refs"] == {
        "member_enterprise": 1,
        "supply_demand_item": 1,
        "capability_card": 1,
        "activity": 1,
    }
    assert after["live_enterprise"] == before["live_enterprise"] == [str(data["source"].id)]
    assert after["live_item"] == [str(data["source"].id)]
    assert after["live_card"] == [str(data["source"].id)]
    assert after["live_activity"] == [str(data["source"].id)]
    # 事件与流水都不该留下
    assert after["events"] == 0
    assert after["logs"] == 0
    assert find_duplicate_live_rows(session) == []
    assert sum(count_live_references(session, tag_id=data["target"].id).values()) == 0


def test_retry_after_fault_removal_succeeds_and_is_consistent(session):
    data = build_fixture(session)
    install_failing_trigger(session, "activity_tag")
    try:
        with pytest.raises(DBAPIError):
            merge_tag(
                session,
                org_id=ORG_ID,
                source_tag_id=data["source"].id,
                into_tag_id=data["target"].id,
            )
    finally:
        drop_failing_trigger(session, "activity_tag")

    result = merge_tag(
        session,
        org_id=ORG_ID,
        source_tag_id=data["source"].id,
        into_tag_id=data["target"].id,
    )
    assert result["migrated_total"] == 4
    assert tag_row(session, data["source"].id)["status"] == "merged"
    assert len(event_rows(session)) == 1
    assert find_duplicate_live_rows(session) == []
    for object_type, key in (
        ("member_enterprise", "enterprise"),
        ("supply_demand_item", "item"),
        ("capability_card", "card"),
        ("activity", "activity"),
    ):
        assert live_reference_tags(
            session, object_type=object_type, object_id=data[key].id
        ) == [str(data["target"].id)]


def test_registry_entry_with_missing_table_rolls_back_everything(session):
    """注册表是数据驱动的：写错表名时，前面已经迁完的表也必须回滚。"""

    class PhantomModel:
        __tablename__ = "phantom_tag_table"
        object_fk = "activity_id"

    registry = build_default_registry()
    registry.register(
        ReferenceTable(object_type="phantom", label="未建表的对象", model=PhantomModel)
    )

    data = build_fixture(session)
    before = snapshot(session, data)

    with pytest.raises(DBAPIError) as excinfo:
        merge_tag(
            session,
            org_id=ORG_ID,
            source_tag_id=data["source"].id,
            into_tag_id=data["target"].id,
            registry=registry,
        )
    assert "phantom_tag_table" in str(excinfo.value)

    after = snapshot(session, data)
    assert after["refs"] == before["refs"]
    assert after["source"]["status"] == "active"
    assert after["events"] == 0
    assert after["logs"] == 0
    assert after["target_aliases"] == ["洁净能源"]
