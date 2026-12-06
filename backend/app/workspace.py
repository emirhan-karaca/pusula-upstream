from app.http_security import check_origin, token_digest
from app.http_security import new_session_token as new_workspace_token

__all__ = ["WORKSPACE_COOKIE", "check_origin", "new_workspace_token", "workspace_id"]

WORKSPACE_COOKIE = "mihenk_workspace"


def workspace_id(token: str | None, *, synthetic: bool = False) -> str | None:
    return token_digest(token, prefix="synthetic:" if synthetic else "")
