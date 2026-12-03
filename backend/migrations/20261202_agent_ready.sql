-- Corre Compara: migración 2 "agent-ready".
-- Aditiva e idempotente. No borra ni modifica filas existentes.
-- Se puede correr ahora mismo en el SQL Editor de Supabase: el backend actual no se afecta
-- (todas las columnas nuevas son nullable o tienen default).
-- Objetivo: guardar hoy los datos que no se pueden reconstruir después (precio total, vendedor,
-- condición, fuente, GTIN) y dejar listas las tuberías para alertas-como-mandato y compras.

-- 1) Identificador universal de producto (código de barras) ---------------------------------
ALTER TABLE products ADD COLUMN IF NOT EXISTS gtin text;
CREATE INDEX IF NOT EXISTS idx_products_gtin ON products (gtin) WHERE gtin IS NOT NULL;

ALTER TABLE listings ADD COLUMN IF NOT EXISTS gtin text;
ALTER TABLE listings ADD COLUMN IF NOT EXISTS currency text NOT NULL DEFAULT 'MXN';
ALTER TABLE listings ADD COLUMN IF NOT EXISTS seller text;
ALTER TABLE listings ADD COLUMN IF NOT EXISTS condition text NOT NULL DEFAULT 'new';
ALTER TABLE listings ADD COLUMN IF NOT EXISTS last_checked_at timestamptz;
CREATE INDEX IF NOT EXISTS idx_listings_gtin ON listings (gtin) WHERE gtin IS NOT NULL;

-- 2) Observaciones de precio: precio total, vendedor, condición y fuente -------------------
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS currency text NOT NULL DEFAULT 'MXN';
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS shipping_cost numeric(12, 2);
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS seller text;
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS condition text NOT NULL DEFAULT 'new';
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'manual';

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'listings_condition_check') THEN
    ALTER TABLE listings ADD CONSTRAINT listings_condition_check
      CHECK (condition IN ('new', 'used', 'refurbished'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'price_history_condition_check') THEN
    ALTER TABLE price_history ADD CONSTRAINT price_history_condition_check
      CHECK (condition IN ('new', 'used', 'refurbished'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'price_history_source_check') THEN
    ALTER TABLE price_history ADD CONSTRAINT price_history_source_check
      CHECK (source IN ('manual', 'csv', 'cron', 'api', 'scrape', 'feed', 'user'));
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'price_history_shipping_check') THEN
    ALTER TABLE price_history ADD CONSTRAINT price_history_shipping_check
      CHECK (shipping_cost IS NULL OR shipping_cost >= 0);
  END IF;
END $$;

-- 3) Alertas como mandato: hoy siempre 'notify'; la talla por fin queda guardada ----------
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS size text;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS action text NOT NULL DEFAULT 'notify';
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS expires_at timestamptz;
ALTER TABLE alerts ADD COLUMN IF NOT EXISTS authorized_at timestamptz;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'alerts_action_check') THEN
    ALTER TABLE alerts ADD CONSTRAINT alerts_action_check
      CHECK (action IN ('notify', 'buy_prompt', 'auto_buy'));
  END IF;
  -- Nunca puede existir una acción de compra sin autorización explícita registrada.
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'alerts_action_authorized_check') THEN
    ALTER TABLE alerts ADD CONSTRAINT alerts_action_authorized_check
      CHECK (action = 'notify' OR authorized_at IS NOT NULL);
  END IF;
END $$;

-- 4) Intentos de compra / conversiones (vacía hoy; sirve para afiliados y luego para agentes) --
CREATE TABLE IF NOT EXISTS purchase_attempts (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  alert_id uuid REFERENCES alerts(id) ON DELETE SET NULL,
  listing_id uuid REFERENCES listings(id) ON DELETE SET NULL,
  product_id uuid REFERENCES products(id) ON DELETE SET NULL,
  price numeric(12, 2),
  currency text NOT NULL DEFAULT 'MXN',
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'redirected', 'confirmed', 'failed', 'cancelled')),
  channel text NOT NULL DEFAULT 'affiliate_link'
    CHECK (channel IN ('affiliate_link', 'cart_link', 'agent_protocol', 'manual')),
  external_order_id text,
  idempotency_key text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS purchase_attempts_idempotency_key
  ON purchase_attempts (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_purchase_attempts_alert ON purchase_attempts (alert_id);
CREATE INDEX IF NOT EXISTS idx_purchase_attempts_created ON purchase_attempts (created_at DESC);

ALTER TABLE purchase_attempts ENABLE ROW LEVEL SECURITY;
