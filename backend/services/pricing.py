import logging
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

STORE_LABELS = {
    "amazon_mx": "Amazon México",
    "amazon": "Amazon",
    "mercadolibre": "Mercado Libre",
    "liverpool": "Liverpool",
    "dportenis": "Dportenis",
    "innvictus": "Innvictus",
    "decathlon": "Decathlon",
}


def store_label(store: str | None) -> str:
    if not store:
        return "Tienda"
    key = store.strip().lower()
    return STORE_LABELS.get(key, key.replace("_", " ").title())


def _clean_size(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    return cleaned or None


def _row_price(row: dict[str, Any]) -> dict[str, Any]:
    size = row.get("size")
    price = row.get("price")
    scraped_at = row.get("scraped_at")
    return {
        "id": row.get("id") or row.get("listing_id"),
        "product_id": row.get("product_id"),
        "listing_id": row.get("listing_id"),
        "store_id": row.get("store_id"),
        "store": row.get("store"),
        "store_name": row.get("store_name") or store_label(row.get("store")),
        "domain": row.get("domain"),
        "url": row.get("url"),
        "affiliate_url": row.get("affiliate_url"),
        "external_id": row.get("external_id"),
        "price": price,
        "currency": "MXN",
        "in_stock": bool(row.get("in_stock")) if price is not None else False,
        "size": size,
        "size_available": [size] if size else [],
        "historical_min": row.get("historical_min"),
        "scraped_at": scraped_at,
    }


async def latest_prices(db: AsyncSession, product_id: UUID) -> list[dict[str, Any]]:
    """Último precio por listing activo, más el mínimo histórico de ese listing."""
    sql = text(
        """
        SELECT
          ph.id,
          l.product_id,
          l.id AS listing_id,
          l.store,
          l.url,
          l.affiliate_url,
          l.external_id,
          l.size,
          ph.price,
          ph.in_stock,
          ph.scraped_at,
          (
            SELECT MIN(p2.price)
            FROM price_history p2
            WHERE p2.listing_id = l.id
          ) AS historical_min
        FROM listings l
        LEFT JOIN LATERAL (
          SELECT id, price, in_stock, scraped_at
          FROM price_history
          WHERE listing_id = l.id
          ORDER BY scraped_at DESC, id DESC
          LIMIT 1
        ) ph ON true
        WHERE l.product_id = :product_id
          AND l.is_active = true
        ORDER BY ph.price ASC NULLS LAST, l.store
        """
    )
    rows = (await db.execute(sql, {"product_id": str(product_id)})).mappings().all()
    prices = [_row_price(dict(row)) for row in rows]

    orphan_sql = text(
        """
        SELECT DISTINCT ON (ph.store_id)
          ph.id,
          ph.product_id,
          NULL::uuid AS listing_id,
          ph.store_id,
          s.name AS store_name,
          s.domain,
          ph.url,
          ph.price,
          ph.in_stock,
          ph.scraped_at,
          (
            SELECT MIN(p2.price)
            FROM price_history p2
            WHERE p2.product_id = ph.product_id
              AND p2.store_id = ph.store_id
              AND p2.listing_id IS NULL
          ) AS historical_min
        FROM price_history ph
        JOIN stores s ON s.id = ph.store_id
        WHERE ph.product_id = :product_id
          AND ph.listing_id IS NULL
        ORDER BY ph.store_id, ph.scraped_at DESC
        """
    )
    orphans = (await db.execute(orphan_sql, {"product_id": str(product_id)})).mappings().all()
    prices.extend(_row_price(dict(row)) for row in orphans)
    return prices


async def price_history_points(db: AsyncSession, product_id: UUID, days: int) -> list[dict[str, Any]]:
    """Cada observación dentro de la ventana, para que un mismo día no esconda cargas."""
    sql = text(
        """
        SELECT
          ph.id,
          COALESCE(l.product_id, ph.product_id) AS product_id,
          ph.listing_id,
          l.store,
          COALESCE(l.url, ph.url) AS url,
          l.affiliate_url,
          l.external_id,
          l.size,
          ph.price,
          ph.in_stock,
          ph.scraped_at
        FROM price_history ph
        LEFT JOIN listings l ON l.id = ph.listing_id
        WHERE COALESCE(l.product_id, ph.product_id) = :product_id
          AND ph.scraped_at >= now() - make_interval(days => :days)
          AND ph.price IS NOT NULL
        ORDER BY ph.scraped_at ASC, ph.id ASC
        """
    )
    rows = (
        await db.execute(sql, {"product_id": str(product_id), "days": days})
    ).mappings().all()
    return [_row_price(dict(row)) for row in rows]


async def product_sizes(db: AsyncSession, product_id: UUID) -> list[str]:
    sql = text(
        """
        SELECT DISTINCT size
        FROM listings
        WHERE product_id = :product_id
          AND is_active = true
          AND size IS NOT NULL
        ORDER BY size
        """
    )
    rows = (await db.execute(sql, {"product_id": str(product_id)})).all()
    return [row[0] for row in rows if row[0]]


def parse_price(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        amount = value
    else:
        raw = str(value).strip().replace("$", "").replace("MXN", "").replace(" ", "")
        if "," in raw and "." in raw:
            raw = raw.replace(",", "")
        elif "," in raw and "." not in raw:
            raw = raw.replace(",", ".")
        try:
            amount = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError("precio inválido") from exc
    if amount < 0:
        raise ValueError("el precio no puede ser negativo")
    return amount.quantize(Decimal("0.01"))


def parse_in_stock(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "t", "yes", "y", "si", "sí"}


PRICE_SOURCES = {"csv", "manual", "cron"}


def parse_currency(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "MXN"
    code = str(value).strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError("currency debe ser un código de 3 letras")
    return code


def parse_shipping_cost(value: Any) -> Decimal | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        amount = parse_price(value)
    except ValueError as exc:
        message = str(exc)
        if "negativo" in message:
            raise ValueError("shipping_cost no puede ser negativo") from exc
        raise ValueError("shipping_cost inválido") from exc
    return amount


def parse_seller(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = str(value).strip()
    if not cleaned:
        return None
    if len(cleaned) > 120:
        raise ValueError("seller es demasiado largo")
    return cleaned


def parse_condition(value: Any) -> str:
    if value is None or str(value).strip() == "":
        return "new"
    cleaned = str(value).strip().lower()
    if len(cleaned) > 32:
        raise ValueError("condition es demasiado largo")
    return cleaned


def parse_source(value: Any, default: str) -> str:
    """csv en el script, manual en el admin, cron en lo que escriba el cron."""
    if value is None or str(value).strip() == "":
        chosen = default
    else:
        chosen = str(value).strip().lower()
    if chosen not in PRICE_SOURCES:
        raise ValueError("source debe ser csv, manual o cron")
    return chosen


async def _find_listing(
    db: AsyncSession,
    *,
    listing_id: str | None,
    store: str | None,
    external_id: str | None,
    size: str | None,
) -> dict[str, Any] | None:
    if listing_id:
        sql = text(
            """
            SELECT id, product_id, store
            FROM listings
            WHERE id = :id
            """
        )
        row = (await db.execute(sql, {"id": listing_id})).mappings().first()
        return dict(row) if row else None

    sql = text(
        """
        SELECT id, product_id, store
        FROM listings
        WHERE store = :store
          AND external_id = :external_id
          AND size IS NOT DISTINCT FROM :size
        LIMIT 1
        """
    )
    row = (
        await db.execute(
            sql,
            {"store": store, "external_id": external_id, "size": size},
        )
    ).mappings().first()
    return dict(row) if row else None


async def insert_price_batch(
    db: AsyncSession,
    items: list[dict[str, Any]],
    *,
    source: str = "manual",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Inserta observaciones. `source` es el origen cuando la fila no trae uno.

    El cron de alertas no escribe precios. Quien llegue a escribirlos desde ahí
    debe llamar con source='cron'.
    """
    inserted = 0
    ids: list[str] = []
    planned: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    insert_sql = text(
        """
        WITH saved AS (
          INSERT INTO price_history (
            listing_id, product_id, price, in_stock, currency,
            shipping_cost, seller, condition, source, scraped_at
          )
          VALUES (
            :listing_id, :product_id, :price, :in_stock, :currency,
            :shipping_cost, :seller, :condition, :source, clock_timestamp()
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

    for index, item in enumerate(items, start=1):
        store = (item.get("store") or "").strip().lower() or None
        external_id = (item.get("external_id") or "").strip() or None
        size = _clean_size(item.get("size"))
        listing_id = str(item["listing_id"]) if item.get("listing_id") else None
        try:
            price = parse_price(item.get("price"))
            in_stock = parse_in_stock(item.get("in_stock", True))
            currency = parse_currency(item.get("currency"))
            shipping_cost = parse_shipping_cost(item.get("shipping_cost"))
            seller = parse_seller(item.get("seller"))
            condition = parse_condition(item.get("condition"))
            row_source = parse_source(item.get("source"), source)
        except ValueError as exc:
            errors.append({"row": index, "error": str(exc)})
            continue

        if not listing_id and not (store and external_id):
            errors.append({"row": index, "error": "hace falta listing_id o store + external_id"})
            continue

        try:
            listing = await _find_listing(
                db,
                listing_id=listing_id,
                store=store,
                external_id=external_id,
                size=size,
            )
            if not listing:
                errors.append(
                    {
                        "row": index,
                        "store": store,
                        "external_id": external_id,
                        "size": size,
                        "error": "listing no encontrado",
                    }
                )
                continue
            planned_row = {
                "row": index,
                "listing_id": str(listing["id"]),
                "product_id": str(listing["product_id"]),
                "store": store,
                "external_id": external_id,
                "size": size,
                "price": str(price),
                "in_stock": in_stock,
                "currency": currency,
                "shipping_cost": None if shipping_cost is None else str(shipping_cost),
                "seller": seller,
                "condition": condition,
                "source": row_source,
            }
            if dry_run:
                planned.append(planned_row)
                inserted += 1
                continue
            async with db.begin_nested():
                new_id = (
                    await db.execute(
                        insert_sql,
                        {
                            "listing_id": str(listing["id"]),
                            "product_id": str(listing["product_id"]),
                            "price": price,
                            "in_stock": in_stock,
                            "currency": currency,
                            "shipping_cost": shipping_cost,
                            "seller": seller,
                            "condition": condition,
                            "source": row_source,
                        },
                    )
                ).scalar_one()
            inserted += 1
            ids.append(str(new_id))
        except Exception:
            logger.exception("No se pudo insertar el precio de la fila %s", index)
            errors.append({"row": index, "error": "no se pudo guardar el precio"})

    return {"inserted": inserted, "ids": ids, "errors": errors, "planned": planned, "dry_run": dry_run}


async def upsert_listings(db: AsyncSession, items: list[dict[str, Any]]) -> dict[str, Any]:
    upserted = 0
    errors: list[dict[str, Any]] = []
    sql = text(
        """
        INSERT INTO listings (product_id, store, url, external_id, size, affiliate_url, is_active)
        VALUES (:product_id, :store, :url, :external_id, :size, :affiliate_url, :is_active)
        ON CONFLICT ON CONSTRAINT listings_store_external_id_size_key
        DO UPDATE SET
          product_id = EXCLUDED.product_id,
          url = EXCLUDED.url,
          affiliate_url = COALESCE(EXCLUDED.affiliate_url, listings.affiliate_url),
          is_active = EXCLUDED.is_active
        RETURNING id
        """
    )
    for index, item in enumerate(items, start=1):
        try:
            product_id = str(item["product_id"])
            store = str(item["store"]).strip().lower()
            url = str(item["url"]).strip()
            external_id = str(item["external_id"]).strip()
            if not store or not url or not external_id:
                raise ValueError("store, url y external_id son obligatorios")
            async with db.begin_nested():
                await db.execute(
                    sql,
                    {
                        "product_id": product_id,
                        "store": store,
                        "url": url,
                        "external_id": external_id,
                        "size": _clean_size(item.get("size")),
                        "affiliate_url": (item.get("affiliate_url") or None),
                        "is_active": bool(item.get("is_active", True)),
                    },
                )
            upserted += 1
        except Exception as exc:
            logger.exception("No se pudo guardar el listing de la fila %s", index)
            errors.append({"row": index, "error": str(exc.__cause__ or exc)})
    return {"upserted": upserted, "errors": errors}


async def sync_amazon_listings(db: AsyncSession) -> int:
    sql = text(
        """
        INSERT INTO listings (product_id, store, url, external_id, is_active)
        SELECT
          p.id,
          'amazon_mx',
          CASE
            WHEN NULLIF(split_part(COALESCE(p.amazon_url, ''), '?', 1), '') IS NOT NULL
              THEN split_part(p.amazon_url, '?', 1)
            ELSE 'https://www.amazon.com.mx/dp/' || btrim(p.asin)
          END,
          btrim(p.asin),
          true
        FROM products p
        WHERE p.asin IS NOT NULL
          AND btrim(p.asin) <> ''
        ON CONFLICT ON CONSTRAINT listings_store_external_id_size_key DO NOTHING
        RETURNING id
        """
    )
    rows = (await db.execute(sql)).all()
    return len(rows)


async def listing_for_redirect(db: AsyncSession, listing_id: UUID) -> dict[str, Any] | None:
    sql = text(
        """
        SELECT
          l.id,
          l.product_id,
          l.store,
          l.url,
          l.affiliate_url,
          ph.price AS latest_price
        FROM listings l
        LEFT JOIN LATERAL (
          SELECT price
          FROM price_history
          WHERE listing_id = l.id
          ORDER BY scraped_at DESC, id DESC
          LIMIT 1
        ) ph ON true
        WHERE l.id = :id
        """
    )
    row = (await db.execute(sql, {"id": str(listing_id)})).mappings().first()
    return dict(row) if row else None


async def insert_click(
    db: AsyncSession,
    *,
    listing_id: UUID,
    product_id: UUID,
    session_id: str | None,
    price_at_click: Decimal | None,
    store: str,
    user_agent: str | None,
    referrer: str | None,
) -> None:
    sql = text(
        """
        INSERT INTO clicks (
          listing_id, product_id, session_id, price_at_click, store, user_agent, referrer
        )
        VALUES (
          :listing_id, :product_id, :session_id, :price_at_click, :store, :user_agent, :referrer
        )
        """
    )
    await db.execute(
        sql,
        {
            "listing_id": str(listing_id),
            "product_id": str(product_id),
            "session_id": (session_id or "")[:80] or None,
            "price_at_click": price_at_click,
            "store": store,
            "user_agent": (user_agent or "")[:500] or None,
            "referrer": (referrer or "")[:500] or None,
        },
    )


async def best_offer_at_or_below(
    db: AsyncSession,
    *,
    product_id: UUID,
    size: str | None,
    target_price: Decimal,
) -> dict[str, Any] | None:
    sql = text(
        """
        SELECT
          l.id AS listing_id,
          l.store,
          l.size AS listing_size,
          ph.price,
          ph.in_stock,
          CASE
            WHEN CAST(:size AS text) IS NOT NULL AND l.size IS NOT DISTINCT FROM CAST(:size AS text) THEN 0
            WHEN l.size IS NULL THEN 1
            ELSE 2
          END AS size_rank
        FROM listings l
        JOIN LATERAL (
          SELECT price, in_stock
          FROM price_history
          WHERE listing_id = l.id
          ORDER BY scraped_at DESC, id DESC
          LIMIT 1
        ) ph ON true
        WHERE l.product_id = :product_id
          AND l.is_active = true
        """
    )
    rows = (
        await db.execute(sql, {"product_id": str(product_id), "size": size})
    ).mappings().all()
    candidates = [dict(row) for row in rows if int(row["size_rank"]) < 2 and row["price"] is not None]
    if not candidates:
        return None
    best_rank = min(int(row["size_rank"]) for row in candidates)
    ranked = [row for row in candidates if int(row["size_rank"]) == best_rank]
    affordable = [row for row in ranked if Decimal(row["price"]) <= target_price]
    if not affordable:
        return None
    in_stock = [row for row in affordable if row["in_stock"]]
    pool = in_stock or affordable
    return min(pool, key=lambda row: Decimal(row["price"]))
