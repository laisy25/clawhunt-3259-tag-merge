"""应用装配：可注入 settings / engine / session 工厂，便于测试与私有化部署。"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .api import routes
from .config import Settings
from .db import build_session_factory, create_engine_from_url
from .errors import ApiError


def create_app(
    *,
    settings: Settings | None = None,
    engine=None,
    session_factory=None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if engine is None:
        engine = create_engine_from_url(settings.database_url)
    if session_factory is None:
        session_factory = build_session_factory(engine)

    app = FastAPI(
        title="会员空间平台 · 字典与标签中心（标签合并）",
        version="1.0.0",
        description="标签合并、引用迁移、别名保留与 taxonomy.tag_merged 事件（工单 S2-TAX-004）",
    )
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory

    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": {"errors": jsonable_encoder(exc.errors())},
                }
            },
        )

    app.include_router(routes.router)
    return app


app = create_app()
