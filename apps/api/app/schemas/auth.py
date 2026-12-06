from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator
import re


class Token(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class TokenPayload(BaseModel):
    sub: str
    exp: datetime
    type: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8)


class UserCreate(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8)

    @field_validator("username")
    @classmethod
    def validate_username(cls, v: str) -> str:
        if not re.match(r"^[a-zA-Z0-9_-]+$", v):
            raise ValueError("Username can only contain letters, numbers, underscore and hyphen")
        return v.lower()

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        if not re.search(r"[A-Z]", v):
            raise ValueError("Password must contain at least one uppercase letter")
        if not re.search(r"[a-z]", v):
            raise ValueError("Password must contain at least one lowercase letter")
        if not re.search(r"\d", v):
            raise ValueError("Password must contain at least one digit")
        return v


class UserUpdate(BaseModel):
    email: EmailStr | None = None


class VerifyEmailRequest(BaseModel):
    user_id: int | None = None


class VerifyEmailConfirm(BaseModel):
    token: str


class UserResponse(BaseModel):
    id: int
    email: str
    username: str
    is_active: bool
    email_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class UserMeResponse(BaseModel):
    id: int
    email: str
    username: str
    is_active: bool
    roles: list[str] = []
    email_verified: bool
    created_at: datetime
    updated_at: datetime

    alphas_count: int = 0
    simulations_count: int = 0

    model_config = {"from_attributes": True}


class RegisterResponse(BaseModel):
    user_id: int
    email: str
    message: str = "Registration successful. Please verify your email."

    model_config = {"from_attributes": True}


class VerifyEmailResponse(BaseModel):
    message: str
    expires_in: int = 3600
