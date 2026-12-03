import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from db.connection import get_db
from services.affiliate import build_destination
from services.pricing import insert_click, listing_for_redirect

logger = logging.getLogger(__name__)

router = APIRouter(tags=["go"])


@router.get("/go/{listing_id}")
async def go_to_store(
    listing_id: UUID,
    request: Request,
    sid: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    listing = await listing_for_redirect(db, listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")

    destination = build_destination(
        store=listing["store"],
        url=listing["url"] or "",
        affiliate_url=listing["affiliate_url"],
    )
    if not destination:
        raise HTTPException(status_code=404, detail="Listing not found")

    try:
        async with db.begin_nested():
            await insert_click(
                db,
                listing_id=listing["id"],
                product_id=listing["product_id"],
                session_id=sid,
                price_at_click=listing["latest_price"],
                store=listing["store"],
                user_agent=request.headers.get("user-agent"),
                referrer=request.headers.get("referer"),
            )
        await db.commit()
    except Exception:
        logger.exception("No se pudo registrar el click listing_id=%s", listing_id)
        await db.rollback()

    return RedirectResponse(
        url=destination,
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )
