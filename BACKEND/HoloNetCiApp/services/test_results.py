from sqlalchemy import func, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..exceptions import NotFoundError, UnprocessableError
from ..models import TestResults
from ..query_language import QuerySyntaxError, parse_query_expression
from ..schemas.test_results import AdminUpdateTestResultRequest, SubmitTestResultsRequest


def _scores_to_json(test_scores: dict) -> dict:
    return {name: entry.model_dump() for name, entry in test_scores.items()}


def _page(query, skip: int, limit: int) -> tuple[list[TestResults], int]:
    total = query.count()
    records = query.order_by(TestResults.id.desc()).offset(skip).limit(limit).all()
    return records, total


def list_results(db: Session, skip: int, limit: int):
    return _page(db.query(TestResults), skip, limit)


def query_results(db: Session, q: str, skip: int, limit: int):
    try:
        condition = parse_query_expression(q)
    except QuerySyntaxError as e:
        raise UnprocessableError(f'Invalid query: {e}')
    return _page(db.query(TestResults).filter(condition), skip, limit)


def list_all(db: Session) -> list[TestResults]:
    return db.query(TestResults).order_by(TestResults.id.desc()).all()


def get_result(db: Session, result_id: int) -> TestResults:
    result = db.get(TestResults, result_id)
    if result is None:
        raise NotFoundError('Test result not found.')
    return result


def submit(db: Session, data: SubmitTestResultsRequest, owner_id: int) -> None:
    """Atomic upsert keyed on build.

    The JSONB merges (||) are evaluated by Postgres inside the single statement,
    never read-modify-write in Python, so concurrent submitters for the same
    build can't lose each other's updates. owner_id is only set on first insert.
    overall_test_rate is maintained by a database trigger.
    """
    stmt = pg_insert(TestResults).values(
        build=data.build,
        test_date=data.test_date,
        build_type=data.build_type,
        build_metadata=data.build_metadata or {},
        test_scores=_scores_to_json(data.test_scores),
        owner_id=owner_id,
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


def replace_result(db: Session, result_id: int, data: AdminUpdateTestResultRequest) -> None:
    result = get_result(db, result_id)
    result.test_date = data.test_date
    result.build_type = data.build_type
    result.build_metadata = data.build_metadata
    result.test_scores = _scores_to_json(data.test_scores)
    db.commit()


def delete_result(db: Session, result_id: int) -> None:
    db.delete(get_result(db, result_id))
    db.commit()
