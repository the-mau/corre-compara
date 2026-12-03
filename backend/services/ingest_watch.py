"""Vigilancia de la ingesta. Un correo por condición, como máximo cada 24 horas."""

import html
import logging
import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from services.mailer import send_email

logger = logging.getLogger(__name__)

_REASONS = {
    "no_ingest_36h": "No hubo ingesta de precios en las últimas 36 horas.",
    "quarantine_aged_24h": "Hay precios en cuarentena desde hace más de 24 horas.",
    "run_failure_30pct": "Más del 30% de la última corrida quedó en cuarentena o fue rechazado.",
    "listings_stale_30pct": "Más del 30% de los listings activos llevan 48 horas sin un precio nuevo.",
}


async def _problems(db: AsyncSession) -> list[str]:
    found: list[str] = []
    quiet = (
        await db.execute(
            text(
                """
                SELECT NOT EXISTS (
                  SELECT 1 FROM ingest_runs
                  WHERE updated_at >= now() - interval '36 hours'
                )
                """
            )
        )
    ).scalar_one()
    if quiet:
        found.append("no_ingest_36h")

    aged = (
        await db.execute(
            text(
                """
                SELECT 1 FROM price_quarantine
                WHERE status = 'pending'
                  AND created_at < now() - interval '24 hours'
                LIMIT 1
                """
            )
        )
    ).first()
    if aged:
        found.append("quarantine_aged_24h")

    last_run = (
        await db.execute(
            text(
                """
                SELECT accepted, quarantined, rejected
                FROM ingest_runs
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1
                """
            )
        )
    ).mappings().first()
    if last_run:
        total = int(last_run["accepted"]) + int(last_run["quarantined"]) + int(last_run["rejected"])
        failed = int(last_run["quarantined"]) + int(last_run["rejected"])
        if total > 0 and failed / total > 0.30:
            found.append("run_failure_30pct")

    counts = (
        await db.execute(
            text(
                """
                SELECT
                  count(*) FILTER (WHERE is_active) AS total,
                  count(*) FILTER (
                    WHERE is_active
                      AND NOT EXISTS (
                        SELECT 1 FROM price_history ph
                        WHERE ph.listing_id = listings.id
                          AND ph.price IS NOT NULL
                          AND ph.scraped_at >= now() - interval '48 hours'
                      )
                  ) AS stale
                FROM listings
                """
            )
        )
    ).mappings().one()
    total_listings = int(counts["total"] or 0)
    stale = int(counts["stale"] or 0)
    if total_listings > 0 and stale / total_listings > 0.30:
        found.append("listings_stale_30pct")
    return found


async def _due(db: AsyncSession, condition: str) -> bool:
    sent = (
        await db.execute(
            text(
                """
                SELECT last_sent_at >= now() - interval '24 hours'
                FROM ingest_watch_notices
                WHERE condition = :condition
                """
            ),
            {"condition": condition},
        )
    ).scalar_one_or_none()
    return not bool(sent)


async def _mark(db: AsyncSession, condition: str) -> None:
    await db.execute(
        text(
            """
            INSERT INTO ingest_watch_notices (condition, last_sent_at)
            VALUES (:condition, now())
            ON CONFLICT (condition) DO UPDATE SET last_sent_at = now()
            """
        ),
        {"condition": condition},
    )
    await db.commit()


async def review_ingest(db: AsyncSession) -> dict[str, list[str]]:
    recipient = os.getenv("ADMIN_ALERT_EMAIL", "").strip()
    sent: list[str] = []
    skipped: list[str] = []
    for condition in await _problems(db):
        if not await _due(db, condition):
            skipped.append(condition)
            continue
        if not recipient:
            logger.error("No se avisó %s: falta ADMIN_ALERT_EMAIL", condition)
            skipped.append(condition)
            continue
        reason = _REASONS[condition]
        delivered = await send_email(
            to=recipient,
            subject="Corre Compara: vigilancia de precios",
            html_body=f"<p>{html.escape(reason)}</p>",
        )
        if not delivered:
            skipped.append(condition)
            continue
        await _mark(db, condition)
        sent.append(condition)
    return {"sent": sent, "skipped": skipped}
