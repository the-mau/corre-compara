import hashlib
import hmac
import os
import secrets
from typing import Any

from fastapi import Depends, Header, HTTPException, status

from services.rate_limit import ingest_by_key
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt


bearer_scheme = HTTPBearer(auto_error=False)


def _get_secret() -> str:
    secret = os.getenv("SECRET_KEY")
    if not secret:
        # Fallback para dev local; en producción debe estar configurado.
        secret = "change-me"
    return secret


def _decode_jwt(token: str) -> dict[str, Any]:
    # Supabase puede emitir JWTs firmados con claves asimétricas. Para el esqueleto,
    # decodificamos con un secreto configurable (HS256) como placeholder.
    return jwt.decode(token, _get_secret(), algorithms=["HS256"])


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, Any]:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    try:
        payload = _decode_jwt(credentials.credentials)
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )

    # Common claims: `sub` y/o `user_id`.
    user_id = payload.get("sub") or payload.get("user_id")
    email = payload.get("email")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
        )

    return {"id": user_id, "email": email, "claims": payload}


def require_admin(x_admin_key: str | None = Header(default=None, alias="X-Admin-Key")) -> None:
    expected = os.getenv("ADMIN_API_KEY", "").strip()
    if not expected or not x_admin_key:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin key inválida")
    try:
        matches = secrets.compare_digest(x_admin_key, expected)
    except Exception:
        matches = False
    if not matches:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin key inválida")


def _same_secret(provided: str, expected: str) -> bool:
    return hmac.compare_digest(
        hashlib.sha256(provided.encode()).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )


def require_ingest(x_ingest_key: str | None = Header(default=None, alias="X-Ingest-Key")) -> None:
    """Solo abre POST /ingest/prices. No sirve para ninguna ruta de admin."""
    expected = os.getenv("INGEST_API_KEY", "").strip()
    provided = x_ingest_key or ""
    if not expected or not provided or not _same_secret(provided, expected):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="No autorizado")
    if not ingest_by_key.allow(hashlib.sha256(expected.encode()).hexdigest()):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiadas cargas. Intenta en una hora.",
        )

