"""引用表注册表：合并服务只认这张表，不认具体业务表。

新增一种可打标签的对象（例如后续的商机、知识文档）时，只需要：
1. 建一张 `<object>_tag` 引用表（org_id / 对象外键 / tag_id / 软删列）；
2. 在这里 `REGISTRY.register(ReferenceTable(...))`；
合并逻辑、引用统计、对象解绑全都不用改。本单的四类对象：
会员企业、供需条目、能力卡、活动。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")
TAG_COLUMN = "tag_id"


class UnregisteredReferenceType(LookupError):
    """对象类型没有登记引用表——调用方应先注册，而不是猜表名。"""


@dataclass(frozen=True)
class ReferenceTable:
    """一条注册项：对象类型 → 引用表模型 + 对象外键列名。"""

    object_type: str
    label: str
    model: type

    def __post_init__(self) -> None:
        for value, what in (
            (self.object_type, "object_type"),
            (self.table_name, "table_name"),
            (self.object_fk, "object_fk"),
        ):
            if not IDENT.match(value):
                raise ValueError(f"{what} 必须是蛇形标识符：{value!r}")
        if self.object_fk == TAG_COLUMN:
            raise ValueError("对象外键不能叫 tag_id，会与标签列冲突")

    @property
    def table_name(self) -> str:
        return self.model.__tablename__

    @property
    def object_fk(self) -> str:
        return self.model.object_fk

    def as_dict(self) -> dict[str, str]:
        return {
            "object_type": self.object_type,
            "label": self.label,
            "table": self.table_name,
            "object_fk": self.object_fk,
        }


@dataclass
class ReferenceRegistry:
    """有序注册表：顺序决定合并时的迁移顺序，便于日志与回放对齐。"""

    _specs: dict[str, ReferenceTable] = field(default_factory=dict)

    def register(self, spec: ReferenceTable, *, replace: bool = False) -> ReferenceTable:
        if spec.object_type in self._specs and not replace:
            raise ValueError(f"对象类型已注册：{spec.object_type}")
        self._specs[spec.object_type] = spec
        return spec

    def unregister(self, object_type: str) -> None:
        self._specs.pop(object_type, None)

    def get(self, object_type: str) -> ReferenceTable:
        try:
            return self._specs[object_type]
        except KeyError:
            raise UnregisteredReferenceType(
                f"对象类型 {object_type!r} 未登记引用表；已登记：{sorted(self._specs)}"
            ) from None

    def specs(self) -> tuple[ReferenceTable, ...]:
        return tuple(self._specs.values())

    def object_types(self) -> tuple[str, ...]:
        return tuple(self._specs)

    def table_names(self) -> tuple[str, ...]:
        return tuple(s.table_name for s in self._specs.values())

    def __contains__(self, object_type: object) -> bool:
        return object_type in self._specs

    def __len__(self) -> int:
        return len(self._specs)

    def describe(self) -> list[dict[str, str]]:
        return [s.as_dict() for s in self._specs.values()]

    # -- 自检：注册表与真库结构对得上 -------------------------------------
    def validate(self, session, *, expected_object_types: Iterable[str] | None = None) -> list[dict[str, Any]]:
        """逐条核对：表存在、外键列与 tag_id 存在、有带软删谓词的部分唯一索引。

        返回问题清单（空表示通过）。上线前与 CI 都跑一遍，避免注册了不存在的表。
        """

        from sqlalchemy import text

        problems: list[dict[str, Any]] = []
        expected = set(expected_object_types or ())
        if expected and expected != set(self._specs):
            problems.append(
                {
                    "object_type": "*",
                    "problem": "注册表与预期对象类型不一致",
                    "missing": sorted(expected - set(self._specs)),
                    "extra": sorted(set(self._specs) - expected),
                }
            )
        for spec in self._specs.values():
            rows = session.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname = current_schema() AND tablename = :t"
                ),
                {"t": spec.table_name},
            ).all()
            if not rows:
                problems.append(
                    {"object_type": spec.object_type, "problem": "引用表不存在", "table": spec.table_name}
                )
                continue
            indexes = [r[1] for r in rows]
            unique_live = [
                idx
                for idx in indexes
                if idx.upper().startswith("CREATE UNIQUE INDEX")
                and TAG_COLUMN in idx
                and spec.object_fk in idx
                and "deleted_at IS NULL" in idx
            ]
            if not unique_live:
                problems.append(
                    {
                        "object_type": spec.object_type,
                        "problem": "缺 (org_id, 对象外键, tag_id) WHERE deleted_at IS NULL 的部分唯一索引",
                        "table": spec.table_name,
                    }
                )
        return problems


def build_default_registry() -> ReferenceRegistry:
    from . import models

    registry = ReferenceRegistry()
    registry.register(
        ReferenceTable(
            object_type=models.MemberEnterpriseTag.object_type,
            label="会员企业",
            model=models.MemberEnterpriseTag,
        )
    )
    registry.register(
        ReferenceTable(
            object_type=models.SupplyDemandItemTag.object_type,
            label="供需条目",
            model=models.SupplyDemandItemTag,
        )
    )
    registry.register(
        ReferenceTable(
            object_type=models.CapabilityCardTag.object_type,
            label="能力卡",
            model=models.CapabilityCardTag,
        )
    )
    registry.register(
        ReferenceTable(
            object_type=models.ActivityTag.object_type,
            label="活动",
            model=models.ActivityTag,
        )
    )
    return registry


REGISTRY: ReferenceRegistry = build_default_registry()
EXPECTED_OBJECT_TYPES: Sequence[str] = REGISTRY.object_types()
