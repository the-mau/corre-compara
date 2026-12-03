"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { PriceHistory } from "@/lib/types";

type ChartPoint = {
  label: string;
  timestamp: number;
  price: number;
};

function asNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (value == null || value === "") return null;
  const n = Number(String(value));
  return Number.isFinite(n) ? n : null;
}

export default function PriceChart({ history }: { history: PriceHistory[] }) {
  const points: ChartPoint[] = history
    .map((h) => {
      const n = asNumber(h.price);
      if (n === null || !h.scraped_at) return null;
      const d = new Date(h.scraped_at);
      const label = Number.isNaN(d.getTime())
        ? ""
        : d.toLocaleString("es-MX", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
      return { label, timestamp: d.getTime(), price: n };
    })
    .filter((x): x is ChartPoint => x !== null)
    .sort((a, b) => a.timestamp - b.timestamp);

  if (points.length < 2) {
    return <p className="text-sm text-white/70">Estamos recopilando el historial de este producto</p>;
  }

  const minPrice = Math.min(...points.map((p) => p.price));

  return (
    <div className="h-72 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={points}>
          <CartesianGrid stroke="rgba(255,255,255,0.08)" />
          <XAxis dataKey="label" tick={{ fill: "rgba(255,255,255,0.7)", fontSize: 12 }} />
          <YAxis tick={{ fill: "rgba(255,255,255,0.7)", fontSize: 12 }} domain={["auto", "auto"]} width={64} />
          <Tooltip
            contentStyle={{ background: "rgba(0,0,0,0.8)", border: "1px solid rgba(255,255,255,0.1)" }}
            formatter={(value) => [`${value} MXN`, "Precio"]}
            labelFormatter={(label) => String(label)}
          />
          <ReferenceLine y={minPrice} stroke="rgba(34,197,94,0.9)" strokeDasharray="4 4" />
          <Line type="monotone" dataKey="price" stroke="#22c55e" strokeWidth={2} dot={false} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
