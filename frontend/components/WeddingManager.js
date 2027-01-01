"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, uploadFile } from "@/lib/api";
import { Badge } from "@/components/ui";
import PhotoManager from "@/components/PhotoManager";
import ProcessorTokensPanel from "@/components/ProcessorTokensPanel";
import { GuestRequests, StatsPanel, SupportPanel } from "@/components/EventPanels";

const day = (d) => (d ? d.slice(0, 10) : "");

/** Shared by the photographer and admin routes. The backend decides what each role may touch. */
export default function WeddingManager({ id, me, backHref }) {
  const [w, setW] = useState(null);
  const [qr, setQr] = useState(null);
  const [galleryQr, setGalleryQr] = useState(null);
  const [form, setForm] = useState({});
  const [qrKey, setQrKey] = useState(0);
  const [fullKind, setFullKind] = useState(null); // "selfie" | "gallery" | null
  const [editOpen, setEditOpen] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [coverBusy, setCoverBusy] = useState(false);
  const coverInput = useRef(null);
  const isAdmin = me.permissions.includes("wedding.manage.all");

  const load = useCallback(async () => {
    try {
      const [x, q, gq] = await Promise.all([
        api(`/weddings/${id}`),
        api(`/weddings/${id}/qr?kind=selfie`),
        api(`/weddings/${id}/qr?kind=gallery`),
      ]);
      setW(x); setQr(q); setGalleryQr(gq);
      setForm({ name: x.name, bride: x.bride || "", groom: x.groom || "", venue: x.venue || "",
        wedding_date: day(x.wedding_date), welcome_message: x.welcome_message || "" });
    } catch (e) { setErr(e.message); }
  }, [id]);
  useEffect(() => { load(); }, [load]);

  async function patch(body, ok = "Saved.") {
    setErr(""); setMsg("");
    try { setW(await api(`/weddings/${id}`, { method: "PATCH", body })); setMsg(ok); } catch (e) { setErr(e.message); }
  }
  async function qrAction(kind, action, warning) {
    if (warning && !confirm(warning)) return;
    setErr(""); setMsg("");
    try {
      const res = await api(`/weddings/${id}/qr/${action}?kind=${kind}`, { method: "POST" });
      if (kind === "gallery") setGalleryQr(res);
      else setQr(res);
      setQrKey((k) => k + 1);
      load();
    } catch (e) { setErr(e.message); }
  }
  async function copy(url) { await navigator.clipboard.writeText(url); setMsg("Guest link copied."); }
  async function suspend(on) { try { setW(await api(`/weddings/${id}/${on ? "suspend" : "unsuspend"}`, { method: "POST" })); load(); } catch (e) { setErr(e.message); } }
  async function onCoverChange(file) {
    if (!file) return;
    setCoverBusy(true); setErr(""); setMsg("");
    try { setW(await uploadFile(`/weddings/${id}/cover`, file)); setMsg("Cover image updated."); }
    catch (e) { setErr(e.message); } finally { setCoverBusy(false); }
  }
  async function removeCover() {
    if (!confirm("Remove the cover image from this wedding?")) return;
    setCoverBusy(true); setErr(""); setMsg("");
    try { setW(await api(`/weddings/${id}/cover`, { method: "DELETE" })); setMsg("Cover image removed."); }
    catch (e) { setErr(e.message); } finally { setCoverBusy(false); }
  }

  if (!w) return <main className="p-6">{err ? <p role="alert" className="text-bad">{err}</p> : "Loading…"}</main>;
  const locked = w.status === "suspended" && !isAdmin;
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  return (
    <main className="mx-auto max-w-5xl px-6 py-8 space-y-6">
      <Link href={backHref} className="text-sm text-mute hover:text-ink">Back to weddings</Link>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-4xl">{w.name}</h1><Badge status={w.status} />
          <span className="text-sm text-mute">Drive folder {w.folder_name}</span>
        </div>
        <button
          type="button"
          className={editOpen ? "btn" : "btn-ghost"}
          onClick={() => setEditOpen((o) => !o)}
          aria-expanded={editOpen}
        >
          {editOpen ? "Done editing" : "Edit wedding"}
        </button>
      </div>
      {w.status === "suspended" && <p className="rounded-xl bg-bad/10 p-3 text-sm text-bad">This wedding is suspended. Guests cannot open the gallery{locked ? " and you cannot change it until an administrator lifts this" : ""}.</p>}
      {err && <p role="alert" className="text-sm text-bad">{err}</p>}
      {msg && <p role="status" className="text-sm text-ok">{msg}</p>}

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Primary workflow first: QR codes, Laptop processor tokens, Photos & status */}
        <section className="card space-y-4 lg:col-span-2">
          <h2 className="text-xl">QR codes for sharing</h2>
          <div className="grid gap-4 md:grid-cols-2">
            {[
              {
                kind: "selfie",
                title: "Selfie finder QR",
                desc: "Guests take a selfie and see only the photos they appear in.",
                info: qr,
              },
              {
                kind: "gallery",
                title: "Full gallery QR",
                desc: "Opens the whole gallery with face search, sorting, and downloads.",
                info: galleryQr,
              },
            ].map(({ kind, title, desc, info }) => (
              <div key={kind} className="rounded-xl border border-stone p-4 space-y-3">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-lg">{title}</h3>
                    <Badge status={info?.active ? "active" : "inactive"} label={info?.active ? "Active" : "Off"} />
                  </div>
                  <p className="text-xs text-mute mt-0.5">{desc}</p>
                </div>
                {info?.active ? (
                  <>
                    <div className="flex flex-col sm:flex-row items-center gap-4">
                      <img
                        src={`/api/weddings/${id}/qr.png?kind=${kind}&v=${qrKey}`}
                        alt={title}
                        className="w-36 shrink-0 rounded-xl border border-stone bg-white p-1"
                      />
                      <div className="min-w-0 flex-1 space-y-2 w-full">
                        <p className="break-all text-xs text-mute select-all">{info.url}</p>
                        <div className="flex flex-wrap gap-2">
                          <a className="btn !px-3 !py-1.5 text-xs" href={`/api/weddings/${id}/qr.png?kind=${kind}&download=1`}>Download</a>
                          <button className="btn-ghost !px-3 !py-1.5 text-xs" onClick={() => copy(info.url)}>Copy link</button>
                          <button className="btn-ghost !px-3 !py-1.5 text-xs" onClick={() => setFullKind(kind)}>Full screen</button>
                        </div>
                        <div className="flex flex-wrap gap-2 pt-1">
                          <button className="btn-ghost !px-2.5 !py-1 text-xs" onClick={() => qrAction(kind, "regenerate", `Create a new ${title}? The old link and any printed copies stop working immediately.`)}>New code</button>
                          <button className="btn-ghost !px-2.5 !py-1 text-xs" onClick={() => qrAction(kind, "revoke", `Turn off this ${title}?`)}>Turn off</button>
                        </div>
                      </div>
                    </div>
                  </>
                ) : (
                  <button className="btn !px-3 !py-1.5 text-xs" onClick={() => qrAction(kind, "regenerate")}>
                    {kind === "gallery" ? "Activate full gallery QR" : "Create selfie finder QR"}
                  </button>
                )}
              </div>
            ))}
          </div>
        </section>

        <ProcessorTokensPanel id={id} />
        <PhotoManager wedding={w} me={me} />

        {/* Secondary settings tucked behind "Edit wedding" */}
        {editOpen && (
          <>
            <section className="card space-y-3">
              <h2 className="text-xl">Details</h2>
              {[["name", "Wedding name"], ["bride", "Bride"], ["groom", "Groom"], ["venue", "Venue"]].map(([k, l]) => (
                <label key={k} className="block text-sm">{l}<input className="input mt-1" disabled={locked} value={form[k] ?? ""} onChange={set(k)} /></label>
              ))}
              <label className="block text-sm">Wedding date<input className="input mt-1" type="date" disabled={locked} value={form.wedding_date ?? ""} onChange={set("wedding_date")} /></label>
              <label className="block text-sm">Welcome message<textarea className="input mt-1" rows={3} maxLength={500} disabled={locked} value={form.welcome_message ?? ""} onChange={set("welcome_message")} /></label>
              <button className="btn" disabled={locked} onClick={() => patch(Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" && k !== "name" ? null : v])))}>Save details</button>
              <div className="border-t border-stone pt-3 space-y-2">
                <div className="text-sm font-medium">Cover image</div>
                {w.cover_url ? (
                  <img src={w.cover_url} alt="Wedding cover" className="h-44 w-full rounded-xl border border-stone object-cover" />
                ) : (
                  <div className="grid h-28 place-items-center rounded-xl border border-dashed border-stone text-xs text-mute">
                    No cover image set
                  </div>
                )}
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn-ghost" disabled={locked || coverBusy} onClick={() => coverInput.current.click()}>
                    {coverBusy ? "Uploading…" : w.cover_url ? "Change cover" : "Upload cover"}
                  </button>
                  {w.cover_url && (
                    <button type="button" className="btn-ghost text-bad" disabled={locked || coverBusy} onClick={removeCover}>
                      Remove
                    </button>
                  )}
                  <input
                    ref={coverInput}
                    type="file"
                    accept="image/*,.heic,.heif,.avif"
                    className="hidden"
                    onChange={(e) => { onCoverChange(e.target.files[0]); e.target.value = ""; }}
                  />
                </div>
                <label className="flex items-center gap-2 pt-1 text-sm">
                  <input
                    type="checkbox"
                    disabled={locked}
                    checked={w.show_studio_logo !== false}
                    onChange={(e) => patch({ show_studio_logo: e.target.checked })}
                  />
                  Show studio logo on cover page
                </label>
                {me.role === "photographer" && (
                  <p className="text-xs text-mute">
                    Manage your studio logo and name in <Link href="/settings" className="underline text-gold">Settings</Link>.
                  </p>
                )}
              </div>
            </section>

            <section className="card space-y-3">
              <h2 className="text-xl">Event settings</h2>
              <div className="grid gap-4">
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={locked} checked={w.guest_access_enabled} onChange={(e) => patch({ guest_access_enabled: e.target.checked })} />Guests can open the gallery</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={locked} checked={w.allow_original_download} onChange={(e) => patch({ allow_original_download: e.target.checked })} />Guests can download original-resolution photos</label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" disabled={locked} checked={Boolean(w.allow_guest_browse_all)} onChange={(e) => patch({ allow_guest_browse_all: e.target.checked })} />Also show &ldquo;All photos&rdquo; tab on the Selfie finder QR (Full gallery QR always shows all photos)</label>
                <label className="text-sm">Gallery closes on<input className="input mt-1" type="date" disabled={locked} value={day(w.expires_at)} onChange={(e) => e.target.value && patch({ expires_on: e.target.value })} /></label>
                <label className="text-sm">Keep photos for (days)<input className="input mt-1" type="number" min={1} max={3650} disabled={locked} defaultValue={w.retention_days} onBlur={(e) => Number(e.target.value) !== w.retention_days && patch({ retention_days: Number(e.target.value) })} /></label>
              </div>
              <label className="block text-sm">Matching strictness (higher gives fewer, surer matches; default 0.363)
                <input className="input mt-1 !w-32" type="number" step="0.01" min="0.2" max="0.8" disabled={locked} defaultValue={w.match_threshold ?? ""} placeholder="0.363"
                  onBlur={(e) => patch({ match_threshold: e.target.value === "" ? null : Number(e.target.value) })} /></label>
              <div className="flex flex-wrap gap-2 pt-2">
                {w.status !== "suspended" && (w.status === "active"
                  ? <><button className="btn-ghost" onClick={() => patch({ status: "inactive" }, "Event paused.")}>Pause event</button>
                      <button className="btn-ghost" onClick={() => confirm("Close this event? Guests will no longer see the gallery.") && patch({ status: "closed" }, "Event closed.")}>Close event</button></>
                  : <button className="btn-ghost" onClick={() => patch({ status: "active" }, "Event is active.")}>Make active</button>)}
                {isAdmin && (w.status === "suspended"
                  ? <button className="btn-ghost" onClick={() => suspend(false)}>Lift suspension</button>
                  : <button className="btn-ghost" onClick={() => confirm("Suspend this wedding? Guests and the photographer lose access until you lift it.") && suspend(true)}>Suspend</button>)}
              </div>
              <div className="border-t border-stone pt-3 text-sm">
                <p className="text-mute">Face data: {w.biometrics_purged_at ? "deleted. Guest photo search is off for this wedding." : "stored securely until the gallery closes, then deleted automatically."}</p>
                {!w.biometrics_purged_at && <button className="btn-ghost mt-2" disabled={locked} onClick={async () => { if (confirm("Delete all face data for this wedding now? Guests will no longer be able to search. This cannot be undone.")) { try { await api(`/weddings/${id}/biometrics/purge`, { method: "POST" }); load(); } catch (e) { setErr(e.message); } } }}>Delete face data now</button>}
              </div>
            </section>
          </>
        )}

        <StatsPanel id={id} />
        <GuestRequests id={id} />
        {me.role === "photographer" && <SupportPanel id={id} />}
      </div>

      {fullKind && (fullKind === "gallery" ? galleryQr?.active : qr?.active) && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-surface p-6" role="dialog" aria-label="QR code full screen">
          <div className="text-center">
            <h2 className="text-3xl mb-1">{w.name}</h2>
            <p className="text-mute mb-6">
              {fullKind === "gallery" ? "Scan to browse & filter the full gallery" : "Scan to find your photos"}
            </p>
            <img src={`/api/weddings/${id}/qr.png?kind=${fullKind}&v=${qrKey}`} alt="Guest QR code" className="mx-auto w-[min(80vw,70vh)] rounded-xl bg-white p-2" />
            <button className="btn-ghost mt-6" onClick={() => setFullKind(null)} autoFocus>Close</button>
          </div>
        </div>
      )}
    </main>
  );
}
