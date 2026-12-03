from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ProductV1(BaseModel):
    """Producto del catálogo público. Esta forma no incluye alertas, clics ni admin."""

    id: UUID
    name: str
    brand: str
    model_code: str
    category: str
    subcategory: str | None = None
    image_url: str | None = None
    asin: str | None = None


class ProductDetailV1(ProductV1):
    sizes: list[str] = Field(default_factory=list, description="Tallas con listing activo.")


class PriceOfferV1(BaseModel):
    """Precio vigente de un listing. total es precio más envío; un envío nulo cuenta como 0."""

    listing_id: UUID | None = None
    store: str | None = None
    store_name: str | None = None
    size: str | None = None
    external_id: str | None = None
    price: Decimal | None = None
    currency: str = "MXN"
    shipping_cost: Decimal | None = None
    total: Decimal | None = None
    seller: str | None = None
    condition: str | None = None
    source: str | None = None
    in_stock: bool = False
    scraped_at: datetime | None = None


class PricePointV1(BaseModel):
    """Una observación de precio, no un agregado diario."""

    id: UUID
    listing_id: UUID | None = None
    store: str | None = None
    size: str | None = None
    price: Decimal
    currency: str = "MXN"
    shipping_cost: Decimal | None = None
    total: Decimal
    seller: str | None = None
    condition: str | None = None
    source: str | None = None
    in_stock: bool = False
    scraped_at: datetime


class VerdictV1(BaseModel):
    """Comparación del total vigente contra los totales de los últimos 90 días.

    El total es precio + envío (envío nulo = 0). El vigente es el total más bajo
    entre los listings activos. El percentil usa el rango medio: los totales
    iguales al vigente cuentan a la mitad, así que precios idénticos caen en 50.
    buen_precio si el percentil es 20 o menos, caro si es 80 o más, y
    precio_normal en medio. Con menos de 5 observaciones el veredicto es null.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "product_id": "11111111-1111-4111-8111-111111111111",
                    "window_days": 90,
                    "currency": "MXN",
                    "current_listing_id": "22222222-2222-4222-8222-222222222222",
                    "current_price": "1499.00",
                    "current_shipping": "99.00",
                    "current_total": "1598.00",
                    "minimum": "1400.00",
                    "median": "1700.00",
                    "maximum": "2100.00",
                    "percentile": "18.0",
                    "verdict": "buen_precio",
                    "confidence": "alta",
                    "observations": 20,
                    "reason": None,
                }
            ]
        }
    )

    product_id: UUID
    window_days: int = Field(90, description="Días de historial usados. Siempre 90.")
    currency: str = "MXN"
    current_listing_id: UUID | None = None
    current_price: Decimal | None = None
    current_shipping: Decimal | None = Field(
        default=None,
        description="Envío del listing vigente. Nulo si esa observación no lo traía.",
    )
    current_total: Decimal | None = Field(
        default=None,
        description="Menor total vigente: precio + envío de cada listing, y de esos el más bajo.",
    )
    minimum: Decimal | None = None
    median: Decimal | None = None
    maximum: Decimal | None = None
    percentile: Decimal | None = Field(
        default=None,
        description="Percentil del total vigente dentro de los totales de la ventana. Nulo si no hay veredicto.",
    )
    verdict: Literal["buen_precio", "precio_normal", "caro"] | None = None
    confidence: Literal["insuficiente", "media", "alta"]
    observations: int = Field(description="Observaciones con precio en la ventana de 90 días.")
    reason: str | None = Field(
        default=None,
        description="Por qué no hay veredicto. Nulo cuando verdict tiene valor.",
    )


class CollectorRunV1(BaseModel):
    """Totales de la última corrida de un recolector. Sin payloads ni identificadores de filas."""

    name: str
    last_run_at: datetime
    accepted: int
    quarantined: int
    rejected: int


class StatusV1(BaseModel):
    """Agregados públicos de la ingesta. No incluye llaves, correos ni precios individuales."""

    last_ingest_at: datetime | None = None
    ingested_24h: int
    quarantined_pending: int
    listings_total: int
    listings_with_price_24h: int
    listings_stale_48h: int = Field(
        description="Listings activos con historial cuya última observación tiene más de 48 horas.",
    )
    listings_never_priced: int = Field(
        description="Listings activos que no tienen ninguna fila en price_history. No disparan alerta.",
    )
    collectors: list[CollectorRunV1] = Field(default_factory=list)
