from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import HTTPException, Request, status

from app.config import settings

_ALGORITHMS = ["HS256"]
_LEEWAY_SECONDS = 60


@dataclass(frozen=True)
class AuthUser:
    user_id: str
    user_type: str
    tenant_id: str | None
    email: str | None = None
    role_ids: list[str] | None = None
    perm_version: int | None = None


def _strip_bearer(value: str | None) -> str | None:
    if not value:
        return None
    raw = value.strip()
    if raw.lower().startswith("bearer "):
        return raw[7:].strip()
    return raw


def extract_erp_token(request: Request) -> str:
    """ERP JWT: X-EdZul-Authorization always; Authorization only when OIDC is off."""
    header = _strip_bearer(request.headers.get("x-edzul-authorization"))
    if header:
        return header
    if not settings.learn_require_oidc:
        fallback = _strip_bearer(request.headers.get("authorization"))
        if fallback:
            return fallback
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="ERP JWT required in X-EdZul-Authorization.",
    )


def decode_erp_jwt(token: str) -> AuthUser:
    secret = settings.jwt_secret
    if not secret:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="JWT_SECRET is not configured.",
        )
    try:
        payload: dict[str, Any] = jwt.decode(
            token,
            secret,
            algorithms=_ALGORITHMS,
            leeway=_LEEWAY_SECONDS,
            options={"require": []},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token.",
        ) from exc

    user_id = payload.get("userId") or payload.get("user_id")
    user_type = payload.get("userType") or payload.get("user_type")
    if not user_id or not user_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing userId or userType.",
        )

    tenant_id = payload.get("tenantId", payload.get("tenant_id"))
    if tenant_id == "":
        tenant_id = None

    return AuthUser(
        user_id=str(user_id),
        user_type=str(user_type),
        tenant_id=str(tenant_id) if tenant_id is not None else None,
        email=payload.get("email"),
        role_ids=payload.get("roleIds") or payload.get("role_ids"),
        perm_version=payload.get("permVersion", payload.get("perm_version")),
    )


def require_user(request: Request) -> AuthUser:
    return decode_erp_jwt(extract_erp_token(request))


def require_tenant_user(request: Request) -> AuthUser:
    user = require_user(request)
    if not user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="School tenantId is required.",
        )
    return user


def require_ask_user(request: Request) -> AuthUser:
    user = require_user(request)
    if user.user_type == "company":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company users cannot ask.",
        )
    if not user.tenant_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="School tenantId is required.",
        )
    return user


def require_company_user(request: Request) -> AuthUser:
    user = require_user(request)
    if user.user_type != "company":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Company user required.",
        )
    return user
