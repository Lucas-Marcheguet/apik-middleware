from argon2 import PasswordHasher as Argon2PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from domain.security import PasswordHasherRepository as PasswordHasherProtocol


class Argon2PasswordHasherAdapter(PasswordHasherProtocol):
    def __init__(self):
        self._hasher = Argon2PasswordHasher()

    def hash(self, password: str) -> str:
        return self._hasher.hash(password)

    def verify(self, password: str, hashed: str) -> bool:
        try:
            return self._hasher.verify(hashed, password)
        # VerifyMismatchError is a subclass of VerificationError.
        except (VerificationError, InvalidHashError):
            return False


def get_password_hasher() -> PasswordHasherProtocol:
    return Argon2PasswordHasherAdapter()
