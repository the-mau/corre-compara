import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.connection import get_db
from services.rate_limit import requests_by_ip

router = APIRouter(prefix="/product-requests", tags=["product-requests"])

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ProductRequestIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    texto: str = Field(min_length=2, max_length=1000)


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64] or "unknown"
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_product_request(
    body: ProductRequestIn,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    email = body.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(status_code=422, detail="Escribe un correo válido")
    if not requests_by_ip.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail="Demasiadas solicitudes desde esta red. Intenta más tarde.")

    row = (
        await db.execute(
            text(
                """
                INSERT INTO product_requests (email, texto)
                VALUES (:email, :texto)
                RETURNING id, email, texto, created_at
                """
            ),
            {"email": email, "texto": body.texto.strip()},
        )
    ).mappings().first()
    await db.commit()
    if not row:
        raise HTTPException(status_code=500, detail="No se pudo guardar la solicitud")
    return dict(row)
