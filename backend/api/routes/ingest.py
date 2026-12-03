from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies import require_ingest
from db.connection import get_db
from services.ingest import ingest_prices

router = APIRouter(prefix="/ingest", tags=["ingest"])


class IngestBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    collector: str = Field(min_length=1, max_length=80)
    run_id: str = Field(min_length=1, max_length=80)
    observations: list[dict[str, Any]] = Field(max_length=200)


class IngestDetail(BaseModel):
    external_id: str | None = None
    status: str
    reason: str | None = None


class IngestResult(BaseModel):
    accepted: int
    quarantined: int
    rejected: int
    details: list[IngestDetail]


@router.post("/prices", response_model=IngestResult)
async def post_prices(
    body: IngestBody,
    _: None = Depends(require_ingest),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await ingest_prices(
        db,
        collector=body.collector.strip(),
        run_id=body.run_id.strip(),
        observations=body.observations,
    )
