class DomainError(Exception):
    """Base of business errors. Each family maps to one HTTP status in main.py."""

    message = "Domain error"

    def __init__(self, message: str | None = None):
        if message is not None:
            self.message = message
        super().__init__(self.message)


class Unauthorized(DomainError):
    """-> 401. `auth_scheme`: value of the WWW-Authenticate header, if any."""

    auth_scheme: str | None = "Bearer"


class Forbidden(DomainError):
    """-> 403: authenticated, but not allowed."""


class NotFound(DomainError):
    """-> 404"""


class Conflict(DomainError):
    """-> 409. `field`: the offending input field, when known."""

    field: str | None = None


class Unavailable(DomainError):
    """-> 503: the service cannot answer this request right now."""


class InvalidCredentials(Unauthorized):
    message = "Invalid credentials provided"


class InvalidSession(Unauthorized):
    message = "Invalid session provided"


class PasswordLoginDisabled(Forbidden):
    message = "Password sign-in is disabled; use single sign-on"


class SsoFailure(DomainError):
    """A failed SSO callback. `code` is the only thing shown to the browser:
    email_unverified, invalid_state, provider_error or unknown."""

    code = "unknown"

    def __init__(self, code: str):
        self.code = code
        super().__init__(f"SSO failure: {code}")


class UserAlreadyExists(Conflict):
    def __init__(self, field: str | None = None):
        # field: "username" / "email" when known, None otherwise.
        self.field = field
        super().__init__(
            f"A user with this {field} already exists" if field else "User already exists"
        )


class UserNotFound(NotFound):
    message = "User not found"


class InstanceNotFound(NotFound):
    message = "Instance not found"


class InstanceAlreadyExists(Conflict):
    field = "name"
    message = "An instance with this name already exists"


class InstanceHasApps(Conflict):
    message = "Instance still has apps: delete them first"


class AppNotFound(NotFound):
    message = "App not found"


class InvalidApiKey(Unauthorized):
    # X-API-Key is not a standard HTTP auth scheme: no WWW-Authenticate header.
    auth_scheme = None
    message = "Invalid API key"


class AppDisabled(Forbidden):
    message = "App is disabled"


class ApiKeyNotFound(NotFound):
    message = "API key not found"


class GatewayDenied(Forbidden):
    """A call through the middleware refused before reaching Odoo."""


class NotInstanceAdmin(Forbidden):
    message = "Instance admin rights required"


class LastInstanceAdmin(Conflict):
    message = "An instance must keep at least one admin"


class AlreadyInstanceAdmin(Conflict):
    field = "user"
    message = "User is already an admin of this instance"


class AlreadyAppMember(Conflict):
    field = "user"
    message = "User is already a member of this app"


class Unprocessable(DomainError):
    """-> 422, same body shape as request validation errors.
    `field`: the offending input field, when known."""

    field: str | None = None


class InvalidCopySource(Unprocessable):
    field = "copy_permissions_from"
    message = "Rights can only be copied from another key of the same app"


class InstanceUrlNotAllowed(Unprocessable):
    field = "url"
    message = (
        "Private, loopback, link-local, multicast and unspecified addresses "
        "are not allowed"
    )


class InstanceUrlInvalid(Unprocessable):
    field = "url"
    message = "URL must use http or https and include a host"


class LogNotFound(NotFound):
    message = "Log entry not found"


class InvalidCursor(Unprocessable):
    field = "cursor"
    message = "Invalid page cursor"


class LogQueryTimeout(Unavailable):
    message = "The log query took too long; narrow the filters or the period"


class InvalidLogRange(Unprocessable):
    field = "from"
    message = "`from` must be before `to`"


class LogStatsRangeTooLong(Unprocessable):
    field = "from"
    message = "Statistics are available for periods up to 31 days"


class CatalogueModelNotFound(NotFound):
    message = "Model not found"


class UnknownModels(Unprocessable):
    """Model ids that are not entries of the instance."""

    def __init__(self, field: str, ids: list[int]):
        self.field = field
        super().__init__(
            "Unknown model id(s) for this instance: "
            + ", ".join(str(i) for i in sorted(ids))
        )


class ModelNotAllowed(Unprocessable):
    field = "model_id"

    def __init__(self, model: str):
        super().__init__(f"Model not allowed for apps by the instance: {model}")


class DuplicateModel(Unprocessable):
    field = "model_id"
    message = "Each model may appear only once"


class ApiKeyRevoked(Conflict):
    message = "Rights of a revoked key cannot be changed"


class CatalogueModelExists(Conflict):
    field = "model"
    message = "This model is already in the catalogue"


class SyncedModelNotDeletable(Conflict):
    message = "Synchronised models cannot be deleted: they come back at the next sync"


class OdooError(DomainError):
    """-> `gateway_status` (502 by default): the Odoo instance failed or refused."""

    gateway_status = 502
    message = "Odoo error"


class OdooUnreachable(OdooError):
    message = "Odoo instance unreachable"


class OdooTimeout(OdooError):
    gateway_status = 504
    message = "Odoo instance did not answer in time"


class OdooAuthFailed(OdooError):
    message = "Odoo rejected the instance credentials"


class InstanceMisconfigured(OdooError):
    message = "The instance has no Odoo login: an admin must set it (required for XML-RPC)"


class OdooCallError(OdooError):
    """An error answered by Odoo itself. `status` is Odoo's status, relayed as-is
    by Lot 4; on bearer-session routes the response is still `gateway_status`."""

    def __init__(
        self,
        status: int,
        name: str,
        message: str,
        arguments: list | None = None,
        context: dict | None = None,
    ):
        self.status = status
        self.name = name
        self.arguments = arguments
        self.context = context
        super().__init__(message)
