from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator

from ..enums import Role
from ..security import normalize_identity


class NewUserBase(BaseModel):
    username: str = Field(min_length=3)
    email: EmailStr
    first_name: str
    last_name: str
    password: str = Field(min_length=8)
    phone_number: str

    _normalize = field_validator('username', 'email', mode='before')(normalize_identity)


class SelfRegisterRequest(NewUserBase):
    # Self-registration can never create an admin.
    role: Literal[Role.VIEWER, Role.TESTER]


class AdminCreateUserRequest(NewUserBase):
    role: Role


class ChangePasswordRequest(BaseModel):
    password: str
    new_password: str = Field(min_length=8)


class ChangeEmailRequest(BaseModel):
    email: EmailStr

    _normalize = field_validator('email', mode='before')(normalize_identity)


class UserResponse(BaseModel):
    id: int
    email: str
    username: str
    first_name: str
    last_name: str
    is_active: bool
    role: str
    phone_number: Optional[str]

    model_config = {'from_attributes': True}
