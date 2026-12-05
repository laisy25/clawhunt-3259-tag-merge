"""别名保留：合并后旧名（源标签名 / 源标签别名）仍能解析到目标标签。"""

from __future__ import annotations

import pytest

from app.errors import ApiError
from app.services import merge_tag, resolve_tag_by_name

from .helpers import (
    ORG_ID,
    attach,
    new_card,
    new_dictionary,
    new_enterprise,
    new_tag,
)


def build(session):
    dictionary = new_dictionary(session)
    source = new_tag(
        session, dictionary.id, code="new-energy", name="新能源", aliases=["绿能", "清洁能源"]
    )
    target = new_tag(
        session, dictionary.id, code="clean-energy", name="清洁能源", aliases=["洁净能源"]
    )
    enterprise = new_enterprise(session)
    card = new_card(session)
    attach(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=source.id)
    attach(session, object_type="capability_card", object_id=card.id, tag_id=source.id)
    session.commit()
    merge_tag(session, org_id=ORG_ID, source_tag_id=source.id, into_tag_id=target.id)
    return {"dictionary": dictionary, "source": source, "target": target}


def test_resolve_old_name_after_merge(session):
    data = build(session)

    result = resolve_tag_by_name(
        session, ORG_ID, dictionary_id=data["dictionary"].id, name="新能源"
    )

    assert result["matched_by"] == "alias"
    assert result["match"]["id"] == str(data["target"].id)
    assert result["resolved"]["id"] == str(data["target"].id)
    assert result["merged_chain"] == []
    # 引用统计已归到目标标签：企业 1 条、能力卡 1 条
    assert result["references"]["member_enterprise"] == 1
    assert result["references"]["capability_card"] == 1


def test_resolve_source_alias_after_merge(session):
    data = build(session)

    result = resolve_tag_by_name(
        session, ORG_ID, dictionary_id=data["dictionary"].id, name="绿能"
    )
    assert result["matched_by"] == "alias"
    assert result["resolved"]["id"] == str(data["target"].id)


def test_resolve_exact_name_wins_over_alias(session):
    data = build(session)

    # 「清洁能源」既是目标标签的名字，也出现在源标签的别名里：名字优先
    result = resolve_tag_by_name(
        session, ORG_ID, dictionary_id=data["dictionary"].id, name="清洁能源"
    )
    assert result["matched_by"] == "name"
    assert result["match"]["id"] == str(data["target"].id)


def test_resolve_unknown_name_returns_404(session):
    data = build(session)

    with pytest.raises(ApiError) as excinfo:
        resolve_tag_by_name(
            session, ORG_ID, dictionary_id=data["dictionary"].id, name="并不存在的标签"
        )
    assert excinfo.value.status_code == 404
    assert excinfo.value.code == "tag_not_found"


def test_resolve_empty_name_returns_422(session):
    data = build(session)

    with pytest.raises(ApiError) as excinfo:
        resolve_tag_by_name(session, ORG_ID, dictionary_id=data["dictionary"].id, name="   ")
    assert excinfo.value.status_code == 422
    assert excinfo.value.code == "invalid_name"


def test_resolve_keeps_alias_deduped(session):
    data = build(session)
    session.refresh(data["target"])

    # 「清洁能源」已经是目标标签自己的名字，不再重复记成别名；
    # 源标签的 name 与它独有的别名各留一份，顺序稳定。
    assert data["target"].aliases == ["洁净能源", "新能源", "绿能"]
    assert data["target"].aliases.count("清洁能源") == 0
