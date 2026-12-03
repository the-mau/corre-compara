-- Corre Compara: migración 4. Canal de ingesta y cuarentena de precios.
-- Aditiva e idempotente. No borra precios ni productos.
-- Revísala y córrela en el SQL Editor de Supabase antes de desplegar este backend.
-- Las tablas nuevas tienen RLS y ninguna política: solo entra el rol postgres del backend.
-- No guarda llaves, correos ni credenciales.

ALTER TABLE price_history ADD COLUMN IF NOT EXISTS notes text;

ALTER TABLE price_history DROP CONSTRAINT IF EXISTS price_history_source_check;
ALTER TABLE price_history ADD CONSTRAINT price_history_source_check
  CHECK (source IN ('manual', 'csv', 'cron', 'api', 'scrape', 'feed', 'user', 'ingest'));

CREATE TABLE IF NOT EXISTS price_quarantine (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  collector text NOT NULL,
  run_id text NOT NULL,
  listing_id uuid REFERENCES listings(id) ON DELETE SET NULL,
  payload jsonb NOT NULL,
  reason text NOT NULL,
  status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'approved', 'rejected', 'promoted')),
  created_at timestamptz NOT NULL DEFAULT now(),
  reviewed_at timestamptz
);

-- Una fila promovida por coincidencia no vuelve a quedar pending.
ALTER TABLE price_quarantine DROP CONSTRAINT IF EXISTS price_quarantine_status_check;
ALTER TABLE price_quarantine ADD CONSTRAINT price_quarantine_status_check
  CHECK (status IN ('pending', 'approved', 'rejected', 'promoted'));

CREATE INDEX IF NOT EXISTS idx_price_quarantine_pending
  ON price_quarantine (created_at)
  WHERE status = 'pending';

CREATE TABLE IF NOT EXISTS ingest_runs (
  collector text NOT NULL,
  run_id text NOT NULL,
  accepted integer NOT NULL DEFAULT 0,
  quarantined integer NOT NULL DEFAULT 0,
  rejected integer NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (collector, run_id)
);

-- price_history.id en producción es uuid y es la llave primaria.
-- price_history_id queda uuid para poder referenciar esa columna.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'price_history'
      AND column_name = 'id'
      AND udt_name = 'uuid'
  ) THEN
    RAISE EXCEPTION 'price_history.id tiene que ser uuid';
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS ingest_observations (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id text NOT NULL,
  listing_id uuid NOT NULL REFERENCES listings(id) ON DELETE CASCADE,
  collector text NOT NULL,
  status text NOT NULL CHECK (status IN ('accepted', 'quarantined', 'out_of_stock', 'promoted')),
  quarantine_id uuid REFERENCES price_quarantine(id) ON DELETE SET NULL,
  price_history_id uuid REFERENCES price_history(id) ON DELETE SET NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE ingest_observations DROP CONSTRAINT IF EXISTS ingest_observations_status_check;
ALTER TABLE ingest_observations ADD CONSTRAINT ingest_observations_status_check
  CHECK (status IN ('accepted', 'quarantined', 'out_of_stock', 'promoted'));

-- La pareja es por recolector: dos recolectores pueden usar el mismo run_id.
ALTER TABLE ingest_observations
  DROP CONSTRAINT IF EXISTS ingest_observations_run_id_listing_id_key;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conname = 'ingest_observations_collector_run_id_listing_id_key'
  ) THEN
    ALTER TABLE ingest_observations
      ADD CONSTRAINT ingest_observations_collector_run_id_listing_id_key
      UNIQUE (collector, run_id, listing_id);
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS ingest_watch_notices (
  condition text PRIMARY KEY
    CHECK (condition IN (
      'no_ingest_36h',
      'quarantine_aged_24h',
      'run_failure_30pct',
      'listings_stale_30pct'
    )),
  last_sent_at timestamptz NOT NULL
);

ALTER TABLE price_quarantine ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingest_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingest_observations ENABLE ROW LEVEL SECURITY;
ALTER TABLE ingest_watch_notices ENABLE ROW LEVEL SECURITY;

COMMENT ON TABLE price_quarantine IS
  'Precios dudosos. pending no entra a price_history. promoted ya coincidió con otra corrida y el precio quedó una sola vez.';
COMMENT ON COLUMN price_history.notes IS
  'Nota del recolector, texto plano. No se interpreta ni se muestra como HTML.';
COMMENT ON TABLE ingest_watch_notices IS
  'Último correo de vigilancia por condición, para no repetirlo en 24 horas.';
