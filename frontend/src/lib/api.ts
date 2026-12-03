import type { Alert, PriceHistory, Product } from "./types";

export const apiBase = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");
const baseUrl = apiBase;

function getAuthToken(): string | null {
  if (typeof window === "undefined") return null;
  // Compatibilidad con tokens típicos (Supabase / custom).
  return (
    window.localStorage.getItem("sb-access-token") ||
    window.localStorage.getItem("access_token") ||
    window.localStorage.getItem("token") ||
    null
  );
}

async function readError(res: Response): Promise<string> {
  const msg = await res.text().catch(() => "");
  try {
    const data = JSON.parse(msg) as { detail?: unknown };
    if (typeof data.detail === "string") return data.detail;
  } catch {
    // el cuerpo no era JSON
  }
  return msg || `Error ${res.status}`;
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(init?.headers ? (init.headers as Record<string, string>) : {}),
  };

  const token = getAuthToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  const res = await fetch(`${baseUrl}${path}`, { ...init, headers });
  if (!res.ok) {
    throw new Error(await readError(res));
  }
  return (await res.json()) as T;
}

export async function searchProducts(query: string, brand?: string): Promise<Product[]> {
  const u = new URL(`${baseUrl}/products/search`);
  u.searchParams.set("q", query);
  if (brand) u.searchParams.set("brand", brand);
  const res = await fetch(u.toString());
  if (!res.ok) throw new Error(`API error ${res.status}`);
  return (await res.json()) as Product[];
}

export async function getProducts(): Promise<Product[]> {
  return apiFetch<Product[]>("/products");
}

export async function getProduct(id: string): Promise<Product> {
  return apiFetch<Product>(`/products/${id}`);
}

export async function getProductPrices(id: string): Promise<PriceHistory[]> {
  return apiFetch<PriceHistory[]>(`/products/${id}/prices`);
}

export async function getLatestPrices(id: string): Promise<PriceHistory[]> {
  return apiFetch<PriceHistory[]>(`/prices/latest/${id}`);
}

export async function triggerScrape(productId: string): Promise<{ results: number }> {
  return apiFetch<{ results: number }>(`/prices/scrape/${productId}`, { method: "POST" });
}

export async function getProductHistory(id: string, days: number): Promise<PriceHistory[]> {
  return apiFetch<PriceHistory[]>(`/products/${id}/history?days=${days}`);
}

export async function createPublicAlert(
  productId: string,
  email: string,
  targetPrice: number,
  size?: string,
): Promise<{ email_sent: boolean; status?: string }> {
  const res = await fetch(`${baseUrl}/alerts/public`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      product_id: productId,
      email,
      target_price: targetPrice,
      size: size || undefined,
    }),
  });
  if (!res.ok) throw new Error(await readError(res));
  return (await res.json()) as { email_sent: boolean; status?: string };
}

export async function createProductRequest(email: string, texto: string): Promise<void> {
  const res = await fetch(`${baseUrl}/product-requests`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, texto }),
  });
  if (!res.ok) throw new Error(await readError(res));
}

export async function createAlert(
  productId: string,
  targetPrice: number,
  size?: string,
): Promise<Alert> {
  const body = {
    product_id: productId,
    target_price: targetPrice,
    size: size || undefined,
  };
  return apiFetch<Alert>(`/alerts`, { method: "POST", body: JSON.stringify(body) });
}

export async function getMyAlerts(): Promise<Alert[]> {
  return apiFetch<Alert[]>(`/alerts`, { method: "GET" });
}

