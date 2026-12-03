from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

WINDOW_DAYS = 90
_MONEY = Decimal("0.01")
_PERCENT = Decimal("0.1")


def offer_total(price: Decimal | None, shipping_cost: Decimal | None) -> Decimal | None:
    if price is None:
        return None
    shipping = Decimal("0") if shipping_cost is None else Decimal(shipping_cost)
    return (Decimal(price) + shipping).quantize(_MONEY)


def confidence_for(observations: int) -> str:
    if observations < 5:
        return "insuficiente"
    if observations < 15:
        return "media"
    return "alta"


def median_total(totals: list[Decimal]) -> Decimal | None:
    if not totals:
        return None
    ordered = sorted(totals)
    count = len(ordered)
    middle = count // 2
    if count % 2 == 1:
        return ordered[middle].quantize(_MONEY)
    return ((ordered[middle - 1] + ordered[middle]) / Decimal(2)).quantize(_MONEY)


def percentile_of(current: Decimal, totals: list[Decimal]) -> Decimal:
    """Rango medio: los empates cuentan a la mitad para no marcar caro un precio repetido."""
    below = sum(1 for total in totals if total < current)
    equal = sum(1 for total in totals if total == current)
    raw = (Decimal(below) + (Decimal(equal) / Decimal(2))) * Decimal(100) / Decimal(len(totals))
    return raw.quantize(_PERCENT, rounding=ROUND_HALF_UP)


def verdict_for(percentile: Decimal) -> str:
    if percentile <= Decimal("20"):
        return "buen_precio"
    if percentile >= Decimal("80"):
        return "caro"
    return "precio_normal"


def build_verdict(
    *,
    product_id: UUID,
    current: dict[str, Any] | None,
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    totals = [
        total
        for row in observations
        if (total := offer_total(row["price"], row["shipping_cost"])) is not None
    ]
    count = len(totals)
    confidence = confidence_for(count)
    current_price = None if current is None else current["price"]
    current_shipping = None if current is None else current["shipping_cost"]
    current_total = offer_total(current_price, current_shipping)

    payload: dict[str, Any] = {
        "product_id": product_id,
        "window_days": WINDOW_DAYS,
        "currency": (None if current is None else current.get("currency")) or "MXN",
        "current_listing_id": None if current is None else current["listing_id"],
        "current_price": current_price,
        "current_shipping": current_shipping,
        "current_total": current_total,
        "minimum": min(totals).quantize(_MONEY) if totals else None,
        "median": median_total(totals),
        "maximum": max(totals).quantize(_MONEY) if totals else None,
        "percentile": None,
        "verdict": None,
        "confidence": confidence,
        "observations": count,
        "reason": None,
    }

    if confidence == "insuficiente":
        if count == 0:
            payload["reason"] = "No hay observaciones de precio en los últimos 90 días."
        else:
            payload["reason"] = (
                f"Hay {count} observaciones en 90 días; hacen falta al menos 5 para dar un veredicto."
            )
        return payload

    if current_total is None:
        payload["reason"] = "No hay un precio vigente para comparar."
        return payload

    percentile = percentile_of(current_total, totals)
    payload["percentile"] = percentile
    payload["verdict"] = verdict_for(percentile)
    return payload


async def product_verdict(db: AsyncSession, product_id: UUID) -> dict[str, Any]:
    current_sql = text(
        """
        SELECT
          l.id AS listing_id,
          ph.price,
          ph.shipping_cost,
          ph.currency
        FROM listings l
        JOIN LATERAL (
          SELECT price, shipping_cost, currency
          FROM price_history
          WHERE listing_id = l.id
            AND price IS NOT NULL
            AND condition = 'new'
          ORDER BY scraped_at DESC, id DESC
          LIMIT 1
        ) ph ON true
        WHERE l.product_id = :product_id
          AND l.is_active = true
        """
    )
    history_sql = text(
        """
        SELECT ph.price, ph.shipping_cost
        FROM price_history ph
        LEFT JOIN listings l ON l.id = ph.listing_id
        WHERE COALESCE(l.product_id, ph.product_id) = :product_id
          AND ph.scraped_at >= now() - make_interval(days => :days)
          AND ph.price IS NOT NULL
          AND ph.condition = 'new'
        """
    )
    params = {"product_id": str(product_id)}
    current_rows = (await db.execute(current_sql, params)).mappings().all()
    history_rows = (
        await db.execute(history_sql, {**params, "days": WINDOW_DAYS})
    ).mappings().all()

    current = None
    for row in current_rows:
        candidate = dict(row)
        total = offer_total(candidate["price"], candidate["shipping_cost"])
        if total is None:
            continue
        if current is None or total < current["total"]:
            candidate["total"] = total
            current = candidate

    return build_verdict(
        product_id=product_id,
        current=current,
        observations=[dict(row) for row in history_rows],
    )
