"use client";

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { apiBase } from "@/lib/api";

export default function UnsubscribePage() {
  const params = useParams<{ token: string }>();
  const [message, setMessage] = useState("Cancelando la alerta…");
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    async function run() {
      try {
        const res = await fetch(`${apiBase}/alerts/unsubscribe/${params.token}`, {
          headers: { Accept: "application/json" },
        });
        if (!res.ok) throw new Error("missing");
        if (!cancelled) setMessage("Listo. Ya no te escribiremos por esta alerta.");
      } catch {
        if (!cancelled) {
          setFailed(true);
          setMessage("No encontramos esa alerta. Puede que el enlace ya no sirva.");
        }
      }
    }
    run();
    return () => {
      cancelled = true;
    };
  }, [params.token]);

  return (
    <section className={`rounded-2xl border p-6 ${failed ? "border-red-500/30 bg-red-500/10" : "border-white/10 bg-white/5"}`}>
      <h1 className="text-2xl font-semibold">Alertas</h1>
      <p className="mt-3 text-white/80">{message}</p>
    </section>
  );
}
