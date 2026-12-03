from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.connection import get_db
from models.v1 import PriceOfferV1, PricePointV1, ProductDetailV1, ProductV1, StatusV1, VerdictV1
from services.ingest import public_status
from services.pricing import product_sizes, store_label
from services.rate_limit import client_ip_from, v1_by_ip
from services.verdict import offer_total, product_verdict


router = APIRouter(prefix="/v1", tags=["v1"])

_TOO_MANY = "Demasiadas consultas. Intenta de nuevo en un minuto."
_NOT_FOUND = "No encontramos ese producto."


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else None
    return client_ip_from(request.headers.get("x-forwarded-for"), peer)


async def limit_v1(request: Request) -> None:
    if not v1_by_ip.allow(_client_ip(request)):
        raise HTTPException(status_code=429, detail=_TOO_MANY)


async def _require_product(db: AsyncSession, product_id: UUID) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                """
                SELECT id, name, brand, model_code, category, subcategory, image_url, asin, amazon_url
                FROM products
                WHERE id = :id
                """
            ),
            {"id": str(product_id)},
        )
    ).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return dict(row)


@router.get(
    "/products",
    response_model=list[ProductV1],
    summary="Lista el catálogo",
    description="Productos públicos, ordenados por marca y nombre. No incluye precios.",
    dependencies=[Depends(limit_v1)],
)
async def list_products(db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                """
                SELECT id, name, brand, model_code, category, subcategory, image_url, asin
                FROM products
                ORDER BY brand, name
                """
            )
        )
    ).mappings().all()
    return [dict(row) for row in rows]


@router.get(
    "/products/{id}",
    response_model=ProductDetailV1,
    summary="Ficha de un producto",
    description="Identidad del producto y las tallas que tienen un listing activo.",
    dependencies=[Depends(limit_v1)],
    responses={404: {"description": "El producto no existe."}, 429: {"description": _TOO_MANY}},
)
async def get_product(id: UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    product = await _require_product(db, id)
    product["sizes"] = await product_sizes(db, id)
    return product


@router.get(
    "/products/{id}/prices",
    response_model=list[PriceOfferV1],
    summary="Precios vigentes",
    description=(
        "Última observación de cada listing activo. "
        "shipping_cost y seller son los de esa observación. "
        "total suma el envío; si el envío es nulo, suma 0."
    ),
    dependencies=[Depends(limit_v1)],
    responses={404: {"description": "El producto no existe."}, 429: {"description": _TOO_MANY}},
)
async def get_prices(id: UUID, db: AsyncSession = Depends(get_db)) -> list[dict[str, Any]]:
    await _require_product(db, id)
    rows = (
        await db.execute(
            text(
                """
                SELECT
                  l.id AS listing_id,
                  l.store,
                  l.size,
                  l.external_id,
                  ph.price,
                  ph.currency,
                  ph.shipping_cost,
                  ph.seller,
                  ph.condition,
                  ph.source,
                  ph.in_stock,
                  ph.scraped_at
                FROM listings l
                LEFT JOIN LATERAL (
                  SELECT price, currency, shipping_cost, seller, condition, source, in_stock, scraped_at
                  FROM price_history
                  WHERE listing_id = l.id
                  ORDER BY scraped_at DESC, id DESC
                  LIMIT 1
                ) ph ON true
                WHERE l.product_id = :product_id
                  AND l.is_active = true
                ORDER BY ph.price ASC NULLS LAST, l.store
                """
            ),
            {"product_id": str(id)},
        )
    ).mappings().all()
    offers = []
    for row in rows:
        item = dict(row)
        item["store_name"] = store_label(item.get("store"))
        item["currency"] = item.get("currency") or "MXN"
        item["total"] = offer_total(item.get("price"), item.get("shipping_cost"))
        item["in_stock"] = bool(item.get("in_stock")) if item.get("price") is not None else False
        offers.append(item)
    return offers


@router.get(
    "/products/{id}/history",
    response_model=list[PricePointV1],
    summary="Historial de precios",
    description="Cada observación dentro de la ventana, de la más antigua a la más nueva. Por defecto, 90 días.",
    dependencies=[Depends(limit_v1)],
    responses={404: {"description": "El producto no existe."}, 429: {"description": _TOO_MANY}},
)
async def get_history(
    id: UUID,
    days: int = Query(90, ge=1, le=365, description="Días hacia atrás. Entre 1 y 365."),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    await _require_product(db, id)
    rows = (
        await db.execute(
            text(
                """
                SELECT
                  ph.id,
                  ph.listing_id,
                  l.store,
                  l.size,
                  ph.price,
                  ph.currency,
                  ph.shipping_cost,
                  ph.seller,
                  ph.condition,
                  ph.source,
                  ph.in_stock,
                  ph.scraped_at
                FROM price_history ph
                LEFT JOIN listings l ON l.id = ph.listing_id
                WHERE COALESCE(l.product_id, ph.product_id) = :product_id
                  AND ph.scraped_at >= now() - make_interval(days => :days)
                  AND ph.price IS NOT NULL
                ORDER BY ph.scraped_at ASC, ph.id ASC
                """
            ),
            {"product_id": str(id), "days": days},
        )
    ).mappings().all()
    points = []
    for row in rows:
        item = dict(row)
        item["currency"] = item.get("currency") or "MXN"
        item["total"] = offer_total(item["price"], item.get("shipping_cost"))
        points.append(item)
    return points


@router.get(
    "/products/{id}/verdict",
    response_model=VerdictV1,
    summary="Veredicto del precio vigente",
    description=(
        "Con los últimos 90 días calcula el total vigente más bajo (precio + envío), "
        "el mínimo, la mediana y el máximo, y el percentil de ese total vigente. "
        "verdict es buen_precio si el percentil es 20 o menos, caro si es 80 o más, "
        "y precio_normal en el resto. confidence es insuficiente con menos de 5 observaciones, "
        "media de 5 a 14 y alta desde 15. Si la confianza es insuficiente, verdict es null "
        "y reason explica por qué."
    ),
    dependencies=[Depends(limit_v1)],
    responses={404: {"description": "El producto no existe."}, 429: {"description": _TOO_MANY}},
)
async def get_verdict(id: UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    await _require_product(db, id)
    return await product_verdict(db, id)


@router.get(
    "/status",
    response_model=StatusV1,
    summary="Estado de la ingesta",
    description=(
        "Agregados de las últimas cargas de precio. "
        "No incluye llaves, correos, notas ni el contenido de una fila."
    ),
    dependencies=[Depends(limit_v1)],
    responses={429: {"description": _TOO_MANY}},
)
async def get_status(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    return await public_status(db)
