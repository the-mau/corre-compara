 # Corre Compara

Monitor y comparador de precios de tenis de running para corredores en México (mezcla de Keepa + Trivago).

## Objetivo

- Búsqueda por modelo/marca (Nike, Adidas, ASICS, New Balance).
- Rastreo de precios en 5 tiendas: `Nike.com.mx`, `Adidas.com.mx`, `Liverpool.com.mx`, `Marti.com.mx` y `Mercado Libre MX`.
- Freemium:
  - Búsqueda gratis.
  - Alertas de precio sólo para usuarios premium.
- Ingreso principal vía afiliados (links con tracking a las tiendas).

## Stack

- Backend: Python 3.11 + FastAPI
- Scrapers: Python + Playwright (y Mercado Libre por API pública)
- DB: PostgreSQL (SQL estándar; compatible con Supabase)
- Task queue: Celery + Redis
- Frontend: Next.js 14 + TypeScript + Tailwind CSS
- Auth: Supabase Auth (JWT)

## Requisitos

- Docker / Docker Compose

## Variables de entorno

Duplica `.env.example` a `.env` y completa los valores necesarios.

## Levantar en local con Docker

1. Crear `.env` desde `.env.example`
2. Ejecutar:

```bash
docker compose up --build
```

Accesos:

- Frontend: http://localhost:3000
- Backend docs: http://localhost:8000/docs
- Health check: http://localhost:8000/health

## Estructura

- `backend/`: API, scrapers, modelo de datos, Celery tasks y esquema SQL.
- `frontend/`: App web con App Router y componentes de UI.
- `scripts/load_prices_csv.py`: carga precios (mismas reglas que `POST /admin/prices`).
- `backend/migrations/20261202_pilot.sql`: migración idempotente del piloto. Pégala en el SQL Editor de Supabase **antes** de desplegar esta versión. No borra productos.

## Piloto: alertas, clics y precios

Variables nuevas en `backend/.env.example`:

- `RESEND_API_KEY`, `ALERT_FROM_EMAIL`: correo de confirmación y de alerta (API de Resend, sin SDK).
- `ADMIN_API_KEY`: header `X-Admin-Key` de `/admin/prices`, `/admin/listings` y `/admin/cron/run`.
- `AFFILIATE_ENABLED` (default `false`) y `AMAZON_TAG` (default `correcompara-20`). El tag solo se agrega a links de Amazon, y solo si está en `true`.
- `PUBLIC_SITE_URL`: origen del sitio, usado en el enlace de baja del correo.

`POST /admin/listings` con `{"sync_amazon_products": true}` vuelve a crear listings `amazon_mx` a partir de `products.asin`. La migración ya lo hace una vez.

CSV:

```bash
python scripts/load_prices_csv.py precios.csv
```

Columnas: `store,external_id,size,price,in_stock`.

### Cron en Railway, cada 6 horas

El servicio web sigue siempre encendido. Crea **otro** servicio en el mismo proyecto, con el mismo repo, y ponle un cron schedule `0 */6 * * *`. El start command es un curl (la variable `ADMIN_API_KEY` va en ese servicio, no en el comando):

```bash
curl -fsS -X POST "https://TU-API.up.railway.app/admin/cron/run" -H "X-Admin-Key: $ADMIN_API_KEY"
```

Ese endpoint hace `SELECT 1` para mantener viva la base, revisa alertas activas y manda correo cuando el último precio del listing es menor o igual al objetivo. Si el correo falla, la alerta sigue activa para el siguiente ciclo. Si ya se avisó, no se vuelve a mandar.

