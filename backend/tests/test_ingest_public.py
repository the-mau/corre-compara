"""Promoción sin duplicar, dos recolectores con el mismo run_id, y /v1 sin amazon_url.

Usa DATABASE_URL del entorno. No trae llaves ni la URL de la base.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

API = "http://127.0.0.1:8098"
RESEND = "http://127.0.0.1:8767"
INGEST = "ingest-test-key"
ADMIN = "admin-test-key"
PRODUCT = "bcbcbcbc-bcbc-4cbc-8cbc-bcbcbcbcbcbc"
TAGGED = "https://www.amazon.com.mx/dp/B0TAGTEST?tag=correcompara-20"
emails: list[dict] = []


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get("content-length", "0"))
        emails.append(json.loads(self.rfile.read(length).decode()))
        body = b'{"id":"email_test"}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def sql(statement: str) -> str:
    if not os.environ.get("DATABASE_URL", "").startswith("postgresql"):
        raise SystemExit("Define DATABASE_URL")
    if not os.environ.get("PGPASSWORD"):
        raise SystemExit("Define PGPASSWORD")
    result = subprocess.run(
        ["psql", "-h", "127.0.0.1", "-U", "pilot", "-d", "corre_pilot", "-At", "-c", statement],
        check=True,
        capture_output=True,
        text=True,
        env=os.environ.copy(),
    )
    return result.stdout.strip()


def post_ingest(body):
    return httpx.post(
        f"{API}/ingest/prices",
        json=body,
        headers={"X-Ingest-Key": INGEST},
        timeout=30,
    )


def observation(external_id: str, price: int) -> dict:
    return {
        "store": "amazon_mx",
        "external_id": external_id,
        "price": price,
        "in_stock": True,
        "condition": "new",
        "currency": "MXN",
    }


def main() -> None:
    if "DATABASE_URL" not in os.environ:
        raise SystemExit("Define DATABASE_URL")
    server = ThreadingHTTPServer(("127.0.0.1", 8767), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = os.environ.copy()
    env.update(
        {
            "INGEST_API_KEY": INGEST,
            "ADMIN_API_KEY": ADMIN,
            "ADMIN_ALERT_EMAIL": "vigilancia@example.com",
            "RESEND_API_KEY": "test",
            "ALERT_FROM_EMAIL": "alertas@example.com",
            "RESEND_API_URL": RESEND,
        }
    )
    api = subprocess.Popen(
        [os.environ.get("PYTHON", "python3"), "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8098"],
        cwd=os.path.join(os.path.dirname(__file__), ".."),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(("ok  " if ok else "FALLO  ") + name + (f"  {detail}" if detail else ""))
        if not ok:
            failures.append(name)

    try:
        for _ in range(50):
            try:
                if httpx.get(f"{API}/health", timeout=0.5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.2)
        else:
            raise SystemExit("el API no arrancó")

        sql(
            f"""
            DELETE FROM products WHERE id = '{PRODUCT}';
            DELETE FROM price_quarantine WHERE run_id IN ('run-origen', 'run-confirma', 'run-compartido');
            INSERT INTO products (id, name, brand, model_code, category, amazon_url)
            VALUES (
              '{PRODUCT}', 'Tenis Público', 'Prueba', 'PUB-1', 'tenis',
              '{TAGGED}'
            );
            INSERT INTO listings (product_id, store, url, external_id, is_active)
            VALUES
              ('{PRODUCT}', 'amazon_mx', 'https://www.amazon.com.mx/dp/B0PUB1', 'B0PUB1', true),
              ('{PRODUCT}', 'amazon_mx', 'https://www.amazon.com.mx/dp/B0PUB2', 'B0PUB2', true);
            """
        )
        listing = sql("SELECT id FROM listings WHERE external_id = 'B0PUB1'")
        listing_b = sql("SELECT id FROM listings WHERE external_id = 'B0PUB2'")
        sql(
            f"""
            INSERT INTO price_history (listing_id, product_id, price, in_stock, currency, condition, source)
            SELECT '{listing}', '{PRODUCT}', 1000, true, 'MXN', 'new', 'manual'
            FROM generate_series(1, 15);
            INSERT INTO price_history (listing_id, product_id, price, in_stock, currency, condition, source)
            VALUES ('{listing_b}', '{PRODUCT}', 1000, true, 'MXN', 'new', 'manual');
            """
        )

        first = post_ingest(
            {"collector": "recolector-a", "run_id": "run-origen", "observations": [observation("B0PUB1", 1600)]}
        )
        second = post_ingest(
            {"collector": "recolector-a", "run_id": "run-confirma", "observations": [observation("B0PUB1", 1616)]}
        )
        check("la segunda corrida se acepta", second.status_code == 200 and second.json()["details"][0]["status"] == "accepted", second.text)
        prices = sql(
            f"SELECT count(*) FROM price_history WHERE listing_id = '{listing}' AND price BETWEEN 1600 AND 1616"
        )
        linked = sql(
            f"""
            SELECT count(DISTINCT price_history_id)
            FROM ingest_observations
            WHERE listing_id = '{listing}'
              AND run_id IN ('run-origen', 'run-confirma')
              AND price_history_id IS NOT NULL
            """
        )
        original = sql(
            """
            SELECT q.status || '|' || COALESCE(q.reason, '') || '|' || (q.reviewed_at IS NOT NULL)
                   || '|' || io.status
            FROM price_quarantine q
            JOIN ingest_observations io ON io.quarantine_id = q.id
            WHERE q.run_id = 'run-origen' AND q.collector = 'recolector-a'
            """
        )
        counters = sql(
            """
            SELECT accepted || '|' || quarantined
            FROM ingest_runs
            WHERE collector = 'recolector-a' AND run_id = 'run-origen'
            """
        )
        check("hay un solo precio en el historial", prices == "1" and linked == "1", f"precios={prices} ids={linked}")
        check(
            "la original queda promovida en cuarentena y en la observación",
            original.startswith("promoted|") and "coincidencia" in original and "|true|promoted" in original,
            original,
        )
        check("la corrida original ya no cuenta como cuarentena", counters == "1|0", counters)
        quarantine_id = sql("SELECT id FROM price_quarantine WHERE run_id = 'run-origen' AND collector = 'recolector-a'")
        again = httpx.post(
            f"{API}/admin/quarantine/{quarantine_id}/approve",
            headers={"X-Admin-Key": ADMIN},
            timeout=15,
        )
        check(
            "aprobar la fila promovida no inserta otro precio",
            again.status_code == 409
            and sql(f"SELECT count(*) FROM price_history WHERE listing_id = '{listing}' AND price BETWEEN 1600 AND 1616") == "1",
            again.text,
        )

        sql(
            """
            UPDATE price_quarantine SET status = 'promoted', reviewed_at = now() WHERE status = 'pending';
            UPDATE ingest_runs SET updated_at = now() - interval '3 days';
            UPDATE ingest_runs
            SET updated_at = now()
            WHERE collector = 'recolector-a' AND run_id = 'run-origen';
            DELETE FROM ingest_watch_notices
            WHERE condition IN ('quarantine_aged_24h', 'run_failure_30pct');
            """
        )
        cron = httpx.post(f"{API}/admin/cron/run", headers={"X-Admin-Key": ADMIN}, timeout=60)
        sent = cron.json().get("watch", {}).get("sent", [])
        check(
            "lo promovido no es pendiente ni falsa alarma",
            cron.status_code == 200
            and "quarantine_aged_24h" not in sent
            and "run_failure_30pct" not in sent,
            cron.text[:400],
        )

        one = post_ingest(
            {"collector": "recolector-a", "run_id": "run-compartido", "observations": [observation("B0PUB2", 1000)]}
        )
        two = post_ingest(
            {"collector": "recolector-b", "run_id": "run-compartido", "observations": [observation("B0PUB2", 1000)]}
        )
        repeat = post_ingest(
            {"collector": "recolector-a", "run_id": "run-compartido", "observations": [observation("B0PUB2", 1000)]}
        )
        collectors = sql(
            f"""
            SELECT count(DISTINCT collector)
            FROM ingest_observations
            WHERE listing_id = '{listing_b}' AND run_id = 'run-compartido'
            """
        )
        check(
            "dos recolectores reusan el mismo run_id",
            one.status_code == 200
            and two.json()["details"][0]["status"] == "accepted"
            and collectors == "2",
            f"{one.text} {two.text} collectors={collectors}",
        )
        check("el mismo recolector no se duplica", repeat.json()["details"][0]["status"] == "duplicate", repeat.text)

        public = httpx.get(f"{API}/v1/products/{PRODUCT}", timeout=15)
        site = httpx.get(f"{API}/products/{PRODUCT}", timeout=15)
        prices_body = httpx.get(f"{API}/products/{PRODUCT}/prices", timeout=15).text
        v1_prices = httpx.get(f"{API}/v1/products/{PRODUCT}/prices", timeout=15).text
        blob = public.text + site.text + prices_body + v1_prices
        check("la ficha pública no trae amazon_url", public.status_code == 200 and "amazon_url" not in public.json())
        check(
            "ninguna respuesta pública trae el enlace con tag",
            "amazon_url" not in site.text and TAGGED not in blob and "tag=" not in blob,
            site.text[:240],
        )
    finally:
        api.terminate()
        try:
            output, _ = api.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            api.kill()
            output, _ = api.communicate(timeout=5)
        server.shutdown()
        if failures:
            print(output.decode()[-2000:])
    if failures:
        raise SystemExit(f"{len(failures)} pruebas fallaron: {', '.join(failures)}")
    print("todas las pruebas pasaron")


if __name__ == "__main__":
    main()
