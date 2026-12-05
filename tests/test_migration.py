"""迁移：升级建出全部表与部分唯一索引，降级可回到空库，再升级仍可用。"""

from __future__ import annotations

import pytest
from alembic import command
from sqlalchemy import text

from app.db import create_engine_from_url

from .conftest import alembic_config


EXPECTED_TABLES = {
    "taxonomy_dictionary",
    "taxonomy_tag",
    "member_enterprise",
    "supply_demand_item",
    "capability_card",
    "activity",
    "member_enterprise_tag",
    "supply_demand_item_tag",
    "capability_card_tag",
    "activity_tag",
    "taxonomy_tag_merge",
    "domain_event",
}

REFERENCE_TABLES = {
    "member_enterprise_tag": "enterprise_id",
    "supply_demand_item_tag": "item_id",
    "capability_card_tag": "card_id",
    "activity_tag": "activity_id",
}


@pytest.fixture(scope="module")
def migrated(migration_url):
    command.upgrade(alembic_config(migration_url), "head")
    engine = create_engine_from_url(migration_url)
    yield engine
    engine.dispose()


def test_upgrade_creates_all_tables(migrated):
    with migrated.connect() as conn:
        rows = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
        ).scalars().all()
    assert EXPECTED_TABLES <= set(rows)


def test_reference_tables_have_partial_unique_indexes(migrated):
    with migrated.connect() as conn:
        for table, fk in REFERENCE_TABLES.items():
            indexes = conn.execute(
                text("SELECT indexdef FROM pg_indexes WHERE tablename = :t"),
                {"t": table},
            ).scalars().all()
            unique_live = [
                idx
                for idx in indexes
                if idx.upper().startswith("CREATE UNIQUE INDEX")
                and fk in idx
                and "deleted_at IS NULL" in idx
            ]
            assert unique_live, f"{table} 缺部分唯一索引：{indexes}"


def test_tag_table_columns_and_constraints(migrated):
    with migrated.connect() as conn:
        aliases_type = conn.execute(
            text(
                "SELECT data_type FROM information_schema.columns "
                "WHERE table_name = 'taxonomy_tag' AND column_name = 'aliases'"
            )
        ).scalar_one()
        assert aliases_type == "ARRAY"

        checks = conn.execute(
            text(
                "SELECT pg_get_constraintdef(c.oid) FROM pg_constraint c "
                "JOIN pg_class t ON t.oid = c.conrelid "
                "WHERE t.relname = 'taxonomy_tag' AND c.contype = 'c'"
            )
        ).scalars().all()
        joined = " ".join(checks)
        assert "merged" in joined
        assert "merged_into_id" in joined

        # 同一字典内 code 唯一，且是带软删谓词的部分唯一索引
        code_index = conn.execute(
            text(
                "SELECT indexdef FROM pg_indexes "
                "WHERE tablename = 'taxonomy_tag' AND indexname = 'uq_tag_dictionary_code_live'"
            )
        ).scalar_one()
        assert "UNIQUE" in code_index.upper()
        assert "deleted_at IS NULL" in code_index


def test_downgrade_then_upgrade_roundtrip(migration_url):
    engine = create_engine_from_url(migration_url)
    try:
        command.downgrade(alembic_config(migration_url), "base")
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            ).scalars().all()
        assert not (EXPECTED_TABLES & set(rows))

        command.upgrade(alembic_config(migration_url), "head")
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
            ).scalars().all()
        assert EXPECTED_TABLES <= set(rows)
        with engine.connect() as conn:
            version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        assert version == "3259a1"
    finally:
        engine.dispose()
