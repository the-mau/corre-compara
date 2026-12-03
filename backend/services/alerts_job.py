import logging
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.mailer import send_email, triggered_html
from services.pricing import best_offer_at_or_below, store_label

logger = logging.getLogger(__name__)


async def evaluate_alerts(db: AsyncSession) -> dict[str, Any]:
    """Marca y avisa cada alerta activa como máximo una vez.

    Las pending no se evalúan. Las que llevan más de 48 horas pendientes pasan a expired.
    """
    await db.execute(text("SELECT 1"))
    expired_rows = (
        await db.execute(
            text(
                """
                UPDATE alerts
                SET status = 'expired', active = false
                WHERE status = 'pending'
                  AND created_at < now() - interval '48 hours'
                RETURNING id
                """
            )
        )
    ).all()
    await db.commit()

    sql = text(
        """
        SELECT
          a.id,
          a.email,
          a.product_id,
          a.size,
          a.target_price,
          a.unsubscribe_token,
          p.name AS product_name
        FROM alerts a
        JOIN products p ON p.id = a.product_id
        WHERE a.status = 'active'
          AND a.email IS NOT NULL
          AND (a.expires_at IS NULL OR a.expires_at > now())
        ORDER BY a.created_at
        """
    )
    alerts = (await db.execute(sql)).mappings().all()
    triggered = 0
    errors: list[dict[str, str]] = []

    for alert in alerts:
        offer = await best_offer_at_or_below(
            db,
            product_id=alert["product_id"],
            size=alert["size"],
            target_price=Decimal(alert["target_price"]),
        )
        if offer is None:
            continue

        claimed = (
            await db.execute(
                text(
                    """
                    UPDATE alerts
                    SET status = 'triggered',
                        active = false,
                        triggered_at = COALESCE(triggered_at, now()),
                        last_notified_at = now()
                    WHERE id = :id
                      AND status = 'active'
                    RETURNING id
                    """
                ),
                {"id": str(alert["id"])},
            )
        ).first()
        if not claimed:
            continue
        await db.commit()

        sent = await send_email(
            to=alert["email"],
            subject=f"Bajó el precio de {alert['product_name']}",
            html_body=triggered_html(
                product_name=alert["product_name"],
                price=Decimal(offer["price"]),
                target_price=Decimal(alert["target_price"]),
                store=store_label(offer["store"]),
                listing_id=str(offer["listing_id"]),
                token=str(alert["unsubscribe_token"]),
            ),
        )
        if sent:
            triggered += 1
            continue

        logger.error("No se pudo enviar la alerta %s; queda activa para el siguiente cron", alert["id"])
        await db.execute(
            text(
                """
                UPDATE alerts
                SET status = 'active',
                    active = true,
                    last_notified_at = NULL
                WHERE id = :id
                  AND status = 'triggered'
                """
            ),
            {"id": str(alert["id"])},
        )
        await db.commit()
        errors.append({"alert_id": str(alert["id"]), "error": "no se pudo enviar el correo"})

    return {
        "db": "ok",
        "evaluated": len(alerts),
        "triggered": triggered,
        "expired": len(expired_rows),
        "errors": errors,
    }
