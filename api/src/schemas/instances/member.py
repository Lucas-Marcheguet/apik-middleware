from pydantic import BaseModel, Field

from schemas.common import RequestModel


class MemberAdd(RequestModel):
    # Username or email of an existing account (username is tried first).
    user: str = Field(min_length=1)


class MemberResponse(BaseModel):
    id: int
    username: str
    email: str
