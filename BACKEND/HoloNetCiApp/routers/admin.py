from typing import Annotated, List, Literal
from sqlalchemy.orm import Session
from fastapi import APIRouter, Depends, HTTPException, Path
from starlette import status
from ..models import TestResults, Users
from ..database import SessionLocal
from .auth import get_current_user, hash_password, ensure_username_and_email_available, require_admin
from .test_results import TestResultRequest, TestResultResponse
from .users import UserResponse
from pydantic import BaseModel, Field

router = APIRouter(
    prefix='/admin',
    tags=['admin']
)

class AdminCreateUserRequest(BaseModel):
    username: str
    email: str
    first_name: str
    last_name: str
    password: str = Field(min_length=8)
    role: Literal['admin', 'viewer', 'tester']
    phone_number: str


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


db_dependency = Annotated[Session, Depends(get_db)]
admin_dependency = Annotated[dict, Depends(require_admin)]


@router.get("/test-results", status_code=status.HTTP_200_OK, response_model=List[TestResultResponse])
async def read_all(admin: admin_dependency, db: db_dependency):
    return db.query(TestResults).order_by(TestResults.id.desc()).all()


@router.put("/test-results/{test_result_id}", status_code=status.HTTP_204_NO_CONTENT)
async def update_test_result(admin: admin_dependency, db: db_dependency,
                             test_result_request: TestResultRequest,
                             test_result_id: int = Path(gt=0)):

    test_result_model = db.query(TestResults).filter(TestResults.id == test_result_id).first()
    if test_result_model is None:
        raise HTTPException(status_code=404, detail='Test result not found.')

    for field, value in test_result_request.model_dump().items():
        setattr(test_result_model, field, value)


    db.add(test_result_model)
    db.commit()


@router.delete("/test-results/{test_result_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_test_result(admin: admin_dependency, db: db_dependency, test_result_id: int = Path(gt=0)):
    test_result_model = db.query(TestResults).filter(TestResults.id == test_result_id).first()
    if test_result_model is None:
        raise HTTPException(status_code=404, detail='Test result not found.')
    db.query(TestResults).filter(TestResults.id == test_result_id).delete()
    db.commit()


@router.get("/user", status_code=status.HTTP_200_OK, response_model=List[UserResponse])
async def read_all_users(admin: admin_dependency, db: db_dependency):
    return db.query(Users).all()


@router.post("/user", status_code=status.HTTP_201_CREATED)
async def create_user(admin: admin_dependency, db: db_dependency,
                      create_user_request: AdminCreateUserRequest):

    ensure_username_and_email_available(db, create_user_request.username, create_user_request.email)

    create_user_model = Users(
        email=create_user_request.email,
        username=create_user_request.username,
        first_name=create_user_request.first_name,
        last_name=create_user_request.last_name,
        role=create_user_request.role,
        hashed_password=hash_password(create_user_request.password),
        is_active=True,
        phone_number=create_user_request.phone_number
    )

    db.add(create_user_model)
    db.commit()


@router.delete("/user/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(admin: admin_dependency, db: db_dependency, user_id: int = Path(gt=0)):
    user_model = db.query(Users).filter(Users.id == user_id).first()
    if user_model is None:
        raise HTTPException(status_code=404, detail='User not found.')

    if user_model.id == admin.get('id'):
        raise HTTPException(status_code=400, detail='You cannot delete your own account.')

    db.query(Users).filter(Users.id == user_id).delete()
    db.commit()
