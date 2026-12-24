"""The rules for a reviewer's decision."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ReviewAnswer(BaseModel):
    """What a reviewer fills in."""

    # forbid: a request that tries to name its own reviewer is refused.
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    decision: Literal["approve", "reject"]
    reason: str | None = None

    @model_validator(mode="after")
    def approval_needs_a_reason(self):
        # Review only happens when something is wrong, so approving always
        # overrides a finding.
        if self.decision == "approve" and not self.reason:
            raise ValueError("a reason is required to approve")
        return self


class ReviewDecision(ReviewAnswer):
    """The answer plus who gave it. The API fills this in from the sign-in."""

    reviewer: str = Field(min_length=1)
    reviewer_id: str | None = None  # None: from the command line, not verified
