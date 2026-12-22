"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Badge, fmtBytes, fmtDate } from "@/components/ui";

export function StoragePanel() {
  const [s, setS] = useState(null);
  useEffect(() => { api("/admin/storage").then(setS).catch(() => {}); }, []);
  if (!s) return null;
  const pct = s.drive_percent_used;
  return (
    <section className="card">
      <h2 className="text-xl mb-3">Storage</h2>
      {s.drive.mode !== "drive" && <p className="mb-3 rounded-xl bg-warn/10 p-2 text-sm text-warn">Storage is in test mode: photos are not going to Google Drive.</p>}
      {pct !== null ? (
        <div className="mb-4"><div className="h-2 overflow-hidden rounded-full bg-stone"><div className={`h-full ${pct >= 80 ? "bg-warn" : "bg-gold"}`} style={{ width: `${pct}%` }} /></div>
          <p className="mt-1 text-xs text-mute">Google Drive {pct}% full{pct >= 80 && ". Free up space or upgrade soon."}</p></div>
      ) : <p className="mb-4 text-sm text-mute">Google Drive usage is not available (not connected).</p>}
      <p className="text-sm text-mute mb-2">{fmtBytes(s.tracked_bytes)} of originals across events · {s.upload_activity_24h} uploads in the last 24 hours · event limit {fmtBytes(s.event_limit_bytes)}</p>
      {s.events.slice(0, 8).map((e) => (
        <div key={e.id} className="flex items-center justify-between border-t border-stone py-1.5 text-sm">
          <span>{e.name} <span className="text-xs text-mute">{e.folder}</span></span>
          <span>{fmtBytes(e.bytes)} {e.near_limit && <span className="ml-1 text-xs text-warn">near limit</span>}</span>
        </div>
      ))}
    </section>
  );
}

export function SettingsPanel() {
  const [f, setF] = useState(null);
  const [msg, setMsg] = useState("");
  useEffect(() => { api("/admin/settings").then(setF).catch((e) => setMsg(e.message)); }, []);
  async function save(e) {
    e.preventDefault(); setMsg("");
    try {
      const r = await api("/admin/settings", { method: "PUT", body: { default_retention_days: Number(f.default_retention_days), max_upload_mb: Number(f.max_upload_mb),
        event_storage_limit_gb: Number(f.event_storage_limit_gb), announcement: f.announcement || "" } });
      setF(r); setMsg("Saved.");
    } catch (ex) { setMsg(ex.message); }
  }
  if (!f) return null;
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  return (
    <form onSubmit={save} className="card space-y-3">
      <h2 className="text-xl">Platform settings</h2>
      <label className="block text-sm">Default days to keep an event after the wedding<input className="input mt-1" type="number" min={1} max={3650} value={f.default_retention_days} onChange={set("default_retention_days")} /></label>
      <label className="block text-sm">Largest photo accepted (MB)<input className="input mt-1" type="number" min={1} max={100} value={f.max_upload_mb} onChange={set("max_upload_mb")} /></label>
      <label className="block text-sm">Storage warning per event (GB)<input className="input mt-1" type="number" min={1} max={1000} value={f.event_storage_limit_gb} onChange={set("event_storage_limit_gb")} /></label>
      <label className="block text-sm">Announcement shown to photographers<textarea className="input mt-1" rows={2} maxLength={300} value={f.announcement} onChange={set("announcement")} /></label>
      <div className="flex items-center gap-3"><button className="btn">Save settings</button><span role="status" className="text-sm text-mute">{msg}</span></div>
    </form>
  );
}

export function ReportsPanel() {
  const [r, setR] = useState(null);
  const load = useCallback(() => api("/admin/reports").then(setR).catch(() => {}), []);
  useEffect(() => { load(); }, [load]);
  if (!r) return null;
  return (
    <section className="card lg:col-span-2">
      <h2 className="text-xl mb-3">Reports</h2>
      <div className="grid gap-6 md:grid-cols-2">
        <div>
          <h3 className="text-sm text-mute mb-2">Photographer activity</h3>
          {r.photographers.map((p) => <div key={p.email} className="flex justify-between border-t border-stone py-1.5 text-sm"><span>{p.name}</span><span className="text-mute">{p.weddings} weddings · {p.photos} photos · {fmtDate(p.last_login)}</span></div>)}
          <p className="mt-3 text-xs text-mute">Staff with open photo access right now: {r.active_support_grants}</p>
        </div>
        <div>
          <h3 className="text-sm text-mute mb-2">Failed uploads and processing</h3>
          {!r.failures.length && <p className="text-sm text-mute">None.</p>}
          {r.failures.map((f, i) => <div key={i} className="border-t border-stone py-1.5 text-sm"><Badge status="failed" label={f.kind} /> {f.wedding}<div className="text-xs text-mute">{f.error}</div></div>)}
        </div>
      </div>
    </section>
  );
}
