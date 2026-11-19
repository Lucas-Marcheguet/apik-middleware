# Create pydantic schema for /me endpoint
from pydantic import BaseModel


class MeResponse(BaseModel):
    id: int
    username: str
    email: str
