"""验收 3：跨字典合并返回 400；顺带覆盖 400/404/409 的其它边界。"""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from app.errors import ApiError
from app.services import merge_tag

from .helpers import (
    ORG_ID,
    OTHER_ORG_ID,
    SITE_ID,
    attach,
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


def build_two_dictionaries(session):
    industry = new_dictionary(session, code="industry", name="行业标签")
    region = new_dictionary(session, code="region", name="区域标签")
    source = new_tag(session, industry.id, code="new-energy", name="新能源")
    target_other = new_tag(session, region.id, code="other-city", name="异地")
    enterprise = new_enterprise(session)
    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=source.id)
    session.commit()
    return {
        "industry": industry,
        "region": region,
        "source": source,
        "target_other": target_other,
        "enterprise": enterprise,
    }


def test_cross_dictionary_merge_returns_400(session):
    data = build_two_dictionaries(session)

    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session,
            org_id=ORG_ID,
            source_tag_id=data["source"].id,
            into_tag_id=data["target_other"].id,
        )

    error = excinfo.value
    assert error.status_code == 400
    assert error.code == "cross_dictionary_merge"
    assert error.details["source_dictionary_id"] == str(data["industry"].id)
    assert error.details["target_dictionary_id"] == str(data["region"].id)

    # 拒绝发生在任何写入之前：源标签仍是 active，引用没动，也没有事件
    assert tag_row(session, data["source"].id)["status"] == "active"
    assert live_reference_tags(
        session, object_type="member_enterprise", object_id=data["enterprise"].id
    ) == [str(data["source"].id)]
    assert merge_log_rows(session) == []
    assert find_duplicate_live_rows(session) == []


def test_cross_dictionary_merge_http_returns_400(client: TestClient, session):
    data = build_two_dictionaries(session)

    response = client.post(
        f"/api/taxonomy/tags/{data['source'].id}/merge",
        json={"into_id": str(data["target_other"].id)},
    )

    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "cross_dictionary_merge"
    assert body["error"]["details"]["target_dictionary_id"] == str(data["region"].id)


def test_merge_into_self_returns_400(session):
    data = build_two_dictionaries(session)
    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session,
            org_id=ORG_ID,
            source_tag_id=data["source"].id,
            into_tag_id=data["source"].id,
        )
    assert excinfo.value.status_code == 400
    assert excinfo.value.code == "merge_into_self"


def test_merge_into_descendant_returns_400(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="parent", name="能源")
    child = new_tag(session, dictionary.id, code="child", name="光伏", parent_id=source.id)
    session.commit()

    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session, org_id=ORG_ID, source_tag_id=source.id, into_tag_id=child.id
        )
    assert excinfo.value.status_code == 400
    assert excinfo.value.code == "merge_into_descendant"
    assert tag_row(session, source.id)["status"] == "active"


def test_merge_into_deprecated_target_returns_409(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="a", name="甲")
    deprecated = new_tag(session, dictionary.id, code="b", name="乙")
    deprecated.status = "deprecated"
    session.commit()

    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session, org_id=ORG_ID, source_tag_id=source.id, into_tag_id=deprecated.id
        )
    assert excinfo.value.status_code == 409
    assert excinfo.value.code == "target_deprecated"
    assert tag_row(session, source.id)["status"] == "active"


def test_merge_into_already_merged_target_redirects_to_final(session):
    dictionary = new_dictionary(session)
    first = new_tag(session, dictionary.id, code="a", name="新能源")
    second = new_tag(session, dictionary.id, code="b", name="清洁能源")
    final = new_tag(session, dictionary.id, code="c", name="绿色能源")
    item = new_item(session)
    attach(session, object_type="supply_demand_item", object_id=item.id, tag_id=first.id)
    session.commit()

    merge_tag(session, org_id=ORG_ID, source_tag_id=second.id, into_tag_id=final.id)
    result = merge_tag(session, org_id=ORG_ID, source_tag_id=first.id, into_tag_id=second.id)

    # 目标已经是 merged，合并自动落到最终标签
    assert result["target"]["id"] == str(final.id)
    assert result["redirected_from"] == str(second.id)
    assert tag_row(session, first.id)["merged_into_id"] == str(final.id)
    assert tag_row(session, first.id)["status"] == "merged"
    assert live_reference_tags(
        session, object_type="supply_demand_item", object_id=item.id
    ) == [str(final.id)]
    # 旧名沿两条合并链都应该还能解析（别名逐级并入）
    aliases = tag_row(session, final.id)["aliases"]
    assert "新能源" in aliases and "清洁能源" in aliases


def test_merge_source_into_other_target_after_merge_returns_409(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="a", name="新能源")
    target = new_tag(session, dictionary.id, code="b", name="清洁能源")
    other = new_tag(session, dictionary.id, code="c", name="绿色能源")
    session.commit()

    merge_tag(session, org_id=ORG_ID, source_tag_id=source.id, into_tag_id=target.id)
    with pytest.raises(ApiError) as excinfo:
        merge_tag(session, org_id=ORG_ID, source_tag_id=source.id, into_tag_id=other.id)
    assert excinfo.value.status_code == 409
    assert excinfo.value.code == "source_already_merged"
    assert tag_row(session, source.id)["merged_into_id"] == str(target.id)


def test_merge_across_orgs_returns_404(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="a", name="新能源")
    target = new_tag(session, dictionary.id, code="b", name="清洁能源")
    session.commit()

    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session,
            org_id=OTHER_ORG_ID,
            source_tag_id=source.id,
            into_tag_id=target.id,
        )
    assert excinfo.value.status_code == 404
    assert excinfo.value.code == "tag_not_found"
    assert tag_row(session, source.id)["status"] == "active"


def test_merge_unknown_target_returns_404(session):
    dictionary = new_dictionary(session)
    source = new_tag(session, dictionary.id, code="a", name="新能源")
    session.commit()

    with pytest.raises(ApiError) as excinfo:
        merge_tag(
            session,
            org_id=ORG_ID,
            source_tag_id=source.id,
            into_tag_id=uuid.uuid4(),
        )
    assert excinfo.value.status_code == 404
    assert excinfo.value.code == "tag_not_found"
