from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    username: str = Field(min_length=1)
    # TODO: password policy (minimum length, complexity) not defined yet.
    password: str = Field(min_length=1)
    # Basic shape check only. For full validation use pydantic's EmailStr,
    # which requires the `email-validator` package (not installed).
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SignupResponse(BaseModel):
    id: int
    username: str
    email: str
