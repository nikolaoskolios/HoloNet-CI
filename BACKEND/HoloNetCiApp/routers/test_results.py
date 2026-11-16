from fastapi import APIRouter, Path, Query
from starlette import status

from ..dependencies import db_dependency, submitter_dependency, user_dependency
from ..schemas.test_results import PaginatedTestResults, SubmitTestResultsRequest, TestResultResponse
from ..services import test_results as result_service
from ..test_config import TESTS

router = APIRouter(
    prefix='/test-results',
    tags=['test-results']
)


@router.get("/", status_code=status.HTTP_200_OK, response_model=PaginatedTestResults)
async def read_all(user: user_dependency, db: db_dependency,
                   skip: int = Query(default=0, ge=0),
                   limit: int = Query(default=20, ge=1, le=100)):
    records, total = result_service.list_results(db, skip, limit)
    return {'items': records, 'total': total, 'skip': skip, 'limit': limit}


@router.get("/tests", status_code=status.HTTP_200_OK)
async def list_known_tests(user: user_dependency):
    """The tests this installation knows about (name + display label), from config/tests.json."""
    return TESTS


@router.get("/query", status_code=status.HTTP_200_OK, response_model=PaginatedTestResults)
async def query_test_results(user: user_dependency, db: db_dependency,
                             q: str = Query(
                                 ...,
                                 description='Boolean filter. Fields: build, build_type, test_date ("YYYY-MM-DD"), '
                                             'overall_test_rate, or a test name (its pass rate) optionally '
                                             'followed by .total/.failed/.errors/.skipped/.pass_rate. '
                                             'Operators: = == != < <= > >= and ~ (contains, text fields). '
                                             'Combine with AND / OR and parentheses. Example: '
                                             'overall_test_rate < 92 AND OCC-Check-DSP.failed > 0'),
                             skip: int = Query(default=0, ge=0),
                             limit: int = Query(default=20, ge=1, le=100)):
    records, total = result_service.query_results(db, q, skip, limit)
    return {'items': records, 'total': total, 'skip': skip, 'limit': limit}


@router.get("/{test_result_id}", status_code=status.HTTP_200_OK, response_model=TestResultResponse)
async def read_test_result(user: user_dependency, db: db_dependency, test_result_id: int = Path(gt=0)):
    return result_service.get_result(db, test_result_id)


@router.post("/", status_code=status.HTTP_200_OK)
async def submit_test_results(submitter: submitter_dependency, db: db_dependency,
                              request: SubmitTestResultsRequest):
    result_service.submit(db, request, owner_id=submitter['id'])
