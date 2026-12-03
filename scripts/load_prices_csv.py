#!/usr/bin/env python3
"""Carga un CSV de precios con la misma lógica que POST /admin/prices.

Columnas: store, external_id, size, price, in_stock.
Opcionales: currency (MXN), shipping_cost, seller, condition (new), source (csv).

Uso, desde la raíz del repo. Define DATABASE_URL (no la pongas en el archivo):

    python scripts/load_prices_csv.py --dry-run precios-carga.csv
    python scripts/load_prices_csv.py precios-carga.csv
"""

from __future__ import annotations

import argparse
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


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Carga un CSV de precios.")
    parser.add_argument("csv", help="Ruta del CSV")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Muestra qué se insertaría, sin escribir en la base",
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    path = Path(args.csv)
    if not path.is_file():
        raise SystemExit(f"No existe el archivo {path}")

    rows = read_rows(path)
    if not rows:
        raise SystemExit("El CSV no tiene filas")

    async with async_session_maker() as session:
        result = await insert_price_batch(session, rows, source="csv", dry_run=args.dry_run)
        if args.dry_run:
            await session.rollback()
        else:
            await session.commit()

    verb = "insertaría" if args.dry_run else "insertados"
    print(f"{verb}={result['inserted']} errores={len(result['errors'])}")
    for item in result.get("planned") or []:
        print(
            "fila {row}: listing={listing_id} store={store} external_id={external_id} "
            "size={size} price={price} shipping_cost={shipping_cost} seller={seller} "
            "condition={condition} currency={currency} source={source}".format(**item)
        )
    for error in result["errors"]:
        print(f"fila {error.get('row')}: {error.get('error')}")
    return 0 if not result["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
