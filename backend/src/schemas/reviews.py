from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from src.enums import Verdict


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    verdict: Verdict
    note: str = Field(min_length=8, max_length=600)


class ReviewItem(ReviewInput):
    run_id: UUID
    reviewer: str
    created_at: datetime
