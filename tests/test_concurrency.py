"""并发：同一源标签的两个合并按行锁串行，不产生重复引用、不互相拖死。"""

from __future__ import annotations

import threading

import pytest
from sqlalchemy.orm import sessionmaker

from app.errors import ApiError
from app.services import merge_tag

from .helpers import (
    ORG_ID,
    attach,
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


def seed(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="new-energy", name="新能源")
    target_a = new_tag(session, dictionary.id, code="clean-energy", name="清洁能源")
    target_b = new_tag(session, dictionary.id, code="green-energy", name="绿色能源")
    objects = {
        "member_enterprise": new_enterprise(session),
        "supply_demand_item": new_item(session),
        "capability_card": new_card(session),
        "activity": new_activity(session),
    }
    for object_type, obj in objects.items():
        attach(session, object_type=object_type, object_id=obj.id, tag_id=source.id)
    session.commit()
    return {
        "source": str(source.id),
        "target_a": str(target_a.id),
        "target_b": str(target_b.id),
        "objects": {k: str(v.id) for k, v in objects.items()},
    }


def run_merge(factory: sessionmaker, results: dict, key: str, source_id: str, target_id: str, barrier: threading.Barrier):
    db = factory()
    try:
        barrier.wait(timeout=10)
        out = merge_tag(
            db, org_id=ORG_ID, source_tag_id=source_id, into_tag_id=target_id
        )
        results[key] = {"ok": True, "result": out}
    except ApiError as exc:
        results[key] = {"ok": False, "code": exc.code, "status": exc.status_code}
    except Exception as exc:  # noqa: BLE001 - 测试里把意外异常也记下来
        results[key] = {"ok": False, "boom": repr(exc)}
    finally:
        db.close()


def test_concurrent_merges_of_same_source_serialize(factory, session):
    data = seed(session)
    results: dict = {}
    barrier = threading.Barrier(2)

    threads = [
        threading.Thread(
            target=run_merge, args=(factory, results, "a", data["source"], data["target_a"], barrier)
        ),
        threading.Thread(
            target=run_merge, args=(factory, results, "b", data["source"], data["target_b"], barrier)
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    outcomes = list(results.values())
    assert len(outcomes) == 2
    winners = [o for o in outcomes if o.get("ok")]
    losers = [o for o in outcomes if not o.get("ok")]
    assert len(winners) == 1, outcomes
    assert len(losers) == 1, outcomes
    assert "boom" not in losers[0], losers[0]
    assert losers[0]["status"] == 409
    assert losers[0]["code"] == "source_already_merged"

    winner_target = data["target_a"] if winners[0] is results.get("a") else data["target_b"]
    # 不论谁赢，四类对象的有效引用都只指向赢家的目标，且没有重复
    for object_type, object_id in data["objects"].items():
        assert live_reference_tags(
            session, object_type=object_type, object_id=object_id
        ) == [winner_target]
    assert find_duplicate_live_rows(session) == []
    assert len(event_rows(session)) == 1
    assert len(merge_log_rows(session)) == 1
    assert tag_row(session, data["source"])["status"] == "merged"


def test_opposite_direction_merge_does_not_deadlock(factory, session):
    data = seed(session)
    results: dict = {}
    barrier = threading.Barrier(2)

    threads = [
        threading.Thread(
            target=run_merge, args=(factory, results, "a", data["target_a"], data["target_b"], barrier)
        ),
        threading.Thread(
            target=run_merge, args=(factory, results, "b", data["target_b"], data["target_a"], barrier)
        ),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()

    outcomes = list(results.values())
    winners = [o for o in outcomes if o.get("ok")]
    assert len(winners) == 1, outcomes
    for outcome in outcomes:
        assert "boom" not in outcome, outcome
        if not outcome["ok"]:
            assert outcome["status"] in (400, 409)

    event_count = len(event_rows(session))
    assert event_count == 1
    assert find_duplicate_live_rows(session) == []
