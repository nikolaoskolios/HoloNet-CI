from datetime import date
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from ..test_config import KNOWN_TEST_NAMES


class TestScoreEntry(BaseModel):
    __test__ = False  # not a pytest test class, despite the name

    total: int = Field(ge=0)
    failed: int = Field(ge=0)
    errors: int = Field(ge=0)
    skipped: int = Field(ge=0)

    @model_validator(mode='after')
    def check_counts(self):
        if self.failed + self.errors + self.skipped > self.total:
            raise ValueError('failed + errors + skipped cannot exceed total')
        return self


def _check_test_names(scores: dict) -> dict:
    unknown = set(scores) - KNOWN_TEST_NAMES
    if unknown:
        raise ValueError(f'Unknown test name(s): {sorted(unknown)}')
    return scores


class SubmitTestResultsRequest(BaseModel):
    build: str = Field(min_length=3)
    test_date: date
    build_type: Optional[str] = None
    build_metadata: Optional[dict] = None
    test_scores: dict[str, TestScoreEntry]

    _check_names = field_validator('test_scores')(_check_test_names)


class AdminUpdateTestResultRequest(BaseModel):
    # Full replacement of a record's editable fields (a correction, unlike the
    # merge semantics of the submit endpoint). 'build' is deliberately immutable.
    test_date: date
    build_type: Optional[str] = None
    build_metadata: Optional[dict] = None
    test_scores: dict[str, TestScoreEntry]

    _check_names = field_validator('test_scores')(_check_test_names)


class TestResultResponse(BaseModel):
    __test__ = False  # not a pytest test class, despite the name

    id: int
    test_date: Optional[date]
    build: str
    build_type: Optional[str]
    build_metadata: Optional[dict]
    overall_test_rate: Optional[float]
    test_scores: Optional[dict[str, TestScoreEntry]]
    owner_id: Optional[int]

    model_config = {'from_attributes': True}


class PaginatedTestResults(BaseModel):
    items: List[TestResultResponse]
    total: int
    skip: int
    limit: int
