import re
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import get_current_user
from db.connection import get_db
from services.mailer import confirmation_html, confirm_request_html, send_email
from services.rate_limit import alert_emails, alerts_by_ip, client_ip_from


router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertCreateBody(BaseModel):
    product_id: UUID
    target_price: Decimal
    size: str | None = None


class PublicAlertBody(BaseModel):
    """action no es un campo: si el cliente lo manda, se ignora y se guarda notify."""

    model_config = ConfigDict(extra="ignore")

    email: str = Field(min_length=3, max_length=254)
    product_id: UUID | None = None
    listing_id: UUID | None = None
    size: str | None = Field(default=None, max_length=32)
    target_price: Decimal = Field(gt=0, le=Decimal("10000000"))


_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else None
    return client_ip_from(request.headers.get("x-forwarded-for"), peer)


@router.post("/public", status_code=status.HTTP_201_CREATED)
async def create_public_alert(
    body: PublicAlertBody,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    email = body.email.strip().lower()
    if not _EMAIL.match(email):
        raise HTTPException(status_code=422, detail="Escribe un correo válido")
    if not alerts_by_ip.allow(_client_ip(request)):
        raise HTTPException(
            status_code=429,
            detail="Demasiadas alertas desde esta red. Intenta de nuevo en una hora.",
        )

    product_id = body.product_id
    size = body.size.strip() if body.size else None
    if body.listing_id:
        listing = (
            await db.execute(
                text("SELECT id, product_id, size FROM listings WHERE id = :id"),
                {"id": str(body.listing_id)},
            )
        ).mappings().first()
        if not listing:
            raise HTTPException(status_code=404, detail="No encontramos ese producto")
        if product_id and str(product_id) != str(listing["product_id"]):
            raise HTTPException(status_code=400, detail="El listing no corresponde al producto")
        product_id = listing["product_id"]
        if size is None:
            size = listing["size"]
    if product_id is None:
        raise HTTPException(status_code=422, detail="Indica el producto o el listing")

    product = (
        await db.execute(
            text("SELECT id, name FROM products WHERE id = :id"),
            {"id": str(product_id)},
        )
    ).mappings().first()
    if not product:
        raise HTTPException(status_code=404, detail="No encontramos ese producto")

    active_count = (
        await db.execute(
            text(
                """
                SELECT count(*) FROM alerts
                WHERE lower(email) = :email AND status = 'active'
                """
            ),
            {"email": email},
        )
    ).scalar_one()
    if int(active_count) >= 20:
        raise HTTPException(status_code=400, detail="Este correo ya tiene 20 alertas activas")
    if not alert_emails.allow(email):
        raise HTTPException(
            status_code=429,
            detail="Ya enviamos varios correos a esta dirección. Intenta más tarde.",
        )

    already_confirmed = (
        await db.execute(
            text("SELECT 1 FROM confirmed_emails WHERE email = :email"),
            {"email": email},
        )
    ).first()
    alert_status = "active" if already_confirmed else "pending"
    row = (
        await db.execute(
            text(
                """
                INSERT INTO alerts (
                  email, product_id, target_price, size, active, status, action, confirmed_at
                )
                VALUES (
                  :email, :product_id, :target_price, :size, :active, :status, 'notify',
                  CASE WHEN :status = 'active' THEN now() ELSE NULL END
                )
                RETURNING
                  id, email, product_id, target_price, size, status, action,
                  confirm_token, unsubscribe_token, confirmed_at, created_at
                """
            ),
            {
                "email": email,
                "product_id": str(product_id),
                "target_price": str(body.target_price),
                "size": size,
                "active": alert_status == "active",
                "status": alert_status,
            },
        )
    ).mappings().first()
    await db.commit()
    if not row:
        raise HTTPException(status_code=500, detail="No se pudo crear la alerta")

    if row["status"] == "pending":
        email_sent = await send_email(
            to=email,
            subject=f"Confirma tu alerta: {product['name']}",
            html_body=confirm_request_html(
                product_name=product["name"],
                target_price=body.target_price,
                token=str(row["confirm_token"]),
            ),
        )
    else:
        email_sent = await send_email(
            to=email,
            subject=f"Alerta lista: {product['name']}",
            html_body=confirmation_html(
                product_name=product["name"],
                target_price=body.target_price,
                token=str(row["unsubscribe_token"]),
            ),
        )
    payload = dict(row)
    payload.pop("confirm_token", None)
    payload["email_sent"] = email_sent
    return payload


@router.post("/confirm/{token}")
async def confirm_public_alert(
    token: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Activa una alerta pending. Un GET a esta ruta no existe: no confirma."""
    row = (
        await db.execute(
            text(
                """
                UPDATE alerts
                SET status = 'active', active = true, confirmed_at = now()
                WHERE confirm_token = :token
                  AND status = 'pending'
                  AND created_at >= now() - interval '48 hours'
                RETURNING id, email, product_id, target_price, unsubscribe_token
                """
            ),
            {"token": str(token)},
        )
    ).mappings().first()
    if row:
        await db.execute(
            text(
                """
                INSERT INTO confirmed_emails (email)
                VALUES (:email)
                ON CONFLICT (email) DO NOTHING
                """
            ),
            {"email": row["email"]},
        )
        product = (
            await db.execute(
                text("SELECT name FROM products WHERE id = :id"),
                {"id": str(row["product_id"])},
            )
        ).mappings().first()
        await db.commit()
        product_name = product["name"] if product else "tu producto"
        email_sent = await send_email(
            to=row["email"],
            subject=f"Alerta lista: {product_name}",
            html_body=confirmation_html(
                product_name=product_name,
                target_price=Decimal(row["target_price"]),
                token=str(row["unsubscribe_token"]),
            ),
        )
        return {"status": "active", "email_sent": email_sent}

    existing = (
        await db.execute(
            text("SELECT status FROM alerts WHERE confirm_token = :token"),
            {"token": str(token)},
        )
    ).mappings().first()
    if not existing:
        raise HTTPException(status_code=404, detail="No encontramos esa alerta")
    if existing["status"] == "active":
        return {"status": "active", "email_sent": False}
    if existing["status"] == "pending":
        await db.execute(
            text(
                """
                UPDATE alerts
                SET status = 'expired', active = false
                WHERE confirm_token = :token
                  AND status = 'pending'
                """
            ),
            {"token": str(token)},
        )
        await db.commit()
        raise HTTPException(
            status_code=410,
            detail="El enlace venció. Crea la alerta de nuevo.",
        )
    if existing["status"] == "expired":
        raise HTTPException(
            status_code=410,
            detail="El enlace venció. Crea la alerta de nuevo.",
        )
    raise HTTPException(status_code=404, detail="No encontramos esa alerta")


@router.get("/unsubscribe/{token}")
async def unsubscribe(
    token: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Any:
    row = (
        await db.execute(
            text(
                """
                UPDATE alerts
                SET status = 'unsubscribed', active = false
                WHERE unsubscribe_token = :token
                RETURNING id
                """
            ),
            {"token": str(token)},
        )
    ).first()
    await db.commit()
    if not row:
        raise HTTPException(status_code=404, detail="No encontramos esa alerta")

    if "application/json" in request.headers.get("accept", ""):
        return {"status": "unsubscribed"}
    return HTMLResponse(
        """
        <!doctype html>
        <meta charset="utf-8">
        <title>Alerta cancelada</title>
        <body style="font-family: sans-serif; max-width: 36rem; margin: 4rem auto; padding: 0 1rem;">
          <h1>Listo, cancelamos la alerta</h1>
          <p>No te vamos a escribir por esta alerta.</p>
        </body>
        """
    )


@router.get("")
async def list_my_alerts(
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    sql = text(
        """
        SELECT
          id, user_id, product_id, target_price, size, active, triggered_at, created_at
        FROM alerts
        WHERE user_id = :user_id
          AND active = true
        ORDER BY created_at DESC
        """
    )
    rows = (await db.execute(sql, {"user_id": str(current_user["id"])})).mappings().all()
    return [dict(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_alert(
    body: AlertCreateBody,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    # Freemium: sólo premium puede tener alertas.
    plan_sql = text("SELECT plan FROM users WHERE id = :id")
    plan_row = (await db.execute(plan_sql, {"id": str(current_user["id"])})).mappings().first()
    plan = plan_row["plan"] if plan_row else "free"
    if plan != "premium":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Alertas disponibles solo para plan premium",
        )

    insert_sql = text(
        """
        INSERT INTO alerts (user_id, product_id, target_price, size, active)
        VALUES (:user_id, :product_id, :target_price, :size, true)
        RETURNING id, user_id, product_id, target_price, size, active, triggered_at, created_at
        """
    )
    row = (await db.execute(
        insert_sql,
        {
            "user_id": str(current_user["id"]),
            "product_id": str(body.product_id),
            "target_price": str(body.target_price),
            "size": body.size,
        },
    )).mappings().first()
    await db.commit()
    if not row:
        raise HTTPException(status_code=500, detail="No se pudo crear la alerta")
    return dict(row)


@router.delete("/{id}")
async def delete_alert(
    id: UUID,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    delete_sql = text(
        """
        DELETE FROM alerts
        WHERE id = :id AND user_id = :user_id
        RETURNING id
        """
    )
    row = (await db.execute(delete_sql, {"id": str(id), "user_id": str(current_user["id"])})).mappings().first()
    await db.commit()
    if not row:
        raise HTTPException(status_code=404, detail="Alert not found")
    return {"status": "deleted"}

