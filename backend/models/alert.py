from datetime import datetime
from decimal import Decimal
from typing import Optional
from uuid import UUID

from pydantic import BaseModel


class Alert(BaseModel):
    id: UUID
    user_id: Optional[UUID] = None
    email: Optional[str] = None
    product_id: UUID
    target_price: Decimal
    size: Optional[str] = None
    active: bool = True
    status: str = "active"
    action: str = "notify"
    expires_at: Optional[datetime] = None
    triggered_at: Optional[datetime] = None
    created_at: datetime


class AlertCreate(BaseModel):
    product_id: UUID
    target_price: Decimal
    size: Optional[str] = None


class AlertResponse(Alert):
    pass

