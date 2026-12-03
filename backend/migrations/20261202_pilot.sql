-- Corre Compara: piloto de listings, precios, alertas públicas, clics y solicitudes.
-- Idempotente. Pégalo completo en el SQL Editor de Supabase (rol postgres).
-- No borra filas de products. No crea políticas RLS: el backend entra como postgres y las salta.
-- Corre esto ANTES de desplegar el backend nuevo.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Columnas que ya existen en producción y faltan en un schema.sql viejo.
ALTER TABLE products ADD COLUMN IF NOT EXISTS asin varchar;
ALTER TABLE products ADD COLUMN IF NOT EXISTS subcategory varchar;
ALTER TABLE products ADD COLUMN IF NOT EXISTS amazon_url text;
ALTER TABLE products ADD COLUMN IF NOT EXISTS verified boolean DEFAULT true;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'products_asin_key') THEN
    ALTER TABLE products ADD CONSTRAINT products_asin_key UNIQUE (asin);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS listings (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  store text NOT NULL,
  url text NOT NULL,
  external_id text NOT NULL,
  size text,
  affiliate_url text,
  is_active boolean NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now()
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'listings_store_external_id_size_key'
  ) THEN
    ALTER TABLE listings
      ADD CONSTRAINT listings_store_external_id_size_key
      UNIQUE NULLS NOT DISTINCT (store, external_id, size);
  END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_listings_product_active
  ON listings (product_id)
  WHERE is_active;

ALTER TABLE listings ENABLE ROW LEVEL SECURITY;

-- price_history ya existe (product_id, store_id, ...). Se conserva cada fila
-- y se agrega listing_id. product_id y store_id pasan a nullable para que
-- las cargas nuevas no inventen una tienda del catálogo viejo.
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS listing_id uuid;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'price_history_listing_id_fkey'
  ) THEN
    ALTER TABLE price_history
      ADD CONSTRAINT price_history_listing_id_fkey
      FOREIGN KEY (listing_id) REFERENCES listings(id) ON DELETE CASCADE;
  END IF;
END $$;

ALTER TABLE price_history ALTER COLUMN product_id DROP NOT NULL;
ALTER TABLE price_history ALTER COLUMN store_id DROP NOT NULL;

DO $$
BEGIN
  IF EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'price_history'
      AND column_name = 'scraped_at'
      AND data_type = 'timestamp without time zone'
  ) THEN
    ALTER TABLE price_history
      ALTER COLUMN scraped_at TYPE timestamptz
      USING scraped_at AT TIME ZONE 'UTC';
  END IF;
END $$;

ALTER TABLE price_history ALTER COLUMN scraped_at SET DEFAULT now();

CREATE INDEX IF NOT EXISTS idx_price_history_listing_scraped
  ON price_history (listing_id, scraped_at DESC);

-- Filas viejas de price_history (si las hay) ganan un listing sin perder el precio.
DO $$
DECLARE
  r RECORD;
  v_store text;
  v_external text;
  v_url text;
  v_listing uuid;
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'price_history'
      AND column_name = 'store_id'
  ) THEN
    RETURN;
  END IF;

  FOR r IN
    SELECT ph.id, ph.product_id, ph.store_id, ph.url, s.name AS store_name, s.domain
    FROM price_history ph
    JOIN stores s ON s.id = ph.store_id
    WHERE ph.listing_id IS NULL
      AND ph.product_id IS NOT NULL
  LOOP
    v_store := CASE
      WHEN r.domain ILIKE '%amazon%' OR r.store_name ILIKE '%amazon%' THEN 'amazon_mx'
      WHEN r.domain ILIKE '%mercado%' OR r.store_name ILIKE '%mercado%' THEN 'mercadolibre'
      WHEN r.domain ILIKE '%liverpool%' THEN 'liverpool'
      WHEN r.domain ILIKE '%dportenis%' OR r.store_name ILIKE '%dportenis%' THEN 'dportenis'
      WHEN r.domain ILIKE '%decathlon%' THEN 'decathlon'
      WHEN r.domain ILIKE '%innvictus%' OR r.store_name ILIKE '%innova%' THEN 'innvictus'
      ELSE 'other'
    END;
    v_url := COALESCE(NULLIF(r.url, ''), 'https://' || r.domain);
    v_external := NULLIF(substring(v_url FROM '/dp/([A-Z0-9]{10})'), '');
    IF v_external IS NULL THEN
      v_external := r.product_id::text || ':' || r.store_id::text;
    END IF;

    SELECT id INTO v_listing
    FROM listings
    WHERE store = v_store
      AND external_id = v_external
      AND size IS NOT DISTINCT FROM NULL
    LIMIT 1;

    IF v_listing IS NULL THEN
      INSERT INTO listings (product_id, store, url, external_id, size, is_active)
      VALUES (r.product_id, v_store, v_url, v_external, NULL, true)
      RETURNING id INTO v_listing;
    END IF;

    UPDATE price_history SET listing_id = v_listing WHERE id = r.id AND listing_id IS NULL;
  END LOOP;
END $$;

-- Los ASIN actuales quedan como listings amazon_mx. La URL guardada no lleva tag;
-- /go lo agrega solo si AFFILIATE_ENABLED=true.
INSERT INTO listings (product_id, store, url, external_id, is_active)
SELECT
  p.id,
  'amazon_mx',
  CASE
    WHEN NULLIF(split_part(COALESCE(p.amazon_url, ''), '?', 1), '') IS NOT NULL
      THEN split_part(p.amazon_url, '?', 1)
    ELSE 'https://www.amazon.com.mx/dp/' || btrim(p.asin)
  END,
  btrim(p.asin),
  true
FROM products p
WHERE p.asin IS NOT NULL
  AND btrim(p.asin) <> ''
ON CONFLICT ON CONSTRAINT listings_store_external_id_size_key DO NOTHING;

-- Alertas: se conservan user_id / active para las rutas con login.
-- Las públicas usan email + status y no requieren usuario.
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS email text;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS status text;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS unsubscribe_token uuid DEFAULT gen_random_uuid();
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS last_notified_at timestamptz;

ALTER TABLE alerts ALTER COLUMN user_id DROP NOT NULL;

UPDATE alerts
SET status = CASE
  WHEN triggered_at IS NOT NULL THEN 'triggered'
  WHEN active IS FALSE THEN 'unsubscribed'
  ELSE 'active'
END
WHERE status IS NULL
   OR status NOT IN ('active', 'triggered', 'unsubscribed');

ALTER TABLE alerts ALTER COLUMN status SET DEFAULT 'active';
ALTER TABLE alerts ALTER COLUMN status SET NOT NULL;

UPDATE alerts
SET unsubscribe_token = gen_random_uuid()
WHERE unsubscribe_token IS NULL;

ALTER TABLE alerts ALTER COLUMN unsubscribe_token SET NOT NULL;
ALTER TABLE alerts ALTER COLUMN unsubscribe_token SET DEFAULT gen_random_uuid();

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'alerts_status_check') THEN
    ALTER TABLE alerts
      ADD CONSTRAINT alerts_status_check
      CHECK (status IN ('active', 'triggered', 'unsubscribed'));
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS alerts_unsubscribe_token_key
  ON alerts (unsubscribe_token);

CREATE INDEX IF NOT EXISTS idx_alerts_active_email
  ON alerts (lower(email))
  WHERE status = 'active';

CREATE TABLE IF NOT EXISTS clicks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  listing_id uuid NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  product_id uuid NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  session_id text,
  price_at_click numeric(12, 2),
  store text,
  user_agent text,
  referrer text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_clicks_listing_created
  ON clicks (listing_id, created_at DESC);

ALTER TABLE clicks ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS product_requests (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  email text NOT NULL,
  texto text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_product_requests_created
  ON product_requests (created_at DESC);

ALTER TABLE product_requests ENABLE ROW LEVEL SECURITY;
