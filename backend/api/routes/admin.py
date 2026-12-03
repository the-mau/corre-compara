from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import require_admin
from db.connection import get_db
from services.alerts_job import evaluate_alerts
from services.pricing import insert_price_batch, sync_amazon_listings, upsert_listings

router = APIRouter(prefix="/admin", tags=["admin"])


class PriceIn(BaseModel):
    listing_id: UUID | None = None
    store: str | None = None
    external_id: str | None = None
    size: str | None = None
    price: Decimal
    in_stock: bool = True


class ListingIn(BaseModel):
    product_id: UUID
    store: str = Field(min_length=1, max_length=40)
    url: str = Field(min_length=1)
    external_id: str = Field(min_length=1, max_length=80)
    size: str | None = None
    affiliate_url: str | None = None
    is_active: bool = True


@router.post("/prices")
async def load_prices(
    body: list[PriceIn],
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not body:
        raise HTTPException(status_code=400, detail="La lista de precios está vacía")
    result = await insert_price_batch(db, [item.model_dump() for item in body])
    await db.commit()
    return result


@router.post("/listings")
async def load_listings(
    request: Request,
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    payload = await request.json()
    sync = False
    raw_items: list[Any]
    if isinstance(payload, list):
        raw_items = payload
    elif isinstance(payload, dict):
        sync = bool(payload.get("sync_amazon_products"))
        raw_items = payload.get("items") or payload.get("listings") or []
        if not isinstance(raw_items, list):
            raise HTTPException(status_code=400, detail="items debe ser una lista")
    else:
        raise HTTPException(status_code=400, detail="Se espera una lista de listings")

    if not raw_items and not sync:
        raise HTTPException(status_code=400, detail="No hay listings para cargar")

    items: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_items, start=1):
        try:
            items.append(ListingIn.model_validate(raw).model_dump())
        except Exception as exc:
            errors.append({"row": index, "error": str(exc)})

    result = await upsert_listings(db, items) if items else {"upserted": 0, "errors": []}
    result["errors"] = errors + result["errors"]
    synced = await sync_amazon_listings(db) if sync else 0
    await db.commit()
    result["synced_from_products"] = synced
    return result


@router.post("/cron/run")
async def run_cron(
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await evaluate_alerts(db)
