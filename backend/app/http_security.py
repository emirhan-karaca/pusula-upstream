"""HTTP controls shared by the invoice and industrial routers."""

import re
from hashlib import sha256
from secrets import token_urlsafe

from fastapi import HTTPException, Request

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


def new_session_token() -> str:
    return token_urlsafe(32)


def token_digest(token: str | None, *, prefix: str = "") -> str | None:
    if token and _TOKEN.fullmatch(token):
        return sha256((prefix + token).encode("ascii")).hexdigest()
    return None


def check_origin(request: Request, allowed_origins: list[str]) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in allowed_origins:
        raise HTTPException(status_code=403, detail="Bu kaynaktan işlem yapılamaz.")
