"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Badge, fmtDate } from "@/components/ui";

export function StatsPanel({ id }) {
  const [s, setS] = useState(null);
  useEffect(() => { api(`/weddings/${id}/stats`).then(setS).catch(() => {}); const t = setInterval(() => api(`/weddings/${id}/stats`).then(setS).catch(() => {}), 15000); return () => clearInterval(t); }, [id]);
  if (!s) return null;
  return (
    <section className="card">
      <h2 className="text-xl mb-3">Guest activity</h2>
      <div className="grid grid-cols-3 gap-3 text-center">
        {[["Gallery visits", s.gallery_views], ["Photo searches", s.searches], ["Downloads", s.downloads]].map(([l, v]) => (
          <div key={l} className="rounded-xl bg-ivory py-4"><div className="font-serif text-3xl">{v}</div><div className="text-xs text-mute">{l}</div></div>
        ))}
      </div>
      <p className="mt-3 text-xs text-mute">Totals only. No guest’s selfie or search is ever shown.</p>
    </section>
  );
}

export function GuestRequests({ id }) {
  const [rows, setRows] = useState([]);
  const load = useCallback(() => api(`/weddings/${id}/guest-requests`).then(setRows).catch(() => {}), [id]);
  useEffect(() => { load(); }, [load]);
  return (
    <section className="card">
      <h2 className="text-xl mb-3">Guest requests</h2>
      {!rows.length && <p className="text-sm text-mute">No requests. Guests can ask for photos or face data to be removed.</p>}
      {rows.map((r) => (
        <div key={r.id} className="border-t border-stone py-2 text-sm first:border-0">
          <div className="flex items-center justify-between gap-2"><Badge status={r.status} /><span className="text-xs text-mute">{fmtDate(r.created_at)}</span></div>
          <p className="mt-1">{r.message}</p>
          {r.contact && <p className="text-xs text-mute">Contact: {r.contact}</p>}
          {r.status === "open" && <button className="btn-ghost mt-2" onClick={async () => { await api(`/weddings/${id}/guest-requests/${r.id}/resolve`, { method: "POST" }); load(); }}>Mark handled</button>}
        </div>
      ))}
    </section>
  );
}

export function SupportPanel({ id }) {
  const [staff, setStaff] = useState([]);
  const [grants, setGrants] = useState([]);
  const [f, setF] = useState({ grantee_id: "", reason: "", hours: 4 });
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    api(`/weddings/${id}/support-access/candidates`).then(setStaff).catch(() => {});
    api(`/weddings/${id}/support-access`).then(setGrants).catch(() => {});
  }, [id]);
  useEffect(() => { load(); }, [load]);
  async function give(e) {
    e.preventDefault(); setErr("");
    try { await api(`/weddings/${id}/support-access`, { method: "POST", body: { ...f, hours: Number(f.hours) } }); setF({ ...f, reason: "" }); load(); } catch (ex) { setErr(ex.message); }
  }
  return (
    <section className="card space-y-3">
      <h2 className="text-xl">Staff access to your photos</h2>
      <p className="text-sm text-mute">No one else can see these photos unless you allow it here. Every grant is recorded and expires automatically.</p>
      {grants.map((g) => (
        <div key={g.id} className="rounded-xl bg-ivory p-3 text-sm">
          <div className="flex items-center justify-between gap-2"><strong>{g.grantee_email}</strong>
            <button className="btn-ghost" onClick={async () => { await api(`/weddings/${id}/support-access/${g.id}/revoke`, { method: "POST" }); load(); }}>Revoke</button></div>
          <div className="text-xs text-mute">{g.self_granted ? "Opened by the administrator" : "Granted by you"} · until {fmtDate(g.expires_at)}</div>
          <div className="mt-1">{g.reason}</div>
        </div>
      ))}
      <form onSubmit={give} className="grid gap-2">
        <select className="input" required value={f.grantee_id} onChange={(e) => setF({ ...f, grantee_id: e.target.value })}>
          <option value="">Choose who may look</option>{staff.map((s) => <option key={s.id} value={s.id}>{s.email} ({s.role})</option>)}
        </select>
        <input className="input" required minLength={10} placeholder="Reason (at least 10 characters)" value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })} />
        <div className="flex gap-2">
          <select className="input" value={f.hours} onChange={(e) => setF({ ...f, hours: e.target.value })}>{[1, 4, 24, 72].map((h) => <option key={h} value={h}>{h} hours</option>)}</select>
          <button className="btn">Allow</button>
        </div>
        {err && <p role="alert" className="text-sm text-bad">{err}</p>}
      </form>
    </section>
  );
}
