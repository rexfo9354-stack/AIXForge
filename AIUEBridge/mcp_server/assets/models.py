"""资产管理请求模型。"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AssetReviewRequest(BaseModel):
    decision: str = Field(..., min_length=1, max_length=30)
    reason: str | None = Field(default=None, max_length=1000)
    reviewer: str | None = Field(default=None, max_length=100)


class AssetBatchReviewRequest(BaseModel):
    asset_ids: list[str] = Field(..., min_length=1, max_length=500)
    decision: str = Field(..., min_length=1, max_length=30)
    reason: str | None = Field(default=None, max_length=1000)
    reviewer: str | None = Field(default=None, max_length=100)


class AssetBatchDeleteRequest(BaseModel):
    """资产中心批量软删除请求；confirm 必须显式为 True。"""

    asset_ids: list[str] = Field(..., min_length=1, max_length=500)
    reason: str | None = Field(default=None, max_length=1000)
    confirm: bool = False


class UeImportRequest(BaseModel):
    target: str | None = Field(default=None, max_length=1024)
    overwrite: bool = False


class AssetTagsRequest(BaseModel):
    """全量替换资产标签。"""

    tags: list[str] = Field(default_factory=list, max_length=20)
