"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import NewWeddingForm from "@/components/NewWeddingForm";
import { ReportsPanel, SettingsPanel, StoragePanel } from "@/components/AdminPanels";
import useSession from "@/components/useSession";
import { Badge, SignOut, Stat, ThemeToggle, fmtBytes, fmtDate } from "@/components/ui";

// Admin: light, table-first operations desk.
export default function AdminDashboard() {
  const me = useSession("admin");
  const [ov, setOv] = useState(null);
  const [ph, setPh] = useState([]);
  const [weds, setWeds] = useState([]);
  const [logs, setLogs] = useState([]);
  const [form, setForm] = useState({ email: "", display_name: "", phone: "" });
  const [invite, setInvite] = useState("");
  const [err, setErr] = useState("");
  const [q, setQ] = useState("");
  const [pf, setPf] = useState("");
  const [adding, setAdding] = useState(false);

  const load = useCallback(async () => {
    try {
      const [o, p, w, l] = await Promise.all([api("/admin/overview"), api("/admin/photographers"), api(`/weddings?q=${encodeURIComponent(q)}&photographer_id=${pf}`), api("/admin/audit-logs")]);
      setOv(o); setPh(p); setWeds(w); setLogs(l);
    } catch (e) { setErr(e.message); }
  }, [q, pf]);
  useEffect(() => { if (me) load(); }, [me, load]);

  async function create(e) {
    e.preventDefault(); setErr(""); setInvite("");
    try {
      const r = await api("/admin/photographers", { method: "POST", body: { ...form, phone: form.phone || null } });
      setInvite(`${window.location.origin}${r.invite_path}`);
      setForm({ email: "", display_name: "", phone: "" }); load();
    } catch (ex) { setErr(ex.message); }
  }
  async function edit(p) {
    const name = window.prompt("Photographer name", p.display_name);
    if (name === null || !name.trim()) return;
    try { await api(`/admin/photographers/${p.id}`, { method: "PATCH", body: { display_name: name.trim() } }); load(); } catch (ex) { setErr(ex.message); }
  }
  async function toggle(p) {
    try { await api(`/admin/photographers/${p.id}/${p.status === "active" ? "deactivate" : "activate"}`, { method: "POST" }); load(); }
    catch (ex) { setErr(ex.message); }
  }
  async function suspend(w) {
    const on = w.status !== "suspended";
    if (on && !confirm(`Suspend ${w.name}? Guests and the photographer lose access until you lift it.`)) return;
    try { await api(`/weddings/${w.id}/${on ? "suspend" : "unsuspend"}`, { method: "POST" }); load(); } catch (ex) { setErr(ex.message); }
  }
  if (!me) return null;

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between px-6 py-4 border-b border-stone bg-surface">
        <h1 className="text-xl">WedSnap <span className="text-gold">Admin</span></h1>
        <div className="flex items-center gap-2 text-sm text-mute">
          <span className="hidden sm:inline">{me.email}</span>
          <ThemeToggle />
          <Link href="/settings" className="btn-ghost">Settings</Link>
          <SignOut />
        </div>
      </header>
      <main className="mx-auto max-w-6xl p-6 space-y-6">
        {err && <p role="alert" className="text-sm text-bad">{err}</p>}
        <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
          <Stat label="Photographers" value={ov && `${ov.photographers_active} / ${ov.photographers_total}`} />
          <Stat label="Active weddings" value={ov && `${ov.weddings_active} / ${ov.weddings_total}`} />
          <Stat label="Photos" value={ov?.photos_total} />
          <Stat label="Guest searches" value={ov?.guest_searches} />
          <Stat label="Stored" value={ov && fmtBytes(ov.storage_bytes)} />
        </div>

        <section className="card">
          <h2 className="text-xl mb-4">Photographers</h2>
          <form onSubmit={create} className="grid gap-2 md:grid-cols-4 mb-4">
            <input className="input" placeholder="Name" required value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
            <input className="input" type="email" placeholder="Email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            <input className="input" placeholder="Phone (optional)" value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} />
            <button className="btn">Create and get invite link</button>
          </form>
          {invite && (
            <div className="mb-4 rounded-xl bg-gold-soft p-3 text-sm">
              Share this link with the photographer. It works once and expires in 3 days; it is not shown again.
              <div className="mt-1 break-all font-medium select-all">{invite}</div>
            </div>
          )}
          <table className="w-full text-sm">
            <thead><tr><th className="th">Name</th><th className="th">Email</th><th className="th">Status</th><th className="th">Last sign-in</th><th /></tr></thead>
            <tbody>
              {ph.map((p) => (
                <tr key={p.id} className="border-t border-stone">
                  <td className="py-2">{p.display_name}</td><td>{p.email}</td><td><Badge status={p.status} /></td>
                  <td className="text-mute">{fmtDate(p.last_login)}</td>
                  <td className="space-x-1 text-right">
                    <button className="btn-ghost" onClick={() => edit(p)}>Edit</button>
                    {p.status !== "invited" && <button className="btn-ghost" onClick={() => toggle(p)}>{p.status === "active" ? "Deactivate" : "Activate"}</button>}
                  </td>
                </tr>
              ))}
              {!ph.length && <tr><td colSpan={5} className="py-6 text-center text-mute">No photographers yet. Create the first one above.</td></tr>}
            </tbody>
          </table>
        </section>

        <section className="card">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-xl">Weddings</h2>
            <div className="flex flex-wrap gap-2">
              <input className="input !w-48" type="search" placeholder="Search weddings" value={q} onChange={(e) => setQ(e.target.value)} />
              <select className="input !w-48" value={pf} onChange={(e) => setPf(e.target.value)} aria-label="Filter by photographer">
                <option value="">All photographers</option>
                {ph.map((p) => <option key={p.id} value={p.id}>{p.display_name}</option>)}
              </select>
              <button className="btn" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "New wedding"}</button>
            </div>
          </div>
          {adding && <div className="mb-4"><NewWeddingForm photographers={ph} onCreated={() => { setAdding(false); load(); }} /></div>}
          <table className="w-full text-sm">
            <thead><tr><th className="th">Wedding</th><th className="th">Photographer</th><th className="th">Photos</th><th className="th">Status</th><th /></tr></thead>
            <tbody>
              {weds.map((w) => (
                <tr key={w.id} className="border-t border-stone">
                  <td className="py-2"><Link className="underline decoration-gold underline-offset-4" href={`/admin/weddings/${w.id}`}>{w.name}</Link></td>
                  <td>{w.photographer?.name ?? "–"}</td><td>{w.photo_count}</td><td><Badge status={w.status} /></td>
                  <td className="text-right"><button className="btn-ghost" onClick={() => suspend(w)}>{w.status === "suspended" ? "Lift suspension" : "Suspend"}</button></td>
                </tr>
              ))}
              {!weds.length && <tr><td colSpan={5} className="py-6 text-center text-mute">No weddings match. Create one with New wedding.</td></tr>}
            </tbody>
          </table>
        </section>
        <div className="grid gap-6 lg:grid-cols-2"><StoragePanel /><SettingsPanel /><ReportsPanel /></div>
        <section className="card">
          <h2 className="text-xl mb-3">Audit log</h2>
          <div className="max-h-64 overflow-auto text-sm">
            {logs.map((l) => <div key={l.id} className="flex justify-between border-t border-stone py-1.5 first:border-0"><span>{l.action}</span><span className="text-mute">{fmtDate(l.created_at)}</span></div>)}
          </div>
        </section>
      </main>
    </div>
  );
}
