"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, uploadFiles } from "@/lib/api";
import { Badge, fmtDate } from "@/components/ui";

const LABEL = {
  pending: "Saving to storage",
  uploaded: "Waiting for face search",
  processed: "Ready for guests",
  failed: "Needs attention",
};
const FAILED_TAB = "failed_uploads";
const BATCH = 3;
const BATCH_MAX_BYTES = 25 * 1024 * 1024; // Gentle batches keep peak RAM well under 512 MB on free hosting

function fmtSize(bytes) {
  if (bytes >= 1e6) return `${(bytes / 1e6).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1e3))} KB`;
}

function batchFiles(files) {
  const batches = [];
  let current = [];
  let currentBytes = 0;
  for (const f of files) {
    if (
      current.length &&
      (current.length >= BATCH || currentBytes + f.size > BATCH_MAX_BYTES)
    ) {
      batches.push(current);
      current = [];
      currentBytes = 0;
    }
    current.push(f);
    currentBytes += f.size;
  }
  if (current.length) batches.push(current);
  return batches;
}

export default function PhotoManager({ wedding, me }) {
  const id = wedding.id;
  const [access, setAccess] = useState(null);
  const [data, setData] = useState(null);
  const [filter, setFilter] = useState("");
  const [limit, setLimit] = useState(60);
  const [prog, setProg] = useState(null);
  const [report, setReport] = useState(null);
  const [failedUploads, setFailedUploads] = useState([]);
  const [err, setErr] = useState("");
  const [drag, setDrag] = useState(false);
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState(4);
  const input = useRef(null);
  const nextFailedId = useRef(1);
  const canSelfGrant = me.permissions.includes("support.self_grant");

  const loadAccess = useCallback(
    () =>
      api(`/weddings/${id}/photo-access`)
        .then(setAccess)
        .catch((e) => setErr(e.message)),
    [id],
  );
  const loadPhotos = useCallback(async () => {
    try {
      const statusQuery =
        filter && filter !== FAILED_TAB ? `&status=${filter}` : "";
      setData(
        await api(`/weddings/${id}/photos?limit=${limit}${statusQuery}`),
      );
    } catch (e) {
      if (e.status === 404) loadAccess();
      else setErr(e.message);
    }
  }, [id, limit, filter, loadAccess]);

  useEffect(() => {
    loadAccess();
  }, [loadAccess]);
  useEffect(() => {
    if (!access?.level) return;
    loadPhotos();
    const t = setInterval(() => {
      if (!document.hidden) loadPhotos();
    }, 5000); // live status
    return () => clearInterval(t);
  }, [access, loadPhotos]);

  async function send(list) {
    const files = [...list];
    if (!files.length || prog) return;
    setErr("");
    setReport(null);
    const sum = { queued: 0, duplicate: 0, failed: [] };
    const newFailures = [];
    const pushFailure = (file, why) => {
      const entry = {
        id: nextFailedId.current++,
        file,
        filename: file.name,
        size: file.size,
        reason: why || "Upload failed.",
      };
      newFailures.push(entry);
      sum.failed.push(`${file.name}: ${entry.reason}`);
    };
    const batches = batchFiles(files);
    let sent = 0;
    for (let bi = 0; bi < batches.length; bi++) {
      const batch = batches[bi];
      setProg({
        pct: (sent / files.length) * 100,
        label: `Uploading ${sent + batch.length} of ${files.length}`,
      });
      try {
        const r = await uploadFiles(`weddings/${id}/photos`, batch, (p) =>
          setProg({
            pct: ((sent + p * batch.length) / files.length) * 100,
            label: `Uploading ${sent + batch.length} of ${files.length}`,
          }),
        );
        r.results.forEach((x, idx) => {
          if (x.status === "queued") sum.queued++;
          else if (x.status === "duplicate") sum.duplicate++;
          else pushFailure(batch[idx], x.reason);
        });
      } catch (e) {
        const why = e.message || "Upload failed.";
        setErr(why);
        batch.forEach((f) => pushFailure(f, why));
        // Stop immediately on auth/closed/suspended errors and keep remaining files for retry.
        if (e.status === 401 || e.status === 403 || e.status === 409) {
          for (let rest = bi + 1; rest < batches.length; rest++) {
            batches[rest].forEach((f) => pushFailure(f, why));
          }
          break;
        }
      }
      sent += batch.length;
    }
    if (newFailures.length) {
      setFailedUploads((prev) => [...prev, ...newFailures]);
    }
    setProg(null);
    setReport(sum);
    loadPhotos();
  }
  function retryFailed(entry) {
    if (prog) return;
    setFailedUploads((prev) => prev.filter((x) => x.id !== entry.id));
    send([entry.file]);
  }
  function retryAllFailed() {
    if (prog || !failedUploads.length) return;
    const files = failedUploads.map((x) => x.file);
    setFailedUploads([]);
    send(files);
  }
  function removeFailed(entryId) {
    setFailedUploads((prev) => prev.filter((x) => x.id !== entryId));
  }
  function clearFailed() {
    setFailedUploads([]);
  }
  async function act(p, kind) {
    if (
      kind === "delete" &&
      !confirm(
        `Delete ${p.filename}? It is removed from storage and from face search.`,
      )
    )
      return;
    try {
      await api(
        `/weddings/${id}/photos/${p.id}${kind === "delete" ? "" : "/retry"}`,
        { method: kind === "delete" ? "DELETE" : "POST" },
      );
      loadPhotos();
    } catch (e) {
      setErr(e.message);
    }
  }
  async function requestAccess(e) {
    e.preventDefault();
    setErr("");
    try {
      await api(`/weddings/${id}/support-access`, {
        method: "POST",
        body: { reason, hours: Number(hours) },
      });
      setReason("");
      loadAccess();
    } catch (ex) {
      setErr(ex.message);
    }
  }

  if (!access) return null;
  if (!access.level)
    return (
      <section className="card space-y-3 lg:col-span-2">
        <h2 className="text-xl">Photos</h2>
        <p className="text-sm text-mute">
          Wedding photos are private. Staff can only open them with access the
          photographer grants, or, for administrators, a recorded operational
          reason that the photographer can see.
        </p>
        {canSelfGrant && (
          <form
            onSubmit={requestAccess}
            className="grid gap-2 md:grid-cols-[1fr_8rem_auto]"
          >
            <input
              className="input"
              required
              minLength={10}
              placeholder="Reason (at least 10 characters)"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
            <select
              className="input"
              value={hours}
              onChange={(e) => setHours(e.target.value)}
            >
              {[1, 4, 24, 72].map((h) => (
                <option key={h} value={h}>
                  {h} hours
                </option>
              ))}
            </select>
            <button className="btn">Open with a reason</button>
          </form>
        )}
        {err && (
          <p role="alert" className="text-sm text-bad">
            {err}
          </p>
        )}
      </section>
    );

  const counts = data?.counts || {};
  const pending = (counts.pending || 0) + (counts.uploaded || 0);
  return (
    <section className="card space-y-4 lg:col-span-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl">Photos</h2>
        <span className="text-xs text-mute">
          {access.level === "grant"
            ? `Support access until ${fmtDate(access.grant_expires_at)} · `
            : ""}
          Updates every 5 seconds
        </span>
      </div>
      {wedding.status === "closed" && (
        <p className="text-sm text-warn">
          This event is closed. Reopen it to upload more photos.
        </p>
      )}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          send(e.dataTransfer.files);
        }}
        className={`rounded-2xl border-2 border-dashed p-8 text-center ${drag ? "border-gold bg-gold-soft" : "border-stone"}`}
      >
        <p className="font-serif text-xl">Drop photos here</p>
        <p className="mt-1 text-xs text-mute">
          JPG, JPEG, PNG, WebP, HEIC, HEIF and AVIF supported
        </p>
        <p className="mt-1 text-sm text-mute">or</p>
        <button
          className="btn mt-2"
          onClick={() => input.current.click()}
          disabled={!!prog}
        >
          Choose photos
        </button>
        <input
          ref={input}
          type="file"
          multiple
          accept=".jpg,.jpeg,.png,.webp,.heic,.heif,.avif,image/jpeg,image/png,image/webp,image/heic,image/heif,image/avif"
          className="hidden"
          onChange={(e) => {
            send(e.target.files);
            e.target.value = "";
          }}
        />{" "}
        {prog && (
          <div className="mx-auto mt-4 max-w-sm" role="status">
            <div className="h-2 overflow-hidden rounded-full bg-stone">
              <div
                className="h-full bg-gold transition-all"
                style={{ width: `${prog.pct}%` }}
              />
            </div>
            <p className="mt-1 text-xs text-mute">{prog.label}</p>
          </div>
        )}
      </div>
      {report && (
        <div role="status" className="rounded-xl bg-gold-soft p-3 text-sm">
          {report.queued} added
          {report.duplicate ? `, ${report.duplicate} already uploaded` : ""}
          {report.failed.length ? (
            <>
              , <span className="text-bad">{report.failed.length} failed.</span>{" "}
              <button
                type="button"
                className="underline text-bad"
                onClick={() => setFilter(FAILED_TAB)}
              >
                View failed uploads
              </button>
            </>
          ) : (
            "."
          )}
          {report.failed.slice(0, 5).map((r, idx) => (
            <div key={`${idx}-${r}`} className="text-bad">
              {r}
            </div>
          ))}
        </div>
      )}
      {err && (
        <p role="alert" className="text-sm text-bad">
          {err}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <button
          className={`btn-ghost ${!filter ? "bg-stone" : ""}`}
          onClick={() => setFilter("")}
        >
          All ({Object.values(counts).reduce((a, b) => a + b, 0)})
        </button>
        {Object.keys(LABEL).map((s) => (
          <button
            key={s}
            className={`btn-ghost ${filter === s ? "bg-stone" : ""}`}
            onClick={() => setFilter(s)}
          >
            {LABEL[s]} ({counts[s] || 0})
          </button>
        ))}
        <button
          className={`btn-ghost ${filter === FAILED_TAB ? "bg-stone" : ""} ${failedUploads.length ? "text-bad" : ""}`}
          onClick={() => setFilter(FAILED_TAB)}
        >
          Failed uploads ({failedUploads.length})
        </button>
        {pending > 0 && (
          <span className="text-mute">· {pending} still being processed</span>
        )}
        <button
          type="button"
          className="btn-ghost ml-auto !px-3 !py-1.5 text-xs"
          onClick={() => loadPhotos()}
        >
          ↻ Refresh
        </button>
      </div>

      {filter === FAILED_TAB ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-mute">
              Photos that failed to upload or were rejected. Kept in this tab
              until retried or cleared (refreshing the page clears local files).
            </p>
            {failedUploads.length > 0 && (
              <div className="flex gap-2">
                <button
                  className="btn !px-3 !py-1.5 text-xs"
                  disabled={!!prog}
                  onClick={retryAllFailed}
                >
                  Retry all ({failedUploads.length})
                </button>
                <button
                  className="btn-ghost !px-3 !py-1.5 text-xs"
                  disabled={!!prog}
                  onClick={clearFailed}
                >
                  Clear list
                </button>
              </div>
            )}
          </div>
          {failedUploads.length === 0 ? (
            <p className="py-6 text-center text-sm text-mute">
              No failed uploads.
            </p>
          ) : (
            <div className="divide-y divide-stone rounded-xl border border-stone">
              {failedUploads.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-wrap items-center justify-between gap-3 p-3 text-sm"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-baseline gap-2">
                      <span className="truncate font-medium" title={item.filename}>
                        {item.filename}
                      </span>
                      <span className="text-xs text-mute">
                        {fmtSize(item.size)}
                      </span>
                    </div>
                    <div className="text-xs text-bad">{item.reason}</div>
                  </div>
                  <div className="flex shrink-0 gap-2">
                    <button
                      className="btn-ghost !px-3 !py-1 text-xs"
                      disabled={!!prog}
                      onClick={() => retryFailed(item)}
                    >
                      Retry
                    </button>
                    <button
                      className="btn-ghost !px-3 !py-1 text-xs text-mute"
                      disabled={!!prog}
                      onClick={() => removeFailed(item.id)}
                    >
                      Remove
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-5">
            {data?.items.map((p) => (
              <div
                key={p.id}
                className="overflow-hidden rounded-xl border border-stone"
              >
                <a
                  href={`/api/weddings/${id}/photos/${p.id}/original`}
                  target="_blank"
                  rel="noreferrer"
                  title="Open original"
                >
                  <img
                    src={`/api/weddings/${id}/photos/${p.id}/thumb`}
                    alt={p.filename}
                    loading="lazy"
                    className="aspect-square w-full bg-stone object-cover"
                  />
                </a>
                <div className="space-y-1 p-2 text-xs">
                  <div className="truncate" title={p.filename}>
                    {p.filename}
                  </div>
                  <Badge status={p.status} label={LABEL[p.status]} />
                  {p.status === "processed" && (
                    <span className="ml-1 text-mute">{p.faces_count} faces</span>
                  )}
                  {p.note && (
                    <div className="text-bad" title={p.note}>
                      {p.note.slice(0, 80)}
                    </div>
                  )}
                  <div className="flex gap-1 pt-1">
                    {p.status === "failed" && (
                      <button
                        className="btn-ghost !px-2 !py-0.5 text-xs"
                        onClick={() => act(p, "retry")}
                      >
                        Retry
                      </button>
                    )}
                    <button
                      className="btn-ghost !px-2 !py-0.5 text-xs"
                      onClick={() => act(p, "delete")}
                    >
                      Delete
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
          {data && !data.items.length && (
            <p className="py-6 text-center text-sm text-mute">No photos yet.</p>
          )}
          {data && data.total > data.items.length && (
            <button className="btn-ghost" onClick={() => setLimit(limit + 60)}>
              Show more ({data.total - data.items.length} left)
            </button>
          )}
        </>
      )}
    </section>
  );
}
