"""Consistent API response envelope (spec: common patterns).

Every endpoint returns:
  { "success": bool, "data": ... | null, "error": str | null, "meta": {...} | null }
`meta` carries pagination info (total, page, limit) where relevant.
"""

from typing import Any, Generic, Optional, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class Meta(BaseModel):
    total: int
    page: int
    limit: int


class ApiResponse(BaseModel, Generic[T]):
    success: bool
    data: Optional[T] = None
    error: Optional[str] = None
    meta: Optional[Meta] = None


def ok(data: Any = None, meta: Meta | None = None) -> ApiResponse:
    return ApiResponse(success=True, data=data, meta=meta)


def fail(error: str) -> ApiResponse:
    return ApiResponse(success=False, error=error)
