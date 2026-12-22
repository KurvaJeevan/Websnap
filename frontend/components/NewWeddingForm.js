"use client";
import { useState } from "react";
import { api } from "@/lib/api";

const EMPTY = { name: "", bride: "", groom: "", wedding_date: "", venue: "", welcome_message: "", photographer_id: "" };

/** Pass `photographers` when an admin is creating the wedding for someone. */
export default function NewWeddingForm({ photographers, onCreated }) {
  const [f, setF] = useState(EMPTY);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  async function submit(e) {
    e.preventDefault(); setErr(""); setBusy(true);
    const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, v === "" ? null : v]));
    try { const w = await api("/weddings", { method: "POST", body }); setF(EMPTY); onCreated(w); }
    catch (ex) { setErr(ex.message); } finally { setBusy(false); }
  }
  return (
    <form onSubmit={submit} className="card grid gap-3 md:grid-cols-2">
      <label className="text-sm md:col-span-2">Wedding name
        <input className="input mt-1" required maxLength={200} placeholder="Asha and Ravi" value={f.name} onChange={set("name")} /></label>
      <label className="text-sm">Bride (optional)<input className="input mt-1" value={f.bride} onChange={set("bride")} /></label>
      <label className="text-sm">Groom (optional)<input className="input mt-1" value={f.groom} onChange={set("groom")} /></label>
      <label className="text-sm">Wedding date<input className="input mt-1" type="date" value={f.wedding_date} onChange={set("wedding_date")} /></label>
      <label className="text-sm">Venue (optional)<input className="input mt-1" value={f.venue} onChange={set("venue")} /></label>
      <label className="text-sm md:col-span-2">Welcome message for guests (optional)
        <textarea className="input mt-1" rows={2} maxLength={500} value={f.welcome_message} onChange={set("welcome_message")} /></label>
      {photographers && (
        <label className="text-sm md:col-span-2">Photographer
          <select className="input mt-1" required value={f.photographer_id} onChange={set("photographer_id")}>
            <option value="">Choose a photographer</option>
            {photographers.filter((p) => p.status === "active").map((p) => <option key={p.id} value={p.id}>{p.display_name} ({p.email})</option>)}
          </select></label>
      )}
      {err && <p role="alert" className="text-sm text-bad md:col-span-2">{err}</p>}
      <div className="md:col-span-2"><button className="btn" disabled={busy}>{busy ? "Creating…" : "Create wedding"}</button></div>
    </form>
  );
}
