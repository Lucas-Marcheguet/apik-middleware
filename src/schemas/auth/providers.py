from pydantic import BaseModel


class ProviderOut(BaseModel):
    id: str
    name: str


class ProvidersResponse(BaseModel):
    providers: list[ProviderOut]
    password_login: bool
    signup: bool
