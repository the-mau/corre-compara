-- Corre Compara: migración 3. Doble opt-in de alertas públicas.
-- Aditiva e idempotente. No borra filas. No la corras en producción desde el backend:
-- pégala en el SQL Editor de Supabase cuando toque desplegar este cambio.
-- El backend entra como postgres y salta el RLS. No hay políticas: nadie más lee estas filas.

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS confirm_token uuid DEFAULT gen_random_uuid();
UPDATE alerts SET confirm_token = gen_random_uuid() WHERE confirm_token IS NULL;
ALTER TABLE alerts ALTER COLUMN confirm_token SET DEFAULT gen_random_uuid();
ALTER TABLE alerts ALTER COLUMN confirm_token SET NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS alerts_confirm_token_key ON alerts (confirm_token);

ALTER TABLE alerts ADD COLUMN IF NOT EXISTS confirmed_at timestamptz;

ALTER TABLE alerts DROP CONSTRAINT IF EXISTS alerts_status_check;
ALTER TABLE alerts ADD CONSTRAINT alerts_status_check
  CHECK (status IN ('pending', 'active', 'triggered', 'unsubscribed', 'expired'));

CREATE TABLE IF NOT EXISTS confirmed_emails (
  email text PRIMARY KEY,
  confirmed_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE confirmed_emails ENABLE ROW LEVEL SECURITY;

COMMENT ON TABLE confirmed_emails IS
  'Direcciones que ya confirmaron una alerta. Si el correo está aquí, la siguiente alerta nace activa.';
COMMENT ON COLUMN alerts.confirm_token IS
  'Token del enlace de confirmación. Distinto de unsubscribe_token. El GET no confirma.';
COMMENT ON COLUMN alerts.confirmed_at IS
  'Momento en que esta alerta pasó a activa. Nulo mientras sigue pending.';
