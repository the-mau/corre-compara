"""Canal de ingesta. Los recolectores no escriben en price_history sin pasar por aquí."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

_CONDITIONS = {"new", "used", "refurbished"}
_MAX_PRICE = Decimal("100000")
_MONEY = Decimal("0.01")

_INSERT_PRICE = text(
    """
    WITH saved AS (
      INSERT INTO price_history (
        listing_id, product_id, price, in_stock, currency,
        shipping_cost, seller, condition, source, notes, scraped_at
      )
      VALUES (
        :listing_id, :product_id, :price, :in_stock, :currency,
        :shipping_cost, :seller, :condition, 'ingest', :notes, clock_timestamp()
      )
      RETURNING id, listing_id, scraped_at
    )
    UPDATE listings
    SET last_checked_at = saved.scraped_at
    FROM saved
    WHERE listings.id = saved.listing_id
    RETURNING saved.id
    """
)


def _money(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError("precio inválido") from exc
    return amount.quantize(_MONEY)


def _plain(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text_value = str(value).replace("\x00", "").strip()
    if not text_value:
        return None
    return text_value[:limit]


def _within(left: Decimal, right: Decimal, ratio: Decimal) -> bool:
    if right == 0:
        return False
    return abs(left - right) / right <= ratio


def _median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2 == 1:
        return ordered[middle]
    return ((ordered[middle - 1] + ordered[middle]) / Decimal(2)).quantize(_MONEY)


def _validate(raw: dict[str, Any]) -> dict[str, Any]:
    store = str(raw.get("store") or "").strip().lower()
    external_id = str(raw.get("external_id") or "").strip()
    if not store or not external_id:
        raise ValueError("hacen falta store y external_id")

    if not isinstance(raw.get("in_stock"), bool):
        raise ValueError("in_stock debe ser booleano")
    in_stock = raw["in_stock"]

    price_missing = raw.get("price") is None or raw.get("price") == ""
    if not in_stock and price_missing:
        return {
            "store": store,
            "external_id": external_id,
            "size": _plain(raw.get("size"), 32),
            "out_of_stock": True,
        }

    if price_missing:
        raise ValueError("falta el precio")
    price = _money(raw.get("price"))
    if price is None or price <= 0 or price >= _MAX_PRICE:
        raise ValueError("el precio tiene que ser mayor que 0 y menor que 100000")

    shipping = _money(raw.get("shipping_cost"))
    if shipping is not None and shipping < 0:
        raise ValueError("shipping_cost no puede ser negativo")

    condition = _plain(raw.get("condition"), 32)
    if condition not in _CONDITIONS:
        raise ValueError("condition debe ser new, used o refurbished")

    currency = (_plain(raw.get("currency"), 8) or "MXN").upper()
    if currency != "MXN":
        raise ValueError("currency debe ser MXN")

    return {
        "store": store,
        "external_id": external_id,
        "size": _plain(raw.get("size"), 32),
        "price": price,
        "in_stock": in_stock,
        "shipping_cost": shipping,
        "seller": _plain(raw.get("seller"), 120),
        "condition": condition,
        "currency": currency,
        "notes": _plain(raw.get("notes"), 500),
        "out_of_stock": False,
    }


def _payload(item: dict[str, Any]) -> dict[str, Any]:
    price = item.get("price")
    shipping = item.get("shipping_cost")
    return {
        "store": item["store"],
        "external_id": item["external_id"],
        "size": item.get("size"),
        "price": None if price is None else str(price),
        "in_stock": item.get("in_stock", False),
        "shipping_cost": None if shipping is None else str(shipping),
        "seller": item.get("seller"),
        "condition": item.get("condition"),
        "currency": item.get("currency") or "MXN",
        "notes": item.get("notes"),
    }


class _Duplicate(Exception):
    pass


async def _find_listing(db: AsyncSession, *, store: str, external_id: str, size: str | None) -> dict[str, Any] | None:
    if size is not None:
        sql = text(
            """
            SELECT id, product_id
            FROM listings
            WHERE store = :store
              AND external_id = :external_id
              AND is_active = true
              AND size IS NOT DISTINCT FROM :size
            LIMIT 1
            """
        )
        row = (
            await db.execute(sql, {"store": store, "external_id": external_id, "size": size})
        ).mappings().first()
        return dict(row) if row else None

    rows = (
        await db.execute(
            text(
                """
                SELECT id, product_id
                FROM listings
                WHERE store = :store
                  AND external_id = :external_id
                  AND is_active = true
                ORDER BY created_at
                """
            ),
            {"store": store, "external_id": external_id},
        )
    ).mappings().all()
    if len(rows) == 1:
        return dict(rows[0])
    if len(rows) > 1:
        raise ValueError("hay más de un listing activo; indica la talla")
    return None


async def _baseline(db: AsyncSession, listing_id: str) -> tuple[Decimal | None, str]:
    recent = (
        await db.execute(
            text(
                """
                SELECT price
                FROM price_history
                WHERE listing_id = :listing_id
                  AND price IS NOT NULL
                  AND scraped_at >= now() - interval '30 days'
                """
            ),
            {"listing_id": listing_id},
        )
    ).all()
    if recent:
        return _median([Decimal(row[0]) for row in recent]), "la mediana de 30 días"
    last = (
        await db.execute(
            text(
                """
                SELECT price
                FROM price_history
                WHERE listing_id = :listing_id
                  AND price IS NOT NULL
                ORDER BY scraped_at DESC, id DESC
                LIMIT 1
                """
            ),
            {"listing_id": listing_id},
        )
    ).first()
    if last:
        return Decimal(last[0]), "el último precio aceptado"
    return None, ""


_COINCIDENCE = "aprobada por coincidencia con una corrida posterior"


async def _previous_quarantine(
    db: AsyncSession,
    listing_id: str,
    collector: str,
    run_id: str,
) -> tuple[Decimal, str, str, str] | None:
    row = (
        await db.execute(
            text(
                """
                SELECT io.collector, io.run_id, io.status, q.id AS quarantine_id, q.status AS quarantine_status, q.payload
                FROM ingest_observations io
                LEFT JOIN price_quarantine q ON q.id = io.quarantine_id
                WHERE io.listing_id = :listing_id
                ORDER BY io.created_at DESC, io.id DESC
                LIMIT 1
                """
            ),
            {"listing_id": listing_id},
        )
    ).mappings().first()
    if not row or row["status"] != "quarantined" or row["quarantine_status"] != "pending" or not row["payload"]:
        return None
    if row["collector"] == collector and row["run_id"] == run_id:
        return None
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    raw_price = payload.get("price")
    if raw_price is None or row["quarantine_id"] is None:
        return None
    return Decimal(str(raw_price)), str(row["quarantine_id"]), str(row["collector"]), str(row["run_id"])


async def _promote_original(
    db: AsyncSession,
    *,
    quarantine_id: str,
    price_history_id: str,
    collector: str,
    run_id: str,
) -> None:
    """Cierra la fila original. El precio ya quedó en price_history una sola vez."""
    await db.execute(
        text(
            """
            UPDATE price_quarantine
            SET status = 'promoted',
                reviewed_at = now(),
                reason = :reason
            WHERE id = :id
              AND status = 'pending'
            """
        ),
        {"id": quarantine_id, "reason": _COINCIDENCE},
    )
    await db.execute(
        text(
            """
            UPDATE ingest_observations
            SET status = 'promoted',
                price_history_id = :price_history_id
            WHERE quarantine_id = :id
              AND status = 'quarantined'
            """
        ),
        {"id": quarantine_id, "price_history_id": price_history_id},
    )
    await db.execute(
        text(
            """
            UPDATE ingest_runs
            SET accepted = accepted + 1,
                quarantined = GREATEST(quarantined - 1, 0)
            WHERE collector = :collector
              AND run_id = :run_id
            """
        ),
        {"collector": collector, "run_id": run_id},
    )


async def _save_price(db: AsyncSession, listing: dict[str, Any], item: dict[str, Any]) -> str:
    new_id = (
        await db.execute(
            _INSERT_PRICE,
            {
                "listing_id": str(listing["id"]),
                "product_id": str(listing["product_id"]),
                "price": item["price"],
                "in_stock": item["in_stock"],
                "currency": item["currency"],
                "shipping_cost": item["shipping_cost"],
                "seller": item["seller"],
                "condition": item["condition"],
                "notes": item["notes"],
            },
        )
    ).scalar_one()
    return str(new_id)


async def _remember(
    db: AsyncSession,
    *,
    run_id: str,
    listing_id: str,
    collector: str,
    status: str,
    quarantine_id: str | None,
    price_history_id: str | None,
) -> bool:
    row = (
        await db.execute(
            text(
                """
                INSERT INTO ingest_observations (
                  run_id, listing_id, collector, status, quarantine_id, price_history_id
                )
                VALUES (
                  :run_id, :listing_id, :collector, :status, :quarantine_id, :price_history_id
                )
                ON CONFLICT (collector, run_id, listing_id) DO NOTHING
                RETURNING id
                """
            ),
            {
                "run_id": run_id,
                "listing_id": listing_id,
                "collector": collector,
                "status": status,
                "quarantine_id": quarantine_id,
                "price_history_id": price_history_id,
            },
        )
    ).first()
    return row is not None


async def _already_seen(db: AsyncSession, collector: str, run_id: str, listing_id: str) -> bool:
    row = (
        await db.execute(
            text(
                """
                SELECT 1 FROM ingest_observations
                WHERE collector = :collector
                  AND run_id = :run_id
                  AND listing_id = :listing_id
                """
            ),
            {"collector": collector, "run_id": run_id, "listing_id": listing_id},
        )
    ).first()
    return row is not None


async def ingest_prices(
    db: AsyncSession,
    *,
    collector: str,
    run_id: str,
    observations: list[dict[str, Any]],
) -> dict[str, Any]:
    accepted = 0
    quarantined = 0
    rejected = 0
    details: list[dict[str, Any]] = []

    for raw in observations:
        external_id = str((raw or {}).get("external_id") or "").strip() or None
        try:
            item = _validate(raw or {})
        except ValueError as exc:
            rejected += 1
            details.append({"external_id": external_id, "status": "rejected", "reason": str(exc)})
            continue

        try:
            listing = await _find_listing(
                db,
                store=item["store"],
                external_id=item["external_id"],
                size=item.get("size"),
            )
        except ValueError as exc:
            rejected += 1
            details.append({"external_id": item["external_id"], "status": "rejected", "reason": str(exc)})
            continue
        if not listing:
            rejected += 1
            details.append(
                {
                    "external_id": item["external_id"],
                    "status": "rejected",
                    "reason": "no hay un listing activo con ese store y external_id",
                }
            )
            continue

        listing_id = str(listing["id"])
        if await _already_seen(db, collector, run_id, listing_id):
            details.append(
                {
                    "external_id": item["external_id"],
                    "status": "duplicate",
                    "reason": "esa corrida ya procesó este listing",
                }
            )
            continue

        try:
            async with db.begin_nested():
                if item.get("out_of_stock"):
                    await db.execute(
                        text(
                            """
                            UPDATE listings
                            SET last_checked_at = clock_timestamp()
                            WHERE id = :listing_id
                            """
                        ),
                        {"listing_id": listing_id},
                    )
                    stored = await _remember(
                        db,
                        run_id=run_id,
                        listing_id=listing_id,
                        collector=collector,
                        status="out_of_stock",
                        quarantine_id=None,
                        price_history_id=None,
                    )
                    if not stored:
                        raise _Duplicate()
                    outcome = ("accepted", "agotado")
                else:
                    baseline, baseline_name = await _baseline(db, listing_id)
                    far = baseline is not None and not _within(item["price"], baseline, Decimal("0.40"))
                    previous = await _previous_quarantine(db, listing_id, collector, run_id) if far else None
                    previous_price = None if previous is None else previous[0]
                    previous_id = None if previous is None else previous[1]
                    previous_collector = None if previous is None else previous[2]
                    previous_run = None if previous is None else previous[3]
                    promote = previous_price is not None and _within(item["price"], previous_price, Decimal("0.02"))
                    if far and not promote:
                        reason = f"difiere más del 40% de {baseline_name}"
                        quarantine_id = (
                            await db.execute(
                                text(
                                    """
                                    INSERT INTO price_quarantine (
                                      collector, run_id, listing_id, payload, reason
                                    )
                                    VALUES (
                                      :collector, :run_id, :listing_id, CAST(:payload AS jsonb), :reason
                                    )
                                    RETURNING id
                                    """
                                ),
                                {
                                    "collector": collector,
                                    "run_id": run_id,
                                    "listing_id": listing_id,
                                    "payload": json.dumps(_payload(item)),
                                    "reason": reason,
                                },
                            )
                        ).scalar_one()
                        stored = await _remember(
                            db,
                            run_id=run_id,
                            listing_id=listing_id,
                            collector=collector,
                            status="quarantined",
                            quarantine_id=str(quarantine_id),
                            price_history_id=None,
                        )
                        if not stored:
                            raise _Duplicate()
                        outcome = ("quarantined", reason)
                    else:
                        price_id = await _save_price(db, listing, item)
                        if promote and previous_id and previous_collector and previous_run:
                            await _promote_original(
                                db,
                                quarantine_id=previous_id,
                                price_history_id=price_id,
                                collector=previous_collector,
                                run_id=previous_run,
                            )
                        stored = await _remember(
                            db,
                            run_id=run_id,
                            listing_id=listing_id,
                            collector=collector,
                            status="accepted",
                            quarantine_id=None,
                            price_history_id=price_id,
                        )
                        if not stored:
                            raise _Duplicate()
                        reason = "coincide con la corrida anterior" if promote else None
                        outcome = ("accepted", reason)
        except _Duplicate:
            outcome = ("duplicate", "esa corrida ya procesó este listing")
        except IntegrityError as exc:
            if getattr(getattr(exc, "orig", None), "sqlstate", None) != "23505":
                raise
            outcome = ("duplicate", "esa corrida ya procesó este listing")

        status, reason = outcome
        if status == "accepted":
            accepted += 1
        elif status == "quarantined":
            quarantined += 1
        details.append({"external_id": item["external_id"], "status": status, "reason": reason})

    await db.execute(
        text(
            """
            INSERT INTO ingest_runs (collector, run_id, accepted, quarantined, rejected)
            VALUES (:collector, :run_id, :accepted, :quarantined, :rejected)
            ON CONFLICT (collector, run_id) DO UPDATE SET
              accepted = ingest_runs.accepted + EXCLUDED.accepted,
              quarantined = ingest_runs.quarantined + EXCLUDED.quarantined,
              rejected = ingest_runs.rejected + EXCLUDED.rejected,
              updated_at = now()
            """
        ),
        {
            "collector": collector,
            "run_id": run_id,
            "accepted": accepted,
            "quarantined": quarantined,
            "rejected": rejected,
        },
    )
    await db.commit()
    return {
        "accepted": accepted,
        "quarantined": quarantined,
        "rejected": rejected,
        "details": details,
    }


async def list_quarantine(db: AsyncSession, *, status: str = "pending") -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, collector, run_id, listing_id, payload, reason, status, created_at, reviewed_at
                FROM price_quarantine
                WHERE status = :status
                ORDER BY created_at, id
                LIMIT 200
                """
            ),
            {"status": status},
        )
    ).mappings().all()
    return [dict(row) for row in rows]


async def approve_quarantine(db: AsyncSession, quarantine_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id, listing_id, payload, status
                FROM price_quarantine
                WHERE id = :id
                """
            ),
            {"id": quarantine_id},
        )
    ).mappings().first()
    if not row:
        return {"error": "not_found"}
    if row["status"] != "pending":
        return {"error": "not_pending", "status": row["status"]}

    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    if payload.get("price") is None:
        return {"error": "no_price"}
    listing = (
        await db.execute(
            text("SELECT id, product_id FROM listings WHERE id = :id"),
            {"id": str(row["listing_id"])},
        )
    ).mappings().first()
    if not listing:
        return {"error": "not_found"}

    item = {
        "price": Decimal(str(payload["price"])),
        "in_stock": bool(payload.get("in_stock")),
        "currency": payload.get("currency") or "MXN",
        "shipping_cost": None if payload.get("shipping_cost") is None else Decimal(str(payload["shipping_cost"])),
        "seller": payload.get("seller"),
        "condition": payload.get("condition") or "new",
        "notes": payload.get("notes"),
    }
    existing_id = (
        await db.execute(
            text(
                """
                SELECT id
                FROM price_history
                WHERE listing_id = :listing_id
                  AND price = :price
                ORDER BY scraped_at DESC, id DESC
                LIMIT 1
                """
            ),
            {"listing_id": str(listing["id"]), "price": item["price"]},
        )
    ).scalar_one_or_none()
    if existing_id is None:
        price_id = await _save_price(db, dict(listing), item)
    else:
        price_id = str(existing_id)
    await db.execute(
        text(
            """
            UPDATE price_quarantine
            SET status = 'approved', reviewed_at = now()
            WHERE id = :id AND status = 'pending'
            """
        ),
        {"id": quarantine_id},
    )
    await db.commit()
    return {"status": "approved", "price_history_id": price_id, "inserted": existing_id is None}


async def reject_quarantine(db: AsyncSession, quarantine_id: str) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                UPDATE price_quarantine
                SET status = 'rejected', reviewed_at = now()
                WHERE id = :id AND status = 'pending'
                RETURNING id
                """
            ),
            {"id": quarantine_id},
        )
    ).first()
    await db.commit()
    if not row:
        existing = (
            await db.execute(
                text("SELECT status FROM price_quarantine WHERE id = :id"),
                {"id": quarantine_id},
            )
        ).first()
        if not existing:
            return {"error": "not_found"}
        return {"error": "not_pending"}
    return {"status": "rejected"}


_LISTING_COVERAGE = text(
    """
    SELECT
      count(*) FILTER (
        WHERE l.is_active
          AND latest.scraped_at IS NOT NULL
          AND latest.scraped_at < now() - interval '48 hours'
      ) AS listings_stale_48h,
      count(*) FILTER (
        WHERE l.is_active
          AND latest.scraped_at IS NULL
      ) AS listings_never_priced,
      count(*) FILTER (
        WHERE l.is_active
          AND latest.scraped_at IS NOT NULL
      ) AS listings_priced
    FROM listings l
    LEFT JOIN LATERAL (
      SELECT max(ph.scraped_at) AS scraped_at
      FROM price_history ph
      WHERE ph.listing_id = l.id
    ) latest ON true
    """
)


async def listing_coverage(db: AsyncSession) -> dict[str, int]:
    """Stale es la última observación con más de 48 h. Quien nunca tuvo precio no entra."""
    row = (await db.execute(_LISTING_COVERAGE)).mappings().one()
    return {
        "listings_stale_48h": int(row["listings_stale_48h"] or 0),
        "listings_never_priced": int(row["listings_never_priced"] or 0),
        "listings_priced": int(row["listings_priced"] or 0),
    }


async def public_status(db: AsyncSession) -> dict[str, Any]:
    summary = (
        await db.execute(
            text(
                """
                SELECT
                  (SELECT max(updated_at) FROM ingest_runs) AS last_ingest_at,
                  (
                    SELECT count(*)
                    FROM ingest_observations
                    WHERE status IN ('accepted', 'out_of_stock')
                      AND created_at >= now() - interval '24 hours'
                  ) AS ingested_24h,
                  (
                    SELECT count(*) FROM price_quarantine WHERE status = 'pending'
                  ) AS quarantined_pending,
                  (SELECT count(*) FROM listings WHERE is_active) AS listings_total,
                  (
                    SELECT count(DISTINCT l.id)
                    FROM listings l
                    JOIN price_history ph ON ph.listing_id = l.id
                    WHERE l.is_active
                      AND ph.price IS NOT NULL
                      AND ph.scraped_at >= now() - interval '24 hours'
                  ) AS listings_with_price_24h
                """
            )
        )
    ).mappings().one()
    coverage = await listing_coverage(db)

    collectors = (
        await db.execute(
            text(
                """
                SELECT DISTINCT ON (collector)
                  collector AS name,
                  updated_at AS last_run_at,
                  accepted,
                  quarantined,
                  rejected
                FROM ingest_runs
                ORDER BY collector, updated_at DESC, created_at DESC
                """
            )
        )
    ).mappings().all()
    payload = dict(summary)
    payload["listings_stale_48h"] = coverage["listings_stale_48h"]
    payload["listings_never_priced"] = coverage["listings_never_priced"]
    payload["collectors"] = [dict(row) for row in collectors]
    return payload
