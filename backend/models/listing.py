from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel


class Listing(BaseModel):
    id: UUID
    product_id: UUID
    store: str
    url: str
    external_id: str
    size: Optional[str] = None
    affiliate_url: Optional[str] = None
    is_active: bool = True
    last_checked_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
