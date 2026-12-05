"""字典与标签中心的数据模型（工单 S2-TAX-004 所需部分）。

统一约定：id/org_id/site_id/created_at/created_by/updated_at/deleted_at 全表齐备；
软删除只置 deleted_at，不做物理删除；标签状态只有 active / merged / deprecated 三种。

引用表按「对象类型」各建一张（企业、供需条目、能力卡、活动），
合并时由 `app.references` 的注册表统一遍历，新增对象类型只需注册一张新表，
合并服务不改代码——这是本单「通过注册表登记引用表」的落点。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import ClassVar

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, new_id, utcnow


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_by: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Dictionary(TimestampMixin, Base):
    """字典：标签的归属容器。合并只允许在同一字典内进行。"""

    __tablename__ = "taxonomy_dictionary"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_dictionary_org_code"),
        Index("ix_dictionary_org", "org_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    sort_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Tag(TimestampMixin, Base):
    """标签：code 在字典内唯一；合并后 status=merged 且 merged_into_id 指向目标。

    aliases 是「别名保留」的载体：合并时把源标签的 name 与它已有的别名并入目标，
    之后按旧名检索仍然能解析到目标标签（见 `GET /api/taxonomy/tags/resolve`）。
    """

    __tablename__ = "taxonomy_tag"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'merged', 'deprecated')", name="ck_tag_status"
        ),
        CheckConstraint(
            "status <> 'merged' OR merged_into_id IS NOT NULL", name="ck_tag_merged_needs_target"
        ),
        CheckConstraint(
            "merged_into_id IS NULL OR merged_into_id <> id", name="ck_tag_merged_not_self"
        ),
        # 同一字典内 code 唯一（软删的行不占位）
        Index(
            "uq_tag_dictionary_code_live",
            "org_id",
            "dictionary_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_tag_dictionary_status", "org_id", "dictionary_id", "status"),
        Index("ix_tag_parent", "org_id", "parent_id"),
        Index("ix_tag_merged_into", "merged_into_id"),
        Index("ix_tag_aliases", "aliases", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dictionary_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("taxonomy_dictionary.id", ondelete="RESTRICT", name="fk_tag_dictionary"),
        nullable=False,
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT", name="fk_tag_parent"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT", name="fk_tag_merged_into"), nullable=True
    )
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    merged_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    aliases: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    sort_no: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    @property
    def is_merged(self) -> bool:
        return self.status == "merged"


class MemberEnterprise(TimestampMixin, Base):
    """会员企业（臆造的测试数据才允许入库）。"""

    __tablename__ = "member_enterprise"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    industry: Mapped[str | None] = mapped_column(String(64), nullable=True)


class SupplyDemandItem(TimestampMixin, Base):
    """供需条目：kind 区分 supply（可提供）/ demand（需求）。"""

    __tablename__ = "supply_demand_item"
    __table_args__ = (
        CheckConstraint("kind IN ('supply', 'demand')", name="ck_supply_demand_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="supply")


class CapabilityCard(TimestampMixin, Base):
    """能力卡：企业可对外输出的能力条目。"""

    __tablename__ = "capability_card"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)


class Activity(TimestampMixin, Base):
    """活动：线下/线上活动，标签用于活动分类。"""

    __tablename__ = "activity"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)


class MemberEnterpriseTag(TimestampMixin, Base):
    """企业 × 标签引用表。同一企业对同一标签只留一条有效引用（部分唯一索引兜底）。"""

    __tablename__ = "member_enterprise_tag"
    __table_args__ = (
        Index(
            "uq_enterprise_tag_live",
            "org_id",
            "enterprise_id",
            "tag_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_enterprise_tag_tag",
            "org_id",
            "tag_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    object_type: ClassVar[str] = "member_enterprise"
    object_fk: ClassVar[str] = "enterprise_id"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    enterprise_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("member_enterprise.id", ondelete="CASCADE", name="fk_enterprise_tag_object"),
        nullable=False,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="CASCADE", name="fk_enterprise_tag_tag"), nullable=False
    )


class SupplyDemandItemTag(TimestampMixin, Base):
    """供需条目 × 标签引用表。"""

    __tablename__ = "supply_demand_item_tag"
    __table_args__ = (
        Index(
            "uq_supply_demand_tag_live",
            "org_id",
            "item_id",
            "tag_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_supply_demand_tag_tag",
            "org_id",
            "tag_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    object_type: ClassVar[str] = "supply_demand_item"
    object_fk: ClassVar[str] = "item_id"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("supply_demand_item.id", ondelete="CASCADE", name="fk_supply_demand_tag_object"),
        nullable=False,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="CASCADE", name="fk_supply_demand_tag_tag"), nullable=False
    )


class CapabilityCardTag(TimestampMixin, Base):
    """能力卡 × 标签引用表。"""

    __tablename__ = "capability_card_tag"
    __table_args__ = (
        Index(
            "uq_capability_card_tag_live",
            "org_id",
            "card_id",
            "tag_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_capability_card_tag_tag",
            "org_id",
            "tag_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    object_type: ClassVar[str] = "capability_card"
    object_fk: ClassVar[str] = "card_id"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    card_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("capability_card.id", ondelete="CASCADE", name="fk_capability_card_tag_object"),
        nullable=False,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="CASCADE", name="fk_capability_card_tag_tag"), nullable=False
    )


class ActivityTag(TimestampMixin, Base):
    """活动 × 标签引用表。"""

    __tablename__ = "activity_tag"
    __table_args__ = (
        Index(
            "uq_activity_tag_live",
            "org_id",
            "activity_id",
            "tag_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "ix_activity_tag_tag",
            "org_id",
            "tag_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    object_type: ClassVar[str] = "activity"
    object_fk: ClassVar[str] = "activity_id"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    activity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("activity.id", ondelete="CASCADE", name="fk_activity_tag_object"),
        nullable=False,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="CASCADE", name="fk_activity_tag_tag"), nullable=False
    )


class TagMerge(TimestampMixin, Base):
    """合并流水：一个源标签只允许有一条记录（幂等回放的依据）。"""

    __tablename__ = "taxonomy_tag_merge"
    __table_args__ = (
        UniqueConstraint("org_id", "source_tag_id", name="uq_tag_merge_org_source"),
        Index("ix_tag_merge_target", "org_id", "target_tag_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    dictionary_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    source_tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT", name="fk_merge_source"), nullable=False
    )
    target_tag_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("taxonomy_tag.id", ondelete="RESTRICT", name="fk_merge_target"), nullable=False
    )
    actor: Mapped[str] = mapped_column(String(64), nullable=False, default="system")
    migrated: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    deduped: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    aliases_added: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    children_reparented: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    event_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class DomainEvent(TimestampMixin, Base):
    """事务性发件箱：事件与业务写入同一事务落库，提交后再分发。"""

    __tablename__ = "domain_event"
    __table_args__ = (
        Index("ix_domain_event_name_at", "name", "occurred_at"),
        Index(
            "ix_domain_event_unpublished",
            "occurred_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_type: Mapped[str] = mapped_column(String(32), nullable=False)
    aggregate_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
