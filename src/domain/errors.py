class InvalidCredentials(Exception):
    def __init__(self, message: str = "Invalid credentials provided"):
        self.message = message
        super().__init__(self.message)


class InvalidSession(Exception):
    def __init__(self, message: str = "Invalid session provided"):
        self.message = message
        super().__init__(self.message)


class UserAlreadyExists(Exception):
    def __init__(self, field: str | None = None):
        # field: "username" / "email" when known, None otherwise.
        self.field = field
        self.message = (
            f"A user with this {field} already exists" if field else "User already exists"
        )
        super().__init__(self.message)


class UserNotFound(Exception):
    def __init__(self, message: str = "User not found"):
        self.message = message
        super().__init__(self.message)
