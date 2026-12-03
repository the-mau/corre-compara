import json
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import require_admin
from db.connection import get_db
from services.alerts_job import evaluate_alerts
from services.ingest import approve_quarantine, list_quarantine, reject_quarantine
from services.ingest_watch import review_ingest
from services.pricing import insert_price_batch, sync_amazon_listings, upsert_listings

router = APIRouter(prefix="/admin", tags=["admin"])


class PriceIn(BaseModel):
    listing_id: UUID | None = None
    store: str | None = None
    external_id: str | None = None
    size: str | None = None
    price: Decimal
    in_stock: bool = True
    currency: str = "MXN"
    shipping_cost: Decimal | None = None
    seller: str | None = None
    condition: str = "new"
    source: str | None = None

    @field_validator("currency")
    @classmethod
    def currency_code(cls, value: str) -> str:
        code = (value or "MXN").strip().upper()
        if len(code) != 3 or not code.isalpha():
            raise ValueError("currency debe ser un código de 3 letras")
        return code

    @field_validator("shipping_cost")
    @classmethod
    def shipping_non_negative(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value < 0:
            raise ValueError("shipping_cost no puede ser negativo")
        return value

    @field_validator("condition")
    @classmethod
    def condition_value(cls, value: str) -> str:
        cleaned = (value or "new").strip().lower()
        return cleaned or "new"

    @field_validator("seller")
    @classmethod
    def seller_value(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("source")
    @classmethod
    def source_value(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().lower()
        if cleaned not in {"csv", "manual", "cron"}:
            raise ValueError("source debe ser csv, manual o cron")
        return cleaned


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
    result = await insert_price_batch(db, [item.model_dump() for item in body], source="manual")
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


def _quarantine_row(row: dict[str, Any]) -> dict[str, Any]:
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    return {
        "id": str(row["id"]),
        "collector": row["collector"],
        "run_id": row["run_id"],
        "listing_id": None if row["listing_id"] is None else str(row["listing_id"]),
        "payload": payload,
        "reason": row["reason"],
        "status": row["status"],
        "created_at": row["created_at"],
        "reviewed_at": row["reviewed_at"],
    }


@router.get("/quarantine")
async def get_quarantine(
    status: str = "pending",
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    if status not in {"pending", "approved", "rejected", "promoted"}:
        raise HTTPException(status_code=400, detail="status debe ser pending, approved, rejected o promoted")
    rows = await list_quarantine(db, status=status)
    return [_quarantine_row(row) for row in rows]


@router.post("/quarantine/{quarantine_id}/approve")
async def approve_quarantine_row(
    quarantine_id: UUID,
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await approve_quarantine(db, str(quarantine_id))
    error = result.get("error")
    if error == "not_found":
        raise HTTPException(status_code=404, detail="No está en cuarentena")
    if error == "not_pending":
        raise HTTPException(status_code=409, detail="Esa fila ya se revisó")
    if error == "no_price":
        raise HTTPException(status_code=400, detail="Esa fila no tiene precio")
    return result


@router.post("/quarantine/{quarantine_id}/reject")
async def reject_quarantine_row(
    quarantine_id: UUID,
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await reject_quarantine(db, str(quarantine_id))
    error = result.get("error")
    if error == "not_found":
        raise HTTPException(status_code=404, detail="No está en cuarentena")
    if error == "not_pending":
        raise HTTPException(status_code=409, detail="Esa fila ya se revisó")
    return result


@router.post("/cron/run")
async def run_cron(
    _: None = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    alerts = await evaluate_alerts(db)
    alerts["watch"] = await review_ingest(db)
    return alerts
