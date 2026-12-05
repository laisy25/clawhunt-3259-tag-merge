"""字典与标签中心的 HTTP 接口（本单只做合并相关的最小面）。"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..references import REGISTRY
from ..services import list_tags, resolve_tag_by_name, tag_detail
from ..services.tag_merge import merge_tag
from .deps import RequestContext, context, get_session

router = APIRouter(prefix="/api/taxonomy", tags=["taxonomy"])


class MergeRequest(BaseModel):
    into_id: uuid.UUID = Field(description="目标标签 id，必须与源标签同字典")
    actor: str | None = Field(default=None, max_length=64)


class MergeResponse(BaseModel):
    ok: bool
    already_merged: bool
    source: dict[str, Any]
    target: dict[str, Any]
    dictionary_id: str
    redirected_from: str | None = None
    merged_chain: list[str] = Field(default_factory=list)
    migrated: dict[str, int]
    deduped: dict[str, int]
    migrated_total: int
    deduped_total: int
    aliases_added: list[str]
    aliases_total: int
    children_reparented: int
    event: dict[str, Any]
    merge_log_id: str | None = None


@router.get("/healthz")
def healthz() -> dict[str, Any]:
    return {"ok": True, "registry": REGISTRY.describe()}


@router.get("/tags/resolve")
def resolve_tag(
    dictionary_id: uuid.UUID,
    name: str = Query(min_length=1, max_length=128),
    ctx: RequestContext = Depends(context),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return resolve_tag_by_name(session, ctx.org_id, dictionary_id=dictionary_id, name=name)


@router.get("/tags")
def get_tags(
    dictionary_id: uuid.UUID,
    include_merged: bool = False,
    keyword: str | None = Query(default=None, max_length=64),
    ctx: RequestContext = Depends(context),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return list_tags(
        session,
        ctx.org_id,
        dictionary_id=dictionary_id,
        include_merged=include_merged,
        keyword=keyword,
    )


@router.get("/tags/{tag_id}")
def get_tag(
    tag_id: uuid.UUID,
    ctx: RequestContext = Depends(context),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return tag_detail(session, ctx.org_id, tag_id)


@router.get("/tags/{tag_id}/references")
def get_tag_references(
    tag_id: uuid.UUID,
    ctx: RequestContext = Depends(context),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    detail = tag_detail(session, ctx.org_id, tag_id)
    return {
        "tag_id": str(tag_id),
        "status": detail["tag"]["status"],
        "references": detail["references"],
    }


@router.post("/tags/{tag_id}/merge", response_model=MergeResponse)
def merge(
    tag_id: uuid.UUID,
    payload: MergeRequest,
    ctx: RequestContext = Depends(context),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    return merge_tag(
        session,
        org_id=ctx.org_id,
        source_tag_id=tag_id,
        into_tag_id=payload.into_id,
        actor=(payload.actor or ctx.actor)[:64],
        registry=REGISTRY,
    )
