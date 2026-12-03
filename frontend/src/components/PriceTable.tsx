"use client";

import { useEffect, useState } from "react";

import { apiBase } from "@/lib/api";
import { getSessionId } from "@/lib/session";
import type { PriceHistory } from "@/lib/types";

type StorePrice = PriceHistory & {
  store_name?: string | null;
  domain?: string | null;
  _priceNum?: number | null;
};

function asNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (value == null || value === "") return null;
  const n = Number(String(value));
  return Number.isFinite(n) ? n : null;
}

function formatMXN(value: number): string {
  return new Intl.NumberFormat("es-MX", { style: "currency", currency: "MXN" }).format(value);
}

function storeHref(listingId: string | null | undefined, sessionId: string): string | undefined {
  if (!listingId) return undefined;
  const sid = sessionId ? `?sid=${encodeURIComponent(sessionId)}` : "";
  return `${apiBase}/go/${listingId}${sid}`;
}

function Stock({ price, inStock }: { price: number | null; inStock?: boolean }) {
  if (price === null) return <span className="text-xs text-white/50">—</span>;
  if (inStock) {
    return (
      <span className="inline-flex rounded-full border border-green-500/30 bg-green-500/10 px-2 py-1 text-xs text-green-200">
        Disponible
      </span>
    );
  }
  return (
    <span className="inline-flex rounded-full border border-red-500/30 bg-red-500/10 px-2 py-1 text-xs text-red-200">
      Sin stock
    </span>
  );
}

function StoreLink({ href }: { href?: string }) {
  if (!href) return <span className="text-xs text-white/50">—</span>;
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer noopener"
      className="inline-flex whitespace-nowrap rounded-xl bg-white/10 px-3 py-2 text-xs font-medium hover:bg-white/20"
    >
      Ver en tienda
    </a>
  );
}

export default function PriceTable({ prices }: { prices: StorePrice[] }) {
  const [sessionId, setSessionId] = useState("");

  useEffect(() => {
    setSessionId(getSessionId());
  }, []);

  const normalized = prices.map((p) => ({ ...p, _priceNum: asNumber(p.price) }));
  const cheapest = normalized.reduce<number | null>((acc, p) => {
    if (p._priceNum === null) return acc;
    if (acc === null) return p._priceNum;
    return Math.min(acc, p._priceNum);
  }, null);

  if (normalized.length === 0) {
    return <p className="text-sm text-white/60">Todavía no hay listings de este producto.</p>;
  }

  return (
    <>
      <div className="space-y-3 md:hidden">
        {normalized.map((p) => {
          const historical = asNumber(p.historical_min);
          const isCheapest = cheapest !== null && p._priceNum !== null && p._priceNum === cheapest;
          return (
            <article key={String(p.listing_id ?? p.id ?? p.store)} className="rounded-2xl border border-white/10 p-4">
              <div className="font-medium">{p.store_name || "Tienda"}</div>
              {p.size && <div className="text-xs text-white/50">Talla {p.size}</div>}
              <div className={`mt-2 text-lg ${isCheapest ? "font-semibold text-green-300" : "font-semibold"}`}>
                {p._priceNum === null ? "Aún sin precio" : formatMXN(p._priceNum)}
              </div>
              {historical !== null && <div className="text-xs text-white/50">Mínimo {formatMXN(historical)}</div>}
              <div className="mt-3 flex items-center justify-between gap-3">
                <Stock price={p._priceNum ?? null} inStock={p.in_stock} />
                <StoreLink href={storeHref(p.listing_id, sessionId)} />
              </div>
            </article>
          );
        })}
      </div>

      <div className="hidden overflow-x-auto md:block">
        <table className="min-w-full text-sm">
          <thead>
            <tr className="text-left text-white/60">
              <th className="px-2 py-2">Tienda</th>
              <th className="px-2 py-2">Precio</th>
              <th className="px-2 py-2">Stock</th>
              <th className="px-2 py-2">Oferta</th>
            </tr>
          </thead>
          <tbody>
            {normalized.map((p) => {
              const historical = asNumber(p.historical_min);
              const isCheapest = cheapest !== null && p._priceNum !== null && p._priceNum === cheapest;
              return (
                <tr key={String(p.listing_id ?? p.id ?? p.store_id)} className="border-t border-white/10">
                  <td className="px-2 py-3">
                    <div className="font-medium">{p.store_name || "Tienda"}</div>
                    {p.size && <div className="text-xs text-white/50">Talla {p.size}</div>}
                  </td>
                  <td className="px-2 py-3">
                    <div className={isCheapest ? "font-semibold text-green-300" : "font-semibold"}>
                      {p._priceNum === null ? "Aún sin precio" : formatMXN(p._priceNum)}
                    </div>
                    {historical !== null && <div className="text-xs text-white/50">Mínimo {formatMXN(historical)}</div>}
                  </td>
                  <td className="px-2 py-3">
                    <Stock price={p._priceNum ?? null} inStock={p.in_stock} />
                  </td>
                  <td className="px-2 py-3">
                    <StoreLink href={storeHref(p.listing_id, sessionId)} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
