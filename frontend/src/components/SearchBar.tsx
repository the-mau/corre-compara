"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { createProductRequest, searchProducts } from "@/lib/api";
import type { Product } from "@/lib/types";

function extractAsin(text: string): string | null {
  const fromPath = text.toUpperCase().match(/\/DP\/([A-Z0-9]{10})/);
  if (fromPath) return fromPath[1];
  const loose = text.toUpperCase().match(/\b(B0[A-Z0-9]{8})\b/);
  return loose ? loose[1] : null;
}

function withoutSize(query: string): string {
  return query
    .replace(/\b(talla|size|mx|us|eu|cm)\b[:\s-]*\d+(?:[.,]\d+)?/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export default function SearchBar() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Product[]>([]);
  const [loading, setLoading] = useState(false);
  const [searched, setSearched] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [sending, setSending] = useState(false);
  const [saved, setSaved] = useState<string | null>(null);

  async function lookup(text: string): Promise<Product[]> {
    const asin = extractAsin(text);
    if (asin) {
      const byAsin = await searchProducts(asin);
      if (byAsin.length) return byAsin;
    }
    const direct = await searchProducts(text);
    if (direct.length) return direct;
    const trimmed = withoutSize(text);
    if (trimmed && trimmed.toLowerCase() !== text.toLowerCase()) {
      return searchProducts(trimmed);
    }
    return [];
  }

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    const text = query.trim();
    if (text.length < 2) return;
    setLoading(true);
    setError(null);
    setSaved(null);
    setSearched(false);
    try {
      const found = await lookup(text);
      setResults(found);
      setSearched(true);
      if (found.length === 1) {
        router.push(`/product/${found[0].id}`);
      }
    } catch (err) {
      setResults([]);
      setError(err instanceof Error ? err.message : "No pudimos buscar en el catálogo");
    } finally {
      setLoading(false);
    }
  }

  async function onRequest(event: FormEvent) {
    event.preventDefault();
    setSending(true);
    setError(null);
    try {
      await createProductRequest(email.trim(), query.trim());
      setSaved(email.trim());
      setEmail("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "No se pudo guardar tu correo");
    } finally {
      setSending(false);
    }
  }

  const showRequest = searched && !loading && results.length === 0 && !saved;

  return (
    <div className="w-full">
      <form onSubmit={onSubmit} className="flex flex-col gap-3 sm:flex-row">
        <input
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setSearched(false);
            setSaved(null);
          }}
          placeholder="Pega el link de un producto o escribe modelo y talla"
          className="w-full rounded-2xl border border-white/10 bg-white/5 px-4 py-3 text-sm text-white outline-none placeholder:text-white/40"
        />
        <button
          type="submit"
          disabled={loading || query.trim().length < 2}
          className="rounded-2xl bg-green-500 px-5 py-3 text-sm font-medium text-black hover:bg-green-400 disabled:opacity-60"
        >
          {loading ? "Buscando…" : "Buscar"}
        </button>
      </form>

      {error && <p className="mt-3 text-sm text-red-200">{error}</p>}

      {searched && results.length > 1 && (
        <div className="mt-3 overflow-hidden rounded-2xl border border-white/10 bg-gray-900/95">
          {results.map((product) => (
            <Link
              key={product.id}
              href={`/product/${product.id}`}
              className="flex items-center justify-between gap-3 px-3 py-2 hover:bg-white/5"
            >
              <span className="min-w-0">
                <span className="block truncate text-sm font-medium">{product.name}</span>
                <span className="block truncate text-xs text-white/60">{product.brand}</span>
              </span>
              <span className="text-xs text-white/40">Ver</span>
            </Link>
          ))}
        </div>
      )}

      {showRequest && (
        <form onSubmit={onRequest} className="mt-4 rounded-2xl border border-white/10 bg-black/20 p-4">
          <p className="text-sm text-white/80">
            No está en el catálogo. Déjanos tu correo y te avisamos cuando lo agreguemos.
          </p>
          <div className="mt-3 flex flex-col gap-3 sm:flex-row">
            <input
              type="email"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="tu@correo.com"
              className="w-full rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm text-white outline-none placeholder:text-white/40"
            />
            <button
              type="submit"
              disabled={sending}
              className="rounded-xl bg-white px-4 py-2 text-sm font-medium text-black disabled:opacity-60"
            >
              {sending ? "Guardando…" : "Avísenme"}
            </button>
          </div>
        </form>
      )}

      {saved && (
        <p className="mt-4 rounded-2xl border border-green-500/30 bg-green-500/10 p-4 text-sm text-green-100">
          Listo. Te avisamos a {saved} cuando agreguemos «{query.trim()}».
        </p>
      )}
    </div>
  );
}
