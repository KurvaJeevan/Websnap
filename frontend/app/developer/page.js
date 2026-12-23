"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import useSession from "@/components/useSession";
import { Badge, SignOut, fmtBytes, fmtDate } from "@/components/ui";

const dark = "rounded-2xl border border-white/10 p-5";
const ghost = "rounded-lg border border-white/20 px-2.5 py-1 text-xs hover:bg-white/10 disabled:opacity-50";

// Developer: a dark, dense system console. No wedding photos or guest data appear here.
export default function DeveloperDashboard() {
  const me = useSession("developer");
  const [ov, setOv] = useState(null);
  const [users, setUsers] = useState([]);
  const [logs, setLogs] = useState([]);
  const [fails, setFails] = useState([]);
  const [backups, setBackups] = useState([]);
  const [health, setHealth] = useState(null);
  const [cfg, setCfg] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const load = useCallback(async () => {
    try {
      const [o, u, l, f, b, c] = await Promise.all([api("/developer/overview"), api("/developer/users"), api("/developer/logs"),
        api("/developer/failures"), api("/developer/backups"), api("/developer/config")]);
      setOv(o); setUsers(u); setLogs(l); setFails(f); setBackups(b); setCfg(c);
    } catch (e) { setErr(e.message); }
  }, []);
  useEffect(() => {
    if (!me) return;
    load();
    const d = new URLSearchParams(window.location.search).get("drive");
    if (d === "connected") setMsg("Google Drive connected. Choose “Use Google Drive” below to start storing photos there.");
    if (d === "error") setErr("Google Drive could not be connected. Check the client ID, secret and redirect address, then try again.");
    const t = setInterval(() => { if (!document.hidden) load(); }, 15000);
    return () => clearInterval(t);
  }, [me, load]);

  const run = async (fn, ok) => { setErr(""); setMsg(""); try { await fn(); if (ok) setMsg(ok); load(); } catch (e) { setErr(e.message); } };
  const connect = () => run(async () => { const r = await api("/developer/drive/connect", { method: "POST" }); window.location.href = r.auth_url; });
  if (!me) return null;
  const d = ov?.drive;
  const q = d?.quota;
  const pct = q?.limit ? Math.round((100 * q.used) / q.limit) : null;

  return (
    <div className="min-h-screen bg-[#1F1E1C] text-[#FBF8F3]">
      <header className="flex items-center justify-between px-6 py-4 border-b border-white/10">
        <h1 className="text-xl">WedSnap <span className="text-gold">Developer</span></h1>
        <div className="flex items-center gap-2 text-sm text-[#FBF8F3]/70">
          <span className="hidden sm:inline">{me.email}</span>
          <Link href="/settings" className={ghost}>Settings</Link>
          <span className="[&_button]:border-white/20 [&_button]:text-[#FBF8F3] [&_button:hover]:bg-white/10"><SignOut /></span>
        </div>
      </header>
      <main className="mx-auto max-w-6xl p-6 grid gap-6 lg:grid-cols-2">
        {err && <p role="alert" className="lg:col-span-2 text-sm text-red-300">{err}</p>}
        {msg && <p role="status" className="lg:col-span-2 text-sm text-emerald-300">{msg}</p>}

        <section className={dark}>
          <h2 className="text-lg mb-3">System status</h2>
          <ul className="divide-y divide-white/10">
            {ov?.components.map((c) => (
              <li key={c.name} className="flex items-center justify-between gap-3 py-2.5 text-sm">
                <div><div>{c.name}</div><div className="text-[#FBF8F3]/50 text-xs">{c.detail}</div></div><Badge status={c.status} />
              </li>
            ))}
          </ul>
        </section>

        <section className={`${dark} space-y-3`}>
          <h2 className="text-lg">Google Drive</h2>
          {d && !d.configured && <p className="text-sm text-[#FBF8F3]/70">Add <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> to the server’s <code>.env</code>, then restart the API. Secrets are never entered in the browser.</p>}
          {d?.configured && (
            <>
              <p className="text-sm">{d.connected ? <>Connected as <strong>{d.account_email || "…"}</strong>{d.needs_reconnect && <span className="ml-2 text-amber-300">needs reconnecting</span>}</> : "Not connected."}</p>
              {pct !== null && (
                <div><div className="h-2 overflow-hidden rounded-full bg-white/10"><div className={`h-full ${pct >= 80 ? "bg-amber-400" : "bg-gold"}`} style={{ width: `${pct}%` }} /></div>
                  <p className="mt-1 text-xs text-[#FBF8F3]/60">{fmtBytes(q.used)} of {fmtBytes(q.limit)} used ({pct}%){pct >= 80 && " · running low"}</p></div>
              )}
              {d.quota_error && <p className="text-xs text-red-300">{d.quota_error}</p>}
              <div className="flex flex-wrap gap-2">
                <button className={ghost} onClick={connect}>{d.connected ? "Reconnect" : "Connect Google Drive"}</button>
                {d.connected && <button className={ghost} onClick={() => confirm("Disconnect Google Drive? Uploads will wait until it is reconnected.") && run(() => api("/developer/drive/disconnect", { method: "POST" }), "Disconnected.")}>Disconnect</button>}
              </div>
              <div className="border-t border-white/10 pt-3 text-sm">
                <div className="mb-2">Photos are stored in: <strong>{d.mode === "drive" ? "Google Drive" : "TEST MODE (this computer)"}</strong></div>
                {d.mode === "drive"
                  ? <button className={ghost} onClick={() => confirm("Switch to test mode? New photos will be kept on this computer only, not in Google Drive.") && run(() => api("/developer/storage-mode", { method: "POST", body: { mode: "local_test" } }), "Switched to test mode.")}>Switch to test mode</button>
                  : <button className={ghost} disabled={!d.connected || d.needs_reconnect} onClick={() => run(() => api("/developer/storage-mode", { method: "POST", body: { mode: "drive" } }), "New photos will now go to Google Drive.")}>Use Google Drive</button>}
                <p className="mt-2 text-xs text-[#FBF8F3]/50">Photos already stored stay where they are. If Drive is selected but unreachable, uploads wait in the queue; they are never sent to another service.</p>
              </div>
            </>
          )}
        </section>

        <section className={dark}>
          <h2 className="text-lg mb-3">Queues and failures</h2>
          <div className="grid grid-cols-2 gap-3 text-center sm:grid-cols-4">
            {ov && [["Uploads waiting", ov.queue.uploads_waiting], ["Face jobs waiting", ov.queue.face_jobs_waiting], ["Upload failures", ov.counts.upload_failures], ["Face failures", ov.counts.processing_failures]].map(([l, v]) => (
              <div key={l} className="rounded-xl bg-white/5 py-4"><div className="font-serif text-3xl">{v}</div><div className="text-xs text-[#FBF8F3]/60 mt-1">{l}</div></div>
            ))}
          </div>
          <p className="mt-3 text-xs text-[#FBF8F3]/50">
            Disk free: {ov?.disk_free_gb} GB
            {ov?.memory_mb ? ` · Peak RAM: ${ov.memory_mb} MB` : ""}
            {ov?.queue?.upload_workers ? ` · Workers: ${ov.queue.upload_workers} upload / ${ov.queue.face_workers} face` : ""}
            {ov?.queue?.oldest_upload_age_s ? ` · Oldest upload: ${ov.queue.oldest_upload_age_s}s` : ""}
            {ov?.queue?.oldest_face_age_s ? ` · Oldest face job: ${ov.queue.oldest_face_age_s}s` : ""}
          </p>
          {fails.length > 0 && (
            <div className="mt-3 max-h-48 overflow-auto text-xs">
              {fails.map((f, i) => <div key={i} className="border-t border-white/10 py-1.5"><span className="text-amber-300">{f.kind}</span> · {f.folder} · {f.attempts} tries<div className="text-[#FBF8F3]/60">{f.error}</div></div>)}
            </div>
          )}
        </section>

        <section className={`${dark} space-y-3`}>
          <div className="flex items-center justify-between"><h2 className="text-lg">Health check</h2>
            <button className={ghost} onClick={() => run(async () => setHealth(await api("/developer/health-check")))}>Run checks</button></div>
          {health?.map((c) => <div key={c.name} className="flex items-center justify-between gap-3 text-sm"><div>{c.name}<div className="text-xs text-[#FBF8F3]/50">{c.detail}</div></div><Badge status={c.status} /></div>)}
          <div className="border-t border-white/10 pt-3">
            <div className="mb-2 flex items-center justify-between"><h3 className="text-sm">Database backups</h3>
              <button className={ghost} onClick={() => run(() => api("/developer/backups", { method: "POST" }), "Backup created.")}>Back up now</button></div>
            {backups.slice(0, 4).map((b) => <div key={b.name} className="flex justify-between text-xs text-[#FBF8F3]/70"><span>{b.name}</span><span>{fmtBytes(b.bytes)}</span></div>)}
            <p className="mt-2 text-xs text-[#FBF8F3]/50">Restore from the command line with the API stopped (see README). Backups hold no photos; those live in Drive. Keep your SECRET_KEY safe: it is needed to read a restored backup.</p>
          </div>
        </section>

        <section className={`${dark} lg:col-span-2`}>
          <h2 className="text-lg mb-3">Staff accounts</h2>
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-[#FBF8F3]/50"><th className="pb-2">Email</th><th>Role</th><th>Status</th><th>Last sign-in</th><th /></tr></thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-t border-white/10">
                  <td className="py-2">{u.email}{u.locked && <span className="ml-2 text-xs text-amber-300">locked</span>}</td><td>{u.role}</td><td><Badge status={u.status} /></td>
                  <td className="text-[#FBF8F3]/60">{fmtDate(u.last_login)}</td>
                  <td className="text-right">{u.status !== "disabled" && <button className={ghost} onClick={() => confirm(`Disable ${u.email}? Their sessions end immediately.`) && run(() => api(`/developer/users/${u.id}/disable`, { method: "POST" }))}>Disable</button>}</td>
                </tr>
              ))}
              {!users.length && <tr><td colSpan={5} className="py-6 text-center text-[#FBF8F3]/50">No admin or photographer accounts yet.</td></tr>}
            </tbody>
          </table>
        </section>

        <section className={dark}>
          <h2 className="text-lg mb-3">Configuration (read-only)</h2>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
            {cfg && Object.entries(cfg).flatMap(([k, v]) => [<dt key={k} className="text-[#FBF8F3]/50">{k.replaceAll("_", " ")}</dt>, <dd key={k + "v"} className="break-all">{String(v)}</dd>])}
          </dl>
          <p className="mt-3 text-xs text-[#FBF8F3]/50">Change these in the server’s <code>.env</code> file. Secrets are never shown here.</p>
        </section>

        <section className={dark}>
          <h2 className="text-lg mb-3">Recent activity</h2>
          <div className="max-h-72 overflow-auto text-sm">
            {logs.map((l) => <div key={l.id} className="flex justify-between gap-4 border-t border-white/10 py-1.5 first:border-0"><span>{l.action}</span><span className="text-[#FBF8F3]/50">{fmtDate(l.created_at)}</span></div>)}
          </div>
        </section>
      </main>
    </div>
  );
}
