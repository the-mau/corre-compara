import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routes.admin import router as admin_router
from api.routes.alerts import router as alerts_router
from api.routes.go import router as go_router
from api.routes.ingest import router as ingest_router
from api.routes.products import router as products_router
from api.routes.prices import router as prices_router
from api.routes.requests import router as requests_router
from api.routes.users import router as users_router
from api.routes.v1 import router as v1_router


def _parse_origins(value: str) -> list[str]:
    value = (value or "").strip()
    if not value:
        return ["http://localhost:3000"]
    return [v.strip() for v in value.split(",") if v.strip()]


app = FastAPI(
    title="Corre Compara API",
    version="0.1.0",
    openapi_tags=[
        {
            "name": "v1",
            "description": (
                "Lectura pública y estable para agentes. "
                "No incluye administración, alertas ni clics. "
                "Máximo 60 solicitudes por minuto por IP."
            ),
        }
    ],
)

origins = _parse_origins(os.getenv("CORS_ORIGINS", "http://localhost:3000"))
production_domain = os.getenv("PRODUCTION_DOMAIN")
if production_domain:
    # Soporte simple: si el dominio es `https://...` lo agregamos como origin.
    origins = list({*origins, production_domain})

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(products_router)
app.include_router(v1_router)
app.include_router(prices_router)
app.include_router(alerts_router)
app.include_router(users_router)
app.include_router(go_router)
app.include_router(ingest_router)
app.include_router(admin_router)
app.include_router(requests_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}

