"""臆造数据工厂：给测试、演示与证据脚本准备同一份可复现的样本。

所有名字都是编的（「示例」前缀），不含任何真实个人信息或企业信息。
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .db import utcnow
from .models import (
    Activity,
    ActivityTag,
    CapabilityCard,
    CapabilityCardTag,
    Dictionary,
    MemberEnterprise,
    MemberEnterpriseTag,
    SupplyDemandItem,
    SupplyDemandItemTag,
    Tag,
)

DEFAULT_ORG_ID = uuid.UUID("3f1c1a52-0000-4000-8000-000000000001")
DEFAULT_SITE_ID = uuid.UUID("3f1c1a52-0000-4000-8000-0000000000a1")


def make_dictionary(
    session: Session,
    *,
    org_id: uuid.UUID = DEFAULT_ORG_ID,
    site_id: uuid.UUID = DEFAULT_SITE_ID,
    code: str,
    name: str,
) -> Dictionary:
    row = Dictionary(org_id=org_id, site_id=site_id, code=code, name=name)
    session.add(row)
    session.flush()
    return row


def make_tag(
    session: Session,
    *,
    org_id: uuid.UUID = DEFAULT_ORG_ID,
    site_id: uuid.UUID = DEFAULT_SITE_ID,
    dictionary_id: uuid.UUID,
    code: str,
    name: str,
    parent_id: uuid.UUID | None = None,
    aliases: list[str] | None = None,
) -> Tag:
    row = Tag(
        org_id=org_id,
        site_id=site_id,
        dictionary_id=dictionary_id,
        code=code,
        name=name,
        parent_id=parent_id,
        aliases=list(aliases or []),
    )
    session.add(row)
    session.flush()
    return row


def make_object(session: Session, kind: str, *, org_id: uuid.UUID = DEFAULT_ORG_ID, site_id: uuid.UUID = DEFAULT_SITE_ID):
    if kind == "member_enterprise":
        row = MemberEnterprise(org_id=org_id, site_id=site_id, name="示例智造有限公司")
    elif kind == "supply_demand_item":
        row = SupplyDemandItem(org_id=org_id, site_id=site_id, title="示例：求购工业级传感器", kind="demand")
    elif kind == "capability_card":
        row = CapabilityCard(org_id=org_id, site_id=site_id, title="示例：精密加工能力")
    elif kind == "activity":
        row = Activity(org_id=org_id, site_id=site_id, title="示例：秋季产业对接会")
    else:  # pragma: no cover - 调用方保证
        raise ValueError(kind)
    session.add(row)
    session.flush()
    return row


REF_MODEL = {
    "member_enterprise": (MemberEnterpriseTag, "enterprise_id"),
    "supply_demand_item": (SupplyDemandItemTag, "item_id"),
    "capability_card": (CapabilityCardTag, "card_id"),
    "activity": (ActivityTag, "activity_id"),
}


def link_tag(
    session: Session,
    *,
    object_type: str,
    object_id: uuid.UUID,
    tag_id: uuid.UUID,
    org_id: uuid.UUID = DEFAULT_ORG_ID,
    site_id: uuid.UUID = DEFAULT_SITE_ID,
):
    model, fk = REF_MODEL[object_type]
    row = model(org_id=org_id, site_id=site_id, tag_id=tag_id, **{fk: object_id})
    session.add(row)
    session.flush()
    return row


def seed_demo(
    session: Session,
    *,
    org_id: uuid.UUID = DEFAULT_ORG_ID,
    site_id: uuid.UUID = DEFAULT_SITE_ID,
) -> dict[str, Any]:
    """造一套可直接演示的数据：两个字典、同字典内可合并的标签、四类业务对象与引用。"""

    industry = make_dictionary(session, org_id=org_id, site_id=site_id, code="industry", name="行业标签")
    region = make_dictionary(session, org_id=org_id, site_id=site_id, code="region", name="区域标签")

    new_energy = make_tag(
        session, org_id=org_id, site_id=site_id, dictionary_id=industry.id, code="new-energy", name="新能源"
    )
    clean_energy = make_tag(
        session,
        org_id=org_id,
        site_id=site_id,
        dictionary_id=industry.id,
        code="clean-energy",
        name="清洁能源",
        aliases=["洁净能源"],
    )
    energy_child = make_tag(
        session,
        org_id=org_id,
        site_id=site_id,
        dictionary_id=industry.id,
        code="energy-storage",
        name="储能",
        parent_id=new_energy.id,
    )
    other_city = make_tag(
        session, org_id=org_id, site_id=site_id, dictionary_id=region.id, code="other-city", name="异地"
    )

    enterprise = make_object(session, "member_enterprise", org_id=org_id, site_id=site_id)
    item = make_object(session, "supply_demand_item", org_id=org_id, site_id=site_id)
    card = make_object(session, "capability_card", org_id=org_id, site_id=site_id)
    activity = make_object(session, "activity", org_id=org_id, site_id=site_id)

    # 每个对象都同时挂着源标签与目标标签：合并时要能正确去重
    link_tag(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=new_energy.id)
    link_tag(session, object_type="member_enterprise", object_id=enterprise.id, tag_id=clean_energy.id)
    link_tag(session, object_type="supply_demand_item", object_id=item.id, tag_id=new_energy.id)
    link_tag(session, object_type="capability_card", object_id=card.id, tag_id=new_energy.id)
    link_tag(session, object_type="activity", object_id=activity.id, tag_id=new_energy.id)
    link_tag(session, object_type="activity", object_id=activity.id, tag_id=clean_energy.id)

    session.commit()
    return {
        "org_id": org_id,
        "site_id": site_id,
        "dictionaries": {"industry": industry.id, "region": region.id},
        "tags": {
            "new_energy": new_energy.id,
            "clean_energy": clean_energy.id,
            "energy_child": energy_child.id,
            "other_city": other_city.id,
        },
        "objects": {
            "member_enterprise": enterprise.id,
            "supply_demand_item": item.id,
            "capability_card": card.id,
            "activity": activity.id,
        },
        "now": utcnow(),
    }
