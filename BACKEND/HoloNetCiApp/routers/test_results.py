from datetime import date
from typing import Annotated, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from starlette import status
from ..database import SessionLocal
#from ..query_language import parse_query_expression, QuerySyntaxError
from .auth import get_current_user, get_current_user_or_api_key
from ..test_config import KNOWN_TEST_NAMES
from sqlalchemy import text

router = APIRouter(
    prefix='/test-results',
    tags=['test-results']
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


db_dependency = Annotated[Session, Depends(get_db)]
user_dependency = Annotated[dict, Depends(get_current_user)]
# Accepts either the usual login JWT or an X-API-Key header - lets scripts
# upload results with a long-lived API key instead of a 20-minute session token.
user_or_api_key_dependency = Annotated[dict, Depends(get_current_user_or_api_key)]

class TestScoreEntry(BaseModel):
    total: int = Field(ge=0)
    failed: int = Field(ge=0)
    errors: int = Field(ge=0)
    skipped: int = Field(ge=0)

    @model_validator(mode='after')
    def check_counts(self):
        if self.failed + self.errors + self.skipped > self.total:
            raise ValueError('failed + errors + skipped cannot exceed total')
        return self

class SubmitTestResultsRequest(BaseModel):
    build: str = Field(min_length=3)
    test_date: date
    build_type: Optional[str] = None
    build_metadata: Optional[dict] = None
    test_scores: dict[str, TestScoreEntry]

    @field_validator('test_scores')
    @classmethod
    def check_test_names(cls, v):
        unknown = set(v) - KNOWN_TEST_NAMES
        if unknown:
            raise ValueError(f'Unknown test name(s): {sorted(unknown)}')
        return v


class TestResultResponse(BaseModel):
    __test__ = False  # not a pytest test class, despite the name

    id: int
    test_date: date
    build: str
    build_type: Optional[str]
    build_metadata: Optional[dict]
    overall_test_rate: Optional[float]
    test_scores: Optional[dict[str, TestScoreEntry]]
    owner_id: int

    model_config = {'from_attributes': True}


class PaginatedTestResults(BaseModel):
    items: List[TestResultResponse]
    total: int
    skip: int
    limit: int


@router.get("/", status_code=status.HTTP_200_OK)
async def read_all(user: user_dependency, db: db_dependency,
                   skip: int = Query(default=0, ge=0),
                   limit: int = Query(default=20, ge=1, le=100)
                   (default=None)):
    if user is None:
        raise HTTPException(status_code=401, detail='Authentication Failed')

    base_query = db.query(TestResults)
    total = base_query.count()
    records = base_query.order_by(TestResults.id.desc()).offset(skip).limit(limit).all()

    return {'items': items, 'total': total, 'skip': skip, 'limit': limit}


""" @router.get("/query", status_code=status.HTTP_200_OK, response_model=PaginatedTestResults)
async def query_test_results(user: user_dependency, db: db_dependency,
                             q: str = Query(
                                 ...,
                                 description='Boolean filter expression. Fields: build (string) and any '
                                             'numeric column (overall_test_rate or a subsystem test). '
                                             'Operators: = == != < <= > >=. Combine with AND / OR and '
                                             'parentheses. Example: (overall_test_rate < 92) AND '
                                             '(superlaser_concentration_static_check > 95)'),
                             skip: int = Query(default=0, ge=0),
                             limit: int = Query(default=20, ge=1, le=100)):
    if user is None:
        raise HTTPException(status_code=401, detail='Authentication Failed')

    try:
        condition = parse_query_expression(q)
    except QuerySyntaxError as e:
        raise HTTPException(status_code=422, detail=f'Invalid query: {e}')

    base_query = db.query(TestResults).filter(condition)
    total = base_query.count()
    records = base_query.order_by(TestResults.id.desc()).offset(skip).limit(limit).all()
    items = [TestResultResponse.model_validate(record).model_dump() for record in records]

    return {'items': items, 'total': total, 'skip': skip, 'limit': limit} """


@router.get("/{test_result_id}", status_code=status.HTTP_200_OK, response_model=TestResultResponse)
async def read_test_result(user: user_dependency, db: db_dependency, test_result_id: int = Path(gt=0)):
    if user is None:
        raise HTTPException(status_code=401, detail='Authentication Failed')

    test_result_model = db.query(TestResults).filter(TestResults.id == test_result_id).first()
    if test_result_model is not None:
        return test_result_model
    raise HTTPException(status_code=404, detail='Test result not found.')


@router.post("/", status_code=status.HTTP_201_CREATED)
async def submit_test_results(submitter: submitter_dependency, db: db_dependency,
                              request: SubmitTestResultsRequest):
    test_scores = {name: e.model_dump() for name, e in request.test_scores.items()}

    stmt = pg_insert(TestResults).values(
        build=request.build, test_date=request.test_date,
        build_type=request.build_type,
        build_metadata=request.build_metadata or {},
        test_scores=test_scores,
        owner_id=submitter.get('id'),
    )
    empty = text("'{}'::jsonb")
    stmt = stmt.on_conflict_do_update(
        index_elements=['build'],
        set_={
            'test_scores': func.coalesce(TestResults.test_scores, empty).op('||')(stmt.excluded.test_scores),
            'build_metadata': func.coalesce(TestResults.build_metadata, empty).op('||')(stmt.excluded.build_metadata),
            'build_type': func.coalesce(stmt.excluded.build_type, TestResults.build_type),
        },
    )
    db.execute(stmt)
    db.commit()
