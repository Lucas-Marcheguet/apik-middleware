from enum import StrEnum


class Role(StrEnum):
    """What a user is to an instance.

    ADMIN: linked in instance_users; manages the instance, its apps and members.
    MEMBER: member of at least one of its apps (app_users); sees only those apps.
    A user who is both is an ADMIN.
    """

    ADMIN = "admin"
    MEMBER = "member"
