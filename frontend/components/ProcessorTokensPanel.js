"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function ProcessorTokensPanel({ id }) {
  const [tokens, setTokens] = useState([]);
  const [label, setLabel] = useState("Laptop processor");
  const [hours, setHours] = useState(48);
  const [created, setCreated] = useState(null);
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");

  const load = useCallback(async () => {
    try {
      const d = await api(`/weddings/${id}/processor-tokens`);
      setTokens(d.tokens || []);
    } catch (e) {
      setErr(e.message);
    }
  }, [id]);

  useEffect(() => { load(); }, [load]);

  async function create(e) {
    e.preventDefault();
    setErr(""); setMsg("");
    try {
      const d = await api(`/weddings/${id}/processor-tokens`, {
        method: "POST",
        body: { label: label.trim() || "Laptop processor", expires_hours: Number(hours) || 48 },
      });
      setCreated(d);
      setMsg("Token created. Copy it now — it will not be shown again.");
      load();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  async function revoke(tid) {
    if (!confirm("Revoke this processor token? Any laptop using it stops uploading immediately.")) return;
    setErr(""); setMsg("");
    try {
      await api(`/weddings/${id}/processor-tokens/${tid}`, { method: "DELETE" });
      setMsg("Token revoked.");
      load();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  const copy = (text) => navigator.clipboard?.writeText(text).then(() => setMsg("Copied token."));

  return (
    <section className="card space-y-3 lg:col-span-2">
      <div>
        <h2 className="text-xl">Laptop processor tokens</h2>
        <p className="text-xs text-mute">
          Share a temporary token so a helper&apos;s laptop can resize, face-index, and upload photos
          directly to Drive for <strong>this wedding only</strong> — without sharing your password,
          database URL, Google keys, or secret key.
        </p>
      </div>

      <form onSubmit={create} className="flex flex-wrap items-end gap-2">
        <label className="text-xs">
          Label
          <input className="input mt-1 !w-48" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={80} />
        </label>
        <label className="text-xs">
          Expires in (hours)
          <input className="input mt-1 !w-24" type="number" min={1} max={720} value={hours} onChange={(e) => setHours(e.target.value)} />
        </label>
        <button className="btn" type="submit">Create token</button>
      </form>

      {created && (
        <div className="rounded-xl border border-gold bg-gold-soft/40 p-3 space-y-2 text-sm">
          <p className="font-medium">Copy this token now (shown once):</p>
          <div className="flex flex-wrap items-center gap-2">
            <code className="break-all rounded bg-surface px-2 py-1 text-xs select-all">{created.token}</code>
            <button type="button" className="btn-ghost !px-3 !py-1 text-xs" onClick={() => copy(created.token)}>Copy</button>
            <button type="button" className="btn-ghost !px-3 !py-1 text-xs" onClick={() => setCreated(null)}>Dismiss</button>
          </div>
        </div>
      )}

      {err && <p role="alert" className="text-sm text-bad">{err}</p>}
      {msg && <p className="text-xs text-mute">{msg}</p>}

      {tokens.length > 0 && (
        <div className="divide-y divide-stone text-sm">
          {tokens.map((t) => {
            const revoked = Boolean(t.revoked_at);
            const expired = t.expires_at && new Date(t.expires_at + "Z") < new Date();
            return (
              <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <div className="min-w-0">
                  <span className="font-medium">{t.label}</span>
                  <span className="ml-2 text-xs text-mute">
                    {revoked ? "Revoked" : expired ? "Expired" : `Expires ${new Date(t.expires_at + "Z").toLocaleString()}`}
                    {t.last_used_at ? ` · Last used ${new Date(t.last_used_at + "Z").toLocaleString()}` : ""}
                  </span>
                </div>
                {!revoked && !expired && (
                  <button type="button" className="btn-ghost !px-3 !py-1 text-xs" onClick={() => revoke(t.id)}>Revoke</button>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
