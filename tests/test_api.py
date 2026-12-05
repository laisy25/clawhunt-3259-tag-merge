"""HTTP 层：合并接口、详情、别名解析、引用统计与租户隔离。"""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from .helpers import (
    OTHER_ORG_ID,
    SITE_ID,
    attach,
    new_activity,
    new_card,
    new_dictionary,
    new_enterprise,
    new_item,
    new_tag,
)


def build(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="new-energy", name="新能源", aliases=["绿能"])
    target = new_tag(session, dictionary.id, code="clean-energy", name="清洁能源")
    enterprise = new_enterprise(session)
    attendee = new_activity(session)
    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=source.id)
    attach(session, object_type="activity", object_id=attendee.id, tag_id=source.id)
    session.commit()
    return {
        "dictionary": dictionary,
        "source": source,
        "target": target,
        "enterprise": enterprise,
        "activity": attendee,
    }


def test_merge_endpoint_returns_summary(client: TestClient, session):
    data = build(session)

    response = client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
        headers={"X-Actor": "api-tester"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["already_merged"] is False
    assert body["source"]["status"] == "merged"
    assert body["source"]["merged_into_id"] == str(data["target"].id)
    assert body["target"]["id"] == str(data["target"].id)
    assert body["migrated_total"] == 2
    assert body["deduped_total"] == 0
    assert body["aliases_added"] == ["新能源", "绿能"]
    assert body["event"]["name"] == "taxonomy.tag_merged"
    assert body["merge_log_id"]


def test_merge_endpoint_is_idempotent(client: TestClient, session):
    data = build(session)
    first = client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
    )
    second = client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.json()["already_merged"] is True


def test_tag_detail_after_merge(client: TestClient, session):
    data = build(session)
    client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
    )

    detail = client.get(f"/api/taxonomy/tags/{data['source'].id}").json()
    assert detail["tag"]["status"] == "merged"
    assert detail["merged_chain"] == [str(data["target"].id)]
    assert detail["final_target"]["id"] == str(data["target"].id)
    assert detail["references"]["member_enterprise"] == 0
    assert detail["references"]["activity"] == 0

    target_detail = client.get(f"/api/taxonomy/tags/{data['target'].id}").json()
    assert target_detail["references"]["member_enterprise"] == 1
    assert target_detail["references"]["activity"] == 1


def test_references_endpoint_counts(client: TestClient, session):
    data = build(session)

    body = client.get(f"/api/taxonomy/tags/{data['source'].id}/references").json()
    assert body["status"] == "active"
    assert body["references"] == {
        "member_enterprise": 1,
        "supply_demand_item": 0,
        "capability_card": 0,
        "activity": 1,
    }


def test_resolve_endpoint_returns_alias_match(client: TestClient, session):
    data = build(session)
    client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
    )

    body = client.get(
        "/api/taxonomy/tags/resolve",
        params={"dictionary_id": str(data["dictionary"].id), "name": "新能源"},
    ).json()
    assert body["matched_by"] == "alias"
    assert body["resolved"]["id"] == str(data["target"].id)


def test_healthz_lists_registry(client: TestClient):
    body = client.get("/api/taxonomy/healthz").json()
    assert body["ok"] is True
    assert {item["object_type"] for item in body["registry"]} == {
        "member_enterprise",
        "supply_demand_item",
        "capability_card",
        "activity",
    }


def test_merge_endpoint_404_for_unknown_tag(client: TestClient, session):
    data = build(session)
    response = client.post(
        f"/api/taxonomy/tags/{uuid.uuid4()}/merge",
        json={"into_id": str(data["target"].id)},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "tag_not_found"


def test_merge_endpoint_422_for_bad_uuid(client: TestClient, session):
    data = build(session)
    response = client.post(
        "/api/taxonomy/tags/not-a-uuid/merge",
        json={"into_id": str(data["target"].id)},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_merge_endpoint_422_when_into_id_missing(client: TestClient, session):
    data = build(session)
    response = client.post(f"/api/taxonomy/tags/{data['source'].id}/merge", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_org_header_isolates_tenants(client: TestClient, session):
    data = build(session)
    response = client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target"].id)},
        headers={"X-Org-Id": str(OTHER_ORG_ID), "X-Site-Id": str(SITE_ID)},
    )
    assert response.status_code == 404
    # 另一个租户的调用没有动到原租户的数据
    detail = client.get(f"/api/taxonomy/tags/{data['source'].id}").json()
    assert detail["tag"]["status"] == "active"
