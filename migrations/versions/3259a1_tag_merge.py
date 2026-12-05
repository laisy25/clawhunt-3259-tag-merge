"""标签合并：字典、标签（含 merged 状态与别名）、四张引用表、合并流水与事件发件箱。

Revision ID: 3259a1
Revises:
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "3259a1"
down_revision = None
branch_labels = None
depends_on = None

TIMESTAMP_COLUMNS = (
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("created_by", sa.String(64), nullable=False, server_default="system"),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
)


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
    ]


def _timestamp_columns() -> list[sa.Column]:
    return [column.copy() for column in TIMESTAMP_COLUMNS]


def _reference_table(name: str, object_table: str, fk: str, object_label: str) -> None:
    op.create_table(
        name,
        *_base_columns(),
        sa.Column(fk, sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        *_timestamp_columns(),
        sa.ForeignKeyConstraint([fk], [f"{object_table}.id"], name=f"fk_{object_label}_object", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["taxonomy_tag.id"], name=f"fk_{object_label}_tag", ondelete="CASCADE"),
    )
    # 部分唯一索引：同一对象对同一标签只留一条有效引用，软删的行不占位
    op.create_index(
        f"uq_{object_label}_live",
        name,
        ["org_id", fk, "tag_id"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        f"ix_{object_label}_tag",
        name,
        ["org_id", "tag_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )


def upgrade() -> None:
    op.create_table(
        "taxonomy_dictionary",
        *_base_columns(),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0"),
        *_timestamp_columns(),
        sa.UniqueConstraint("org_id", "code", name="uq_dictionary_org_code"),
    )
    op.create_index("ix_dictionary_org", "taxonomy_dictionary", ["org_id"])

    op.create_table(
        "taxonomy_tag",
        *_base_columns(),
        sa.Column("dictionary_id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("parent_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("merged_by", sa.String(64), nullable=True),
        sa.Column("aliases", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default="0"),
        *_timestamp_columns(),
        sa.ForeignKeyConstraint(["dictionary_id"], ["taxonomy_dictionary.id"], name="fk_tag_dictionary", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["parent_id"], ["taxonomy_tag.id"], name="fk_tag_parent", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["merged_into_id"], ["taxonomy_tag.id"], name="fk_tag_merged_into", ondelete="RESTRICT"),
        sa.CheckConstraint("status IN ('active', 'merged', 'deprecated')", name="ck_tag_status"),
        sa.CheckConstraint("status <> 'merged' OR merged_into_id IS NOT NULL", name="ck_tag_merged_needs_target"),
        sa.CheckConstraint("merged_into_id IS NULL OR merged_into_id <> id", name="ck_tag_merged_not_self"),
    )
    op.create_index(
        "uq_tag_dictionary_code_live",
        "taxonomy_tag",
        ["org_id", "dictionary_id", "code"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_tag_dictionary_status", "taxonomy_tag", ["org_id", "dictionary_id", "status"])
    op.create_index("ix_tag_parent", "taxonomy_tag", ["org_id", "parent_id"])
    op.create_index("ix_tag_merged_into", "taxonomy_tag", ["merged_into_id"])
    op.create_index("ix_tag_aliases", "taxonomy_tag", ["aliases"], postgresql_using="gin")

    op.create_table(
        "member_enterprise",
        *_base_columns(),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("industry", sa.String(64), nullable=True),
        *_timestamp_columns(),
    )
    op.create_table(
        "supply_demand_item",
        *_base_columns(),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="supply"),
        *_timestamp_columns(),
        sa.CheckConstraint("kind IN ('supply', 'demand')", name="ck_supply_demand_kind"),
    )
    op.create_table(
        "capability_card",
        *_base_columns(),
        sa.Column("title", sa.String(200), nullable=False),
        *_timestamp_columns(),
    )
    op.create_table(
        "activity",
        *_base_columns(),
        sa.Column("title", sa.String(200), nullable=False),
        *_timestamp_columns(),
    )

    _reference_table("member_enterprise_tag", "member_enterprise", "enterprise_id", "enterprise_tag")
    _reference_table("supply_demand_item_tag", "supply_demand_item", "item_id", "supply_demand_tag")
    _reference_table("capability_card_tag", "capability_card", "card_id", "capability_card_tag")
    _reference_table("activity_tag", "activity", "activity_id", "activity_tag")

    op.create_table(
        "taxonomy_tag_merge",
        *_base_columns(),
        sa.Column("dictionary_id", sa.Uuid(), nullable=False),
        sa.Column("source_tag_id", sa.Uuid(), nullable=False),
        sa.Column("target_tag_id", sa.Uuid(), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False, server_default="system"),
        sa.Column("migrated", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("deduped", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("aliases_added", postgresql.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("children_reparented", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("event_id", sa.Uuid(), nullable=True),
        *_timestamp_columns(),
        sa.ForeignKeyConstraint(["source_tag_id"], ["taxonomy_tag.id"], name="fk_merge_source", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["target_tag_id"], ["taxonomy_tag.id"], name="fk_merge_target", ondelete="RESTRICT"),
        sa.UniqueConstraint("org_id", "source_tag_id", name="uq_tag_merge_org_source"),
    )
    op.create_index("ix_tag_merge_target", "taxonomy_tag_merge", ["org_id", "target_tag_id"])

    op.create_table(
        "domain_event",
        *_base_columns(),
        sa.Column("name", sa.String(64), nullable=False),
        sa.Column("aggregate_type", sa.String(32), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        *_timestamp_columns(),
    )
    op.create_index("ix_domain_event_name_at", "domain_event", ["name", "occurred_at"])
    op.create_index(
        "ix_domain_event_unpublished",
        "domain_event",
        ["occurred_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("domain_event")
    op.drop_table("taxonomy_tag_merge")
    for table in ("activity_tag", "capability_card_tag", "supply_demand_item_tag", "member_enterprise_tag"):
        op.drop_table(table)
    for table in ("activity", "capability_card", "supply_demand_item", "member_enterprise"):
        op.drop_table(table)
    op.drop_table("taxonomy_tag")
    op.drop_table("taxonomy_dictionary")
