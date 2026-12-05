"""统一错误结构：调用方按 code 分支，不靠解析中文文案。"""

from __future__ import annotations

from typing import Any


class ApiError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


def not_found(code: str, message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(404, code, message, details)


def conflict(code: str, message: str, details: dict[str, Any] | None = None) -> ApiError:
    return ApiError(409, code, message, details)


def invalid(code: str, message: str, details: dict[str, Any] | None = None) -> ApiError:
    """参数在结构上合法、但组合不成立（422）。"""

    return ApiError(422, code, message, details)


def bad_request(code: str, message: str, details: dict[str, Any] | None = None) -> ApiError:
    """业务规则拒绝，调用方参数本身没问题（400），例如跨字典合并。"""

    return ApiError(400, code, message, details)
