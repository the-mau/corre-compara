export type UUID = string;

export interface Product {
  id: UUID;
  name: string;
  brand: string;
  model_code: string;
  category: string;
  subcategory?: string | null;
  image_url?: string | null;
  asin?: string | null;
  amazon_url?: string | null;
  sizes?: string[];
  created_at?: string;
}

export interface Store {
  id: UUID;
  name: string;
  domain: string;
  affiliate_tag?: string | null;
  country?: string;
  active?: boolean;
}

export interface PriceHistory {
  id?: UUID | string;
  product_id: UUID;
  listing_id?: UUID | null;
  store_id?: UUID | null;
  store?: string | null;
  store_name?: string | null;
  price: number | string | null;
  currency?: string;
  url?: string | null;
  in_stock?: boolean;
  size?: string | null;
  size_available?: string[];
  historical_min?: number | string | null;
  scraped_at?: string | null;
}

export interface PriceComparison {
  product_id: UUID;
  prices: PriceHistory[];
}

export interface Alert {
  id: UUID;
  user_id: UUID;
  product_id: UUID;
  target_price: number | string;
  size?: string | null;
  active: boolean;
  triggered_at?: string | null;
  created_at?: string;
}

export interface User {
  id: UUID;
  email: string;
  plan?: string;
  created_at?: string;
}

