from pydantic import BaseModel


class AIReviewResult(BaseModel):
    relevant: bool
    score: int
    reason: str


class ReplyGenerationResult(BaseModel):
    text: str
    proposed_price: int | None = None
    proposed_days: int | None = None
