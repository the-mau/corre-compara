from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from db.connection import get_db
from services.pricing import latest_prices, price_history_points, product_sizes


router = APIRouter(tags=["products"])


@router.get("/products")
async def list_products(
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    sql = text(
        """
        SELECT id, name, brand, model_code, category, image_url, created_at
        FROM products
        ORDER BY brand, name
        """
    )
    rows = (await db.execute(sql)).mappings().all()
    return [dict(r) for r in rows]


@router.get("/products/search")
async def search_products(
    q: str = Query(..., min_length=1),
    brand: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"

    sql = text(
        """
        SELECT
          id, name, brand, model_code, category, image_url, asin, created_at
        FROM products
        WHERE (
          name ILIKE :pattern ESCAPE '\\' OR model_code ILIKE :pattern ESCAPE '\\'
          OR brand ILIKE :pattern ESCAPE '\\' OR COALESCE(asin, '') ILIKE :pattern ESCAPE '\\'
          OR COALESCE(amazon_url, '') ILIKE :pattern ESCAPE '\\'
        )
          AND (CAST(:brand AS text) IS NULL OR brand = CAST(:brand AS text))
        ORDER BY created_at DESC
        LIMIT 20
        """
    )

    rows = (await db.execute(sql, {"pattern": pattern, "brand": brand})).mappings().all()
    return [dict(r) for r in rows]


@router.get("/products/{id}")
async def get_product(
    id: UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sql = text(
        """
        SELECT id, name, brand, model_code, category, subcategory, image_url, asin, amazon_url, created_at
        FROM products
        WHERE id = :id
        """
    )
    row = (await db.execute(sql, {"id": str(id)})).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Product not found")
    payload = dict(row)
    payload["sizes"] = await product_sizes(db, id)
    return payload


@router.get("/products/{id}/prices")
async def get_product_prices(
    id: UUID,
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Último precio por listing y mínimo histórico."""
    return await latest_prices(db, id)


@router.get("/products/{id}/history")
async def get_product_history(
    id: UUID,
    days: int = Query(30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    """Historial de precios dentro de los últimos `days` días."""
    return await price_history_points(db, id, days)

