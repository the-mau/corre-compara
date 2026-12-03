#!/usr/bin/env python3
"""Carga un CSV de precios con la misma lógica que POST /admin/prices.

Columnas: store, external_id, size, price, in_stock.
Opcionales: currency (MXN), shipping_cost, seller, condition (new), source (csv).

Uso, desde la raíz del repo, con DATABASE_URL en el entorno o en backend/.env:

    python scripts/load_prices_csv.py precios.csv
"""

from __future__ import annotations

import asyncio
import csv
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / "backend" / ".env")

from db.connection import async_session_maker  # noqa: E402
from services.pricing import insert_price_batch  # noqa: E402


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise SystemExit("El CSV no tiene encabezados")
        required = {"store", "external_id", "size", "price", "in_stock"}
        missing = required.difference({name.strip() for name in reader.fieldnames})
        if missing:
            raise SystemExit(f"Faltan columnas: {', '.join(sorted(missing))}")
        return [
            {
                "store": (row.get("store") or "").strip(),
                "external_id": (row.get("external_id") or "").strip(),
                "size": (row.get("size") or "").strip(),
                "price": (row.get("price") or "").strip(),
                "in_stock": (row.get("in_stock") or "").strip(),
                "currency": _optional(row, "currency"),
                "shipping_cost": _optional(row, "shipping_cost"),
                "seller": _optional(row, "seller"),
                "condition": _optional(row, "condition"),
                "source": _optional(row, "source"),
            }
            for row in reader
            if any((value or "").strip() for value in row.values())
        ]


def _optional(row: dict[str, str | None], name: str) -> str | None:
    value = row.get(name)
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


async def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("Uso: python scripts/load_prices_csv.py precios.csv")
    path = Path(sys.argv[1])
    if not path.is_file():
        raise SystemExit(f"No existe el archivo {path}")

    rows = read_rows(path)
    if not rows:
        raise SystemExit("El CSV no tiene filas")

    async with async_session_maker() as session:
        result = await insert_price_batch(session, rows, source="csv")
        await session.commit()

    print(
        f"insertados={result['inserted']} errores={len(result['errors'])}"
    )
    for error in result["errors"]:
        print(f"fila {error.get('row')}: {error.get('error')}")
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
