"use client";

import { useParams } from "next/navigation";
import { useState } from "react";

import { apiBase } from "@/lib/api";

export default function UnsubscribePage() {
  const params = useParams<{ token: string }>();
  const [state, setState] = useState<"idle" | "loading" | "done" | "error">("idle");
  const [message, setMessage] = useState(
    "La alerta sigue activa. Presiona el botón para darte de baja.",
  );

  async function unsubscribe() {
    setState("loading");
    try {
      const res = await fetch(`${apiBase}/alerts/unsubscribe/${params.token}`, {
        method: "POST",
        headers: { Accept: "application/json" },
      });
      if (!res.ok) {
        let detail = "No encontramos esa alerta. Puede que el enlace ya no sirva.";
        try {
          const data = (await res.json()) as { detail?: unknown };
          if (typeof data.detail === "string") detail = data.detail;
        } catch {
          detail = "No encontramos esa alerta. Puede que el enlace ya no sirva.";
        }
        throw new Error(detail);
      }
      setState("done");
      setMessage("Listo. Ya no te escribiremos por esta alerta.");
    } catch (error) {
      setState("error");
      setMessage(
        error instanceof Error
          ? error.message
          : "No encontramos esa alerta. Puede que el enlace ya no sirva.",
      );
    }
  }

  const failed = state === "error";
  return (
    <section className={`rounded-2xl border p-6 ${failed ? "border-red-500/30 bg-red-500/10" : "border-white/10 bg-white/5"}`}>
      <h1 className="text-2xl font-semibold">Dar de baja</h1>
      <p className="mt-3 text-white/80">{message}</p>
      {state !== "done" && (
        <button
          type="button"
          onClick={unsubscribe}
          disabled={state === "loading"}
          className="mt-5 rounded-full bg-white px-4 py-2 text-sm font-medium text-gray-950 disabled:opacity-60"
        >
          {state === "loading" ? "Cancelando…" : "Cancelar alerta"}
        </button>
      )}
    </section>
  );
}
