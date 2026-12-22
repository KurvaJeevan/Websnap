"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { applyTheme, getTheme, setTheme } from "@/lib/theme";

export function ThemeToggle({ className = "" }) {
  const [mode, setMode] = useState("light");
  useEffect(() => {
    const cur = getTheme();
    setMode(cur);
    applyTheme(cur);
  }, []);
  function toggle() {
    const next = mode === "dark" ? "light" : "dark";
    setMode(next);
    setTheme(next);
  }
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={`Switch to ${mode === "dark" ? "light" : "dark"} theme`}
      title={`Switch to ${mode === "dark" ? "light" : "dark"} theme`}
      className={`btn-ghost ${className}`}
    >
      {mode === "dark" ? "Light" : "Dark"}
    </button>
  );
}

export function SignOut() {
  const router = useRouter();
  return (
    <button className="btn-ghost" onClick={async () => { await api("/auth/logout", { method: "POST" }).catch(() => {}); router.replace("/login"); }}>
      Sign out
    </button>
  );
}

const TONE = { warn: "bg-warn/10 text-warn", pending: "bg-stone text-mute", uploaded: "bg-gold-soft text-gold", processed: "bg-ok/10 text-ok", failed: "bg-bad/10 text-bad", open: "bg-gold-soft text-gold", resolved: "bg-ok/10 text-ok", ok: "bg-ok/10 text-ok", error: "bg-bad/10 text-bad", not_configured: "bg-stone text-mute",
  active: "bg-ok/10 text-ok", invited: "bg-gold-soft text-gold", disabled: "bg-bad/10 text-bad" };
export function Badge({ status, label }) {
  return <span className={`rounded-full px-2.5 py-0.5 text-xs ${TONE[status] || "bg-stone text-mute"}`}>{label || status.replace("_", " ")}</span>;
}

export function Stat({ label, value, big }) {
  return (
    <div className="card">
      <div className={`font-serif ${big ? "text-5xl" : "text-3xl"}`}>{value ?? "–"}</div>
      <div className="mt-1 text-sm text-mute">{label}</div>
    </div>
  );
}

export const fmtDate = (d) => (d ? new Date(d + "Z").toLocaleString() : "Never");
export const fmtBytes = (b) => (b > 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.round(b / 1e6)} MB`);
