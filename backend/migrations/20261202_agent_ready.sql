-- Corre Compara: datos que no se pueden reconstruir y tubería para una compra futura.
-- Idempotente. Pégalo completo en el SQL Editor de Supabase (rol postgres),
-- después de 20261202_pilot.sql y antes de desplegar el backend que lee estas columnas.
-- No borra productos ni filas de precios. No guarda tarjetas ni credenciales de pago.
-- No crea tablas nuevas ni políticas RLS.
--
-- El archivo que iba adjunto a la tarea no llegó al entorno. Este SQL agrega
-- solo las columnas que el piloto tiene que persistir: envío, vendedor,
-- condición, origen, última revisión del listing, y en alertas la acción
-- (notify hoy; auto_buy reservado y sin ejecutar) más la fecha de vencimiento.

ALTER TABLE price_history ADD COLUMN IF NOT EXISTS shipping_cost numeric(12,2);
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS seller text;
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS condition text;
ALTER TABLE price_history ADD COLUMN IF NOT EXISTS source text;

UPDATE price_history SET condition = 'new' WHERE condition IS NULL;
ALTER TABLE price_history ALTER COLUMN condition SET DEFAULT 'new';
ALTER TABLE price_history ALTER COLUMN condition SET NOT NULL;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'price_history_shipping_cost_check'
  ) THEN
    ALTER TABLE price_history
      ADD CONSTRAINT price_history_shipping_cost_check
      CHECK (shipping_cost IS NULL OR shipping_cost >= 0);
  END IF;
END $$;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'price_history_source_check'
  ) THEN
    ALTER TABLE price_history
      ADD CONSTRAINT price_history_source_check
      CHECK (source IS NULL OR source IN ('csv', 'manual', 'cron'));
  END IF;
END $$;

ALTER TABLE listings ADD COLUMN IF NOT EXISTS last_checked_at timestamptz;

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS action text;
UPDATE alerts SET action = 'notify' WHERE action IS NULL;
ALTER TABLE alerts ALTER COLUMN action SET DEFAULT 'notify';
ALTER TABLE alerts ALTER COLUMN action SET NOT NULL;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'alerts_action_check'
  ) THEN
    ALTER TABLE alerts
      ADD CONSTRAINT alerts_action_check
      CHECK (action IN ('notify', 'auto_buy'));
  END IF;
END $$;

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS expires_at timestamptz;

COMMENT ON COLUMN price_history.shipping_cost IS
  'Costo de envío de esa observación, en la misma moneda que price. Nulo si no se conocía.';
COMMENT ON COLUMN price_history.seller IS
  'Vendedor de esa observación. No se puede reconstruir después.';
COMMENT ON COLUMN price_history.condition IS
  'Condición del artículo en esa observación. new si no se indicó otra.';
COMMENT ON COLUMN price_history.source IS
  'Quién escribió la observación: csv, manual o cron.';
COMMENT ON COLUMN listings.last_checked_at IS
  'Momento de la última observación de precio guardada para este listing.';
COMMENT ON COLUMN alerts.action IS
  'notify es lo único que el API público guarda. auto_buy queda reservado y hoy no se ejecuta. Nunca guardar tarjetas ni credenciales de pago.';
COMMENT ON COLUMN alerts.expires_at IS
  'Si ya pasó, el cron no evalúa ni envía la alerta.';
