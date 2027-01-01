"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";

const MAX_ZIP = 50;
const PAGE_SIZE = 60;
const SORTS = [
  { id: "newest", label: "Newest first", hint: "Latest photos first" },
  { id: "oldest", label: "Oldest first", hint: "Earliest photos first" },
  { id: "most_faces", label: "Most people", hint: "Group shots first" },
  { id: "fewest_faces", label: "Fewest people", hint: "Solo & scenery first" },
];

/** Resize the selfie in the browser: faster upload, and we never need the full-size image. */
async function shrink(file, max = 1024) {
  const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    const k = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    return await new Promise((ok, no) => c.toBlob((b) => (b ? ok(b) : no(new Error("resize"))), "image/jpeg", 0.9));
  } finally {
    bmp.close?.();
  }
}

function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}

function fmtTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso.endsWith("Z") ? iso : `${iso}Z`).toLocaleString(undefined, {
      month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
    });
  } catch {
    return "";
  }
}

function Shell({ children, wide }) {
  return <main className={`min-h-dvh mx-auto flex ${wide ? "max-w-5xl" : "max-w-md"} flex-col px-5 py-8`}>{children}</main>;
}

export default function GuestPage() {
  const { token } = useParams();
  const [w, setW] = useState(null);
  const [fatal, setFatal] = useState("");
  const [step, setStep] = useState("welcome"); // welcome | consent | selfie | searching | results
  const [notice, setNotice] = useState(null);
  const [agree, setAgree] = useState(false);
  const [problem, setProblem] = useState("");
  const [res, setRes] = useState(null); // selfie face-search results
  const [people, setPeople] = useState([]);
  const [peopleLoaded, setPeopleLoaded] = useState(false);
  const [showAllPeople, setShowAllPeople] = useState(false);
  const [selectedPerson, setSelectedPerson] = useState(null); // { id, count, avatar_url }
  const [allData, setAllData] = useState({ items: [], total: 0, loaded: false, loading: false });
  const [sort, setSort] = useState("newest");
  const [sortOpen, setSortOpen] = useState(false);
  const [tab, setTab] = useState("face"); // all | person | face
  const [sel, setSel] = useState(new Set());
  const [orig, setOrig] = useState(false);
  const [view, setView] = useState(null);
  const [swipeX, setSwipeX] = useState(0);
  const [busy, setBusy] = useState(false);
  const cam = useRef(null), pick = useRef(null), sortRef = useRef(null);
  const sentinelRef = useRef(null), pendingNextRef = useRef(null);
  const touchStartRef = useRef(null);

  useEffect(() => {
    api(`/guest/${token}`).then((info) => {
      setW(info);
      setOrig(Boolean(info.original_allowed));
      if (info.mode === "gallery") setTab("all");
    }).catch((e) => setFatal(e.message));
  }, [token]);

  // Close sort dropdown on outside click.
  useEffect(() => {
    if (!sortOpen) return;
    const onDown = (e) => {
      if (sortRef.current && !sortRef.current.contains(e.target)) setSortOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    return () => window.removeEventListener("mousedown", onDown);
  }, [sortOpen]);

  const loadPeople = useCallback(async () => {
    if (peopleLoaded) return;
    try {
      const d = await api(`/guest/${token}/people`);
      setPeople(d.people || []);
      setPeopleLoaded(true);
    } catch {
      setPeopleLoaded(true);
    }
  }, [token, peopleLoaded]);

  const loadPhotos = useCallback(async (offset = 0, activeSort = sort, person = tab === "person" ? selectedPerson : null) => {
    setAllData((prev) => ({ ...prev, loading: true }));
    setProblem("");
    try {
      const qs = new URLSearchParams({ offset: String(offset), limit: String(PAGE_SIZE), sort: activeSort });
      const path = person
        ? `/guest/${token}/people/${person.id}/photos?${qs.toString()}`
        : `/guest/${token}/photos?${qs.toString()}`;
      const d = await api(path);
      setAllData((prev) => ({
        items: offset === 0 ? d.items : [...prev.items, ...d.items.filter((x) => !prev.items.some((p) => p.photo_id === x.photo_id))],
        total: d.total,
        loaded: true,
        loading: false,
      }));
      if (d.original_allowed !== undefined && offset === 0 && !res) {
        setOrig(Boolean(d.original_allowed));
      }
    } catch (e) {
      setProblem(e.message);
      setAllData((prev) => ({ ...prev, loading: false }));
    }
  }, [token, sort, tab, selectedPerson, res]);

  // Load People strip + photos whenever viewing All photos or a Person collection.
  useEffect(() => {
    if (step !== "results") return;
    const browseAllowed = res ? res.browse_all_allowed : w?.browse_all_allowed;
    if (browseAllowed && !peopleLoaded) loadPeople();
    if ((tab === "all" || tab === "person") && browseAllowed) {
      loadPhotos(0, sort, tab === "person" ? selectedPerson : null);
    }
  }, [step, tab, sort, selectedPerson, res, w?.browse_all_allowed, peopleLoaded, loadPeople, loadPhotos]);

  const visibleItems = useMemo(() => {
    if (tab === "all" || tab === "person") return allData.items;
    const list = [...(res?.results || [])];
    if (sort === "newest") list.sort((a, b) => (b.taken_at || "").localeCompare(a.taken_at || ""));
    else if (sort === "oldest") list.sort((a, b) => (a.taken_at || "").localeCompare(b.taken_at || ""));
    else if (sort === "most_faces") list.sort((a, b) => (b.faces_count || 0) - (a.faces_count || 0));
    else if (sort === "fewest_faces") list.sort((a, b) => (a.faces_count || 0) - (b.faces_count || 0));
    return list;
  }, [tab, res, allData.items, sort]);

  // Shared selection basket across All photos, People, and Face matches.
  const itemById = useMemo(() => {
    const m = new Map();
    for (const list of [res?.results || [], allData.items]) {
      for (const item of list) {
        if (!m.has(item.photo_id)) m.set(item.photo_id, item);
      }
    }
    return m;
  }, [res, allData.items]);

  const hasMore = (tab === "all" || tab === "person") && allData.loaded && allData.items.length < allData.total;

  // Auto-advance lightbox when a requested next page finishes loading.
  useEffect(() => {
    if (pendingNextRef.current === null) return;
    if (allData.items.length > pendingNextRef.current) {
      setView(pendingNextRef.current);
      pendingNextRef.current = null;
    } else if (!allData.loading) {
      pendingNextRef.current = null;
    }
  }, [allData.items.length, allData.loading]);

  // Infinite scroll: automatically load more photos when nearing the bottom of the grid.
  useEffect(() => {
    if (!hasMore || allData.loading || !sentinelRef.current) return;
    const obs = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && !allData.loading) {
          loadPhotos(allData.items.length, sort, tab === "person" ? selectedPerson : null);
        }
      },
      { rootMargin: "320px" }
    );
    obs.observe(sentinelRef.current);
    return () => obs.disconnect();
  }, [hasMore, allData.loading, allData.items.length, sort, tab, selectedPerson, loadPhotos]);

  const goPrev = useCallback(() => {
    setView((v) => (v !== null && v > 0 ? v - 1 : v));
  }, []);

  const goNext = useCallback(() => {
    if (view === null) return;
    if (view < visibleItems.length - 1) {
      setView(view + 1);
      // Prefetch next page in the background when close to the end.
      if (hasMore && !allData.loading && view >= visibleItems.length - 4) {
        loadPhotos(allData.items.length, sort, tab === "person" ? selectedPerson : null);
      }
      return;
    }
    if (hasMore) {
      pendingNextRef.current = visibleItems.length;
      if (!allData.loading) {
        loadPhotos(allData.items.length, sort, tab === "person" ? selectedPerson : null);
      }
    }
  }, [view, visibleItems.length, hasMore, allData.loading, allData.items.length, sort, tab, selectedPerson, loadPhotos]);

  useEffect(() => {
    if (view === null) return;
    const onKey = (e) => {
      if (e.key === "Escape") setView(null);
      if (e.key === "ArrowRight") goNext();
      if (e.key === "ArrowLeft") goPrev();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [view, goNext, goPrev]);

  async function openConsent() {
    setProblem("");
    try { setNotice(await api(`/guest/${token}/privacy`)); setStep("consent"); } catch (e) { setProblem(e.message); }
  }

  function openGallery() {
    setProblem("");
    setSelectedPerson(null);
    setTab("all");
    setStep("results");
  }

  function pickPerson(person) {
    setView(null);
    if (selectedPerson?.id === person.id && tab === "person") {
      setSelectedPerson(null);
      setTab("all");
    } else {
      setSelectedPerson(person);
      setTab("person");
    }
  }

  async function search(file) {
    if (!file) return;
    setProblem(""); setStep("searching");
    try {
      let body = file;
      let contentType = file.type || "application/octet-stream";
      try {
        body = await shrink(file);
        contentType = "image/jpeg";
      } catch {}
      const r = await fetch(`/api/guest/${token}/search`, {
        method: "POST",
        headers: { "Content-Type": contentType, "X-Consent-Version": notice.version },
        body,
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : "Something went wrong. Please try again.");
      setRes(d);
      setSelectedPerson(null);
      setOrig(Boolean(d.original_allowed));
      setTab("face");
      setStep("results");
    } catch (e) { setProblem(e.message); setStep("selfie"); }
  }

  const toggle = (id) => setSel((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const chosen = [...sel].map((id) => itemById.get(id)).filter(Boolean);
  const allVisibleSelected = visibleItems.length > 0 && visibleItems.every((x) => sel.has(x.photo_id));
  const toggleAllVisible = () => {
    setSel((prev) => {
      const n = new Set(prev);
      if (allVisibleSelected) visibleItems.forEach((x) => n.delete(x.photo_id));
      else visibleItems.forEach((x) => n.add(x.photo_id));
      return n;
    });
  };
  const currentSortLabel = SORTS.find((s) => s.id === sort)?.label || "Newest first";

  async function download(items) {
    setBusy(true); setProblem("");
    try {
      if (items.length === 1) {
        const a = document.createElement("a");
        a.href = orig ? items[0].download_url.replace("kind=download", "kind=original") : items[0].download_url;
        document.body.appendChild(a); a.click(); a.remove();
      } else {
        const r = await fetch(`/api/guest/${token}/zip`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: items.slice(0, MAX_ZIP).map((x) => ({ id: x.photo_id, exp: x.exp, sig: x.sig })), original: orig }),
        });
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Download failed. Please try again.");
        saveBlob(await r.blob(), "wedding-photos.zip");
      }
    } catch (e) { setProblem(e.message); } finally { setBusy(false); }
  }

  if (fatal) return (
    <main className="min-h-dvh grid place-items-center px-6 text-center">
      <div><h1 className="text-3xl">We can’t open this gallery</h1><p className="mt-3 text-mute">{fatal}</p></div>
    </main>
  );
  if (!w) return <main className="min-h-dvh grid place-items-center text-mute">Loading…</main>;

  const names = [w.bride, w.groom].filter(Boolean).join(" and ");
  const err = problem ? <p role="alert" className="mt-4 rounded-xl bg-bad/10 p-3 text-sm text-bad">{problem}</p> : null;
  const origAllowed = res ? res.original_allowed : w.original_allowed;
  const browseAllowed = res ? res.browse_all_allowed : w.browse_all_allowed;
  const isGalleryQr = w.mode === "gallery";
  const shownPeople = showAllPeople ? people : people.slice(0, 12);

  if (step === "welcome") return (
    <Shell><div className="my-auto text-center">
      {w.cover_url && (
        <div className="relative mb-6 overflow-hidden rounded-3xl border border-stone shadow-sm">
          <img src={w.cover_url} alt={w.name} className="aspect-[4/3] w-full object-cover" />
          <div className="pointer-events-none absolute inset-x-0 bottom-0 h-20 bg-gradient-to-t from-black/45 to-transparent" />
        </div>
      )}
      {(w.studio_logo_url || w.studio_name) && (
        <div className="mb-4 flex flex-col items-center gap-1.5">
          {w.studio_logo_url && (
            <img src={w.studio_logo_url} alt={w.studio_name || "Studio logo"} className="h-14 w-auto max-w-[180px] object-contain" />
          )}
          {w.studio_name && <p className="text-xs uppercase tracking-[0.18em] text-mute">{w.studio_name}</p>}
        </div>
      )}
      <p className="text-sm text-gold">{w.wedding_date ? new Date(w.wedding_date).toLocaleDateString(undefined, { dateStyle: "long" }) : "Wedding gallery"}</p>
      <h1 className="mt-3 text-5xl leading-tight">{w.name}</h1>
      {names && names !== w.name && <p className="mt-3 font-serif text-xl text-mute">{names}</p>}
      {w.venue && <p className="mt-1 text-sm text-mute">{w.venue}</p>}
      <p className="mt-8 text-lg leading-relaxed">
        {w.welcome_message || (isGalleryQr
          ? `Browse all ${w.photo_count ? `${w.photo_count} ` : ""}wedding photos grouped by people, sorted your way.`
          : "Take a selfie and we’ll find the photos you appear in.")}
      </p>
      {isGalleryQr ? (
        <>
          <button className="btn mt-10 w-full py-4 text-base" onClick={openGallery}>
            Open full gallery{w.photo_count ? ` (${w.photo_count})` : ""}
          </button>
          {w.search_available && (
            <button className="btn-ghost mt-3 w-full py-3" onClick={openConsent}>Search with my face</button>
          )}
        </>
      ) : (
        <>
          {w.search_available
            ? <button className="btn mt-10 w-full py-4 text-base" onClick={openConsent}>Find my photos</button>
            : <p className="mt-10 text-sm text-mute">Photo search is no longer available for this wedding.</p>}
          {w.browse_all_allowed && (
            <button className="btn-ghost mt-3 w-full py-3" onClick={openGallery}>Browse all photos</button>
          )}
        </>
      )}
      {err}
    </div></Shell>
  );

  if (step === "consent") return (
    <Shell><h1 className="text-3xl">{notice.title}</h1>
      <ul className="mt-5 space-y-3 text-[15px] leading-relaxed">{notice.points.map((p) => <li key={p} className="flex gap-2"><span className="text-gold">•</span><span>{p}</span></li>)}</ul>
      <label className="mt-6 flex items-start gap-3 rounded-xl bg-surface border border-stone p-4 text-sm">
        <input type="checkbox" className="mt-1 h-5 w-5" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
        <span>I’ve read this and agree to my selfie being checked against this wedding’s photos.</span></label>
      <button className="btn mt-4 w-full py-4 text-base" disabled={!agree} onClick={() => setStep("selfie")}>Continue</button>
      <button className="btn-ghost mt-3 w-full py-3" onClick={() => setStep(isGalleryQr ? "results" : "welcome")}>
        {isGalleryQr ? "Back to gallery" : "No thanks"}
      </button>
    </Shell>
  );

  if (step === "selfie" || step === "searching") return (
    <Shell><div className="my-auto text-center">
      {step === "searching" ? (
        <div role="status" aria-live="polite"><div className="mx-auto h-10 w-10 animate-spin rounded-full border-4 border-stone border-t-gold" />
          <h1 className="mt-6 text-3xl">Looking for your photos…</h1><p className="mt-2 text-mute">This usually takes a few seconds.</p></div>
      ) : (
        <>
          <h1 className="text-3xl">Take a selfie</h1>
          <p className="mt-3 text-mute">Face the light, take off sunglasses, and make sure only you are in the picture.</p>
          <button className="btn mt-8 w-full py-4 text-base" onClick={() => cam.current.click()}>Take a selfie</button>
          <button className="btn-ghost mt-3 w-full py-3" onClick={() => pick.current.click()}>Choose a photo of myself</button>
          <input ref={cam} type="file" accept="image/*" capture="user" className="hidden" onChange={(e) => { search(e.target.files[0]); e.target.value = ""; }} />
          <input ref={pick} type="file" accept="image/*" className="hidden" onChange={(e) => { search(e.target.files[0]); e.target.value = ""; }} />
          {w.browse_all_allowed && (
            <button className="mt-5 text-sm text-mute underline hover:text-ink" onClick={openGallery}>
              Or browse all event photos
            </button>
          )}
          {err}
        </>
      )}
    </div></Shell>
  );

  const heading = tab === "person" && selectedPerson
    ? `Photos with this person`
    : tab === "all"
      ? w.name
      : (res?.count ? `We found ${res.count} photo${res.count === 1 ? "" : "s"} that may show you` : "We didn’t find any face matches yet");

  const subheading = tab === "person" && selectedPerson
    ? `${selectedPerson.count} photo${selectedPerson.count === 1 ? "" : "s"} · Tap to select and download.`
    : tab === "all"
      ? `${allData.loaded ? `${allData.total} photo${allData.total === 1 ? "" : "s"}` : "Loading…"} · Tap a face above or select photos below.`
      : (res?.count ? "These are possible matches, so a few may not be you." : "Try a clearer selfie or tap a person above.");

  return (
    <Shell wide>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-3xl">{heading}</h1>
          <p className="mt-1 text-sm text-mute">{subheading}</p>
        </div>
        {w.search_available && (
          <button
            className="btn-ghost"
            onClick={() => {
              setProblem("");
              if (notice) setStep("selfie");
              else openConsent();
            }}
          >
            {res ? "Search another face" : "Search with face"}
          </button>
        )}
      </div>

      {/* Google Photos-style People collections (most photos first) */}
      {browseAllowed && people.length > 0 && (
        <section className="mt-5">
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-lg">People</h2>
            {people.length > 12 && (
              <button
                type="button"
                className="text-xs text-gold hover:underline"
                onClick={() => setShowAllPeople((s) => !s)}
              >
                {showAllPeople ? "Show fewer" : `View all (${people.length})`}
              </button>
            )}
          </div>
          <div className={`flex gap-3 ${showAllPeople ? "flex-wrap" : "overflow-x-auto pb-2"}`}>
            {shownPeople.map((person) => {
              const active = tab === "person" && selectedPerson?.id === person.id;
              return (
                <button
                  key={person.id}
                  type="button"
                  onClick={() => pickPerson(person)}
                  className="group flex shrink-0 flex-col items-center gap-1.5 focus:outline-none"
                  aria-pressed={active}
                >
                  <span
                    className={`relative h-16 w-16 overflow-hidden rounded-full border-2 transition ${
                      active ? "border-gold ring-2 ring-gold/40" : "border-stone group-hover:border-gold"
                    }`}
                  >
                    <img
                      src={person.avatar_url}
                      alt={`${person.count} photos`}
                      loading="lazy"
                      className="h-full w-full object-cover"
                    />
                  </span>
                  <span className={`text-xs ${active ? "font-medium text-gold" : "text-mute"}`}>
                    {person.count} {person.count === 1 ? "photo" : "photos"}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* Tabs (when switching between All, selected Person, and Selfie matches) */}
      {(res || selectedPerson) && (
        <div className="mt-4 flex flex-wrap gap-2 text-sm">
          {browseAllowed && (
            <button
              className={`btn-ghost ${tab === "all" ? "bg-stone font-medium" : ""}`}
              onClick={() => { setSelectedPerson(null); setTab("all"); setView(null); }}
            >
              All photos{w.photo_count ? ` (${w.photo_count})` : ""}
            </button>
          )}
          {selectedPerson && (
            <button
              className={`btn-ghost ${tab === "person" ? "bg-stone font-medium border-gold" : ""}`}
              onClick={() => { setTab("person"); setView(null); }}
            >
              Selected person ({selectedPerson.count})
              <span
                className="ml-1.5 text-mute hover:text-ink"
                onClick={(e) => { e.stopPropagation(); setSelectedPerson(null); setTab("all"); }}
              >
                ×
              </span>
            </button>
          )}
          {res && (
            <button
              className={`btn-ghost ${tab === "face" ? "bg-stone font-medium" : ""}`}
              onClick={() => { setTab("face"); setView(null); }}
            >
              My selfie matches ({res.count})
            </button>
          )}
        </div>
      )}

      {/* Sticky AbhiBus-style Sort button + selection & download bar */}
      <div className="sticky top-0 z-20 -mx-5 mt-3 flex flex-wrap items-center justify-between gap-2 bg-ivory/95 px-5 py-3 backdrop-blur border-b border-stone/60">
        <div className="flex flex-wrap items-center gap-2">
          {/* Single clean Sort button with popover menu */}
          <div className="relative" ref={sortRef}>
            <button
              type="button"
              onClick={() => setSortOpen((o) => !o)}
              aria-expanded={sortOpen}
              className={`btn-ghost flex items-center gap-1.5 ${sort !== "newest" ? "border-gold bg-gold-soft font-medium" : ""}`}
            >
              <span aria-hidden="true">⇅</span>
              <span>Sort: {currentSortLabel}</span>
            </button>
            {sortOpen && (
              <div
                role="menu"
                className="absolute left-0 mt-2 w-60 overflow-hidden rounded-2xl border border-stone bg-surface p-1.5 shadow-lg z-30"
              >
                {SORTS.map((opt) => {
                  const active = sort === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={active}
                      onClick={() => { setSort(opt.id); setSortOpen(false); setView(null); }}
                      className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-left text-sm transition ${
                        active ? "bg-gold-soft font-medium text-ink" : "hover:bg-stone"
                      }`}
                    >
                      <div>
                        <div>{opt.label}</div>
                        <div className="text-xs text-mute">{opt.hint}</div>
                      </div>
                      {active && <span className="text-gold">✓</span>}
                    </button>
                  );
                })}
              </div>
            )}
          </div>

          {visibleItems.length > 0 && (
            <button className="btn-ghost" onClick={toggleAllVisible}>
              {allVisibleSelected ? "Unselect" : "Select all"}
            </button>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {origAllowed && (
            <label className="flex items-center gap-1 text-xs sm:text-sm">
              <input type="checkbox" checked={orig} onChange={(e) => setOrig(e.target.checked)} />
              Original
            </label>
          )}
          {chosen.length > 0 && (
            <button className="btn-ghost text-xs" onClick={() => setSel(new Set())}>Clear</button>
          )}
          <button className="btn" disabled={!chosen.length || busy} onClick={() => download(chosen)}>
            {busy ? "Preparing…" : `Download${chosen.length ? ` (${chosen.length})` : ""}`}
          </button>
        </div>
      </div>

      {chosen.length > MAX_ZIP && (
        <p className="mt-2 text-xs text-warn">The first {MAX_ZIP} selected photos will download.</p>
      )}
      {err}

      {(tab === "all" || tab === "person") && allData.loading && !allData.items.length && (
        <p className="py-10 text-center text-sm text-mute">Loading photos…</p>
      )}

      <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 md:grid-cols-4">
        {visibleItems.map((r, i) => (
          <div key={r.photo_id} className="relative overflow-hidden rounded-xl bg-stone">
            <button className="block w-full" onClick={() => setView(i)} aria-label={`View photo ${i + 1}`}>
              <img src={r.thumb_url} alt={r.filename || `Photo ${i + 1}`} loading="lazy" className="aspect-square w-full object-cover" />
            </button>
            <button
              onClick={() => toggle(r.photo_id)}
              aria-pressed={sel.has(r.photo_id)}
              aria-label={sel.has(r.photo_id) ? `Remove photo ${i + 1}` : `Add photo ${i + 1}`}
              className={`absolute left-2 top-2 grid h-8 w-8 place-items-center rounded-full border-2 border-white text-sm shadow ${sel.has(r.photo_id) ? "bg-gold text-white" : "bg-black/30 text-transparent"}`}
            >
              ✓
            </button>
            {r.confidence === "strong" && <span className="absolute bottom-2 left-2 rounded-full bg-white/90 px-2 py-0.5 text-xs text-black">Likely you</span>}
            {sort === "most_faces" || sort === "fewest_faces" ? (
              <span className="absolute bottom-2 right-2 rounded-full bg-black/55 px-2 py-0.5 text-[10px] text-white">
                {r.faces_count || 0} {r.faces_count === 1 ? "person" : "people"}
              </span>
            ) : (
              r.taken_at && (
                <span className="absolute bottom-2 right-2 rounded-full bg-black/55 px-2 py-0.5 text-[10px] text-white">
                  {fmtTime(r.taken_at)}
                </span>
              )
            )}
          </div>
        ))}
      </div>

      {hasMore && (
        <div ref={sentinelRef} className="mt-4">
          <button
            className="btn-ghost w-full py-3"
            disabled={allData.loading}
            onClick={() => loadPhotos(allData.items.length, sort, tab === "person" ? selectedPerson : null)}
          >
            {allData.loading ? "Loading more photos…" : `Load more (${allData.total - allData.items.length} left)`}
          </button>
        </div>
      )}

      {visibleItems.length === 0 && !((tab === "all" || tab === "person") && allData.loading) && (
        <p className="py-8 text-center text-sm text-mute">
          {tab === "all" || tab === "person" ? "No photos are ready yet." : "No face matches found yet."}
        </p>
      )}

      <div className="mt-8 flex flex-col gap-3">
        <RemovalForm token={token} />
      </div>

      {view !== null && visibleItems[view] && (
        <div className="fixed inset-0 z-50 flex flex-col bg-black/90 text-white" role="dialog" aria-label="Photo preview">
          <div className="flex flex-wrap items-center justify-between gap-2 p-3 text-sm">
            <div className="min-w-0">
              <span>{view + 1} of {visibleItems.length}</span>
              {visibleItems[view].taken_at && <span className="ml-2 text-xs text-white/70">{fmtTime(visibleItems[view].taken_at)}</span>}
              {visibleItems[view].faces_count !== undefined && (
                <span className="ml-2 text-xs text-white/70">· {visibleItems[view].faces_count} {visibleItems[view].faces_count === 1 ? "person" : "people"}</span>
              )}
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                className={`rounded-xl px-4 py-2 ${sel.has(visibleItems[view].photo_id) ? "bg-gold text-white" : "border border-white/40 text-white"}`}
                onClick={() => toggle(visibleItems[view].photo_id)}
              >
                {sel.has(visibleItems[view].photo_id) ? "Added ✓" : "Add to selection"}
              </button>
              <button className="rounded-xl bg-white px-4 py-2 text-[#2A2826]" onClick={() => download([visibleItems[view]])}>Download</button>
              <button className="rounded-xl border border-white/40 px-4 py-2" onClick={() => setView(null)} autoFocus>Close</button>
            </div>
          </div>
          <div
            className="relative flex-1 overflow-hidden touch-pan-y select-none"
            onTouchStart={(e) => {
              const t = e.touches[0];
              touchStartRef.current = { x: t.clientX, y: t.clientY, lock: null };
              setSwipeX(0);
            }}
            onTouchMove={(e) => {
              const st = touchStartRef.current;
              if (!st) return;
              const t = e.touches[0];
              const dx = t.clientX - st.x;
              const dy = t.clientY - st.y;
              if (!st.lock) {
                if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
                st.lock = Math.abs(dx) > Math.abs(dy) ? "x" : "y";
              }
              if (st.lock === "x") setSwipeX(dx);
            }}
            onTouchEnd={() => {
              const st = touchStartRef.current;
              touchStartRef.current = null;
              if (st?.lock === "x") {
                if (swipeX <= -50) goNext();
                else if (swipeX >= 50) goPrev();
              }
              setSwipeX(0);
            }}
            onTouchCancel={() => {
              touchStartRef.current = null;
              setSwipeX(0);
            }}
          >
            <img
              src={visibleItems[view].preview_url}
              alt={visibleItems[view].filename || `Photo ${view + 1}`}
              draggable={false}
              style={{
                transform: swipeX ? `translateX(${swipeX}px)` : undefined,
                transition: swipeX ? "none" : "transform 180ms ease-out",
              }}
              className="h-full w-full object-contain"
            />
            {view > 0 && (
              <button
                aria-label="Previous photo"
                className="absolute left-2 top-1/2 h-12 w-12 -translate-y-1/2 rounded-full bg-white/20 text-2xl"
                onClick={goPrev}
              >
                ‹
              </button>
            )}
            {(view < visibleItems.length - 1 || hasMore) && (
              <button
                aria-label="Next photo"
                disabled={allData.loading && view === visibleItems.length - 1}
                className="absolute right-2 top-1/2 h-12 w-12 -translate-y-1/2 rounded-full bg-white/20 text-2xl disabled:opacity-50"
                onClick={goNext}
              >
                {allData.loading && view === visibleItems.length - 1 ? "…" : "›"}
              </button>
            )}
          </div>
        </div>
      )}
    </Shell>
  );
}

function RemovalForm({ token }) {
  const [f, setF] = useState({ message: "", contact: "" });
  const [state, setState] = useState("");
  async function send(e) {
    e.preventDefault(); setState("");
    try { await api(`/guest/${token}/deletion-request`, { method: "POST", body: { message: f.message, contact: f.contact || null } }); setState("sent"); }
    catch (ex) { setState(ex.message); }
  }
  return (
    <details className="rounded-xl border border-stone bg-surface p-4 text-sm">
      <summary className="cursor-pointer">Ask for a photo or my face data to be removed</summary>
      {state === "sent" ? <p className="mt-3 text-ok" role="status">Thank you. The photographer has your request.</p> : (
        <form onSubmit={send} className="mt-3 space-y-2">
          <textarea className="input" required minLength={3} maxLength={500} rows={3} placeholder="What would you like removed?" value={f.message} onChange={(e) => setF({ ...f, message: e.target.value })} />
          <input className="input" maxLength={120} placeholder="How can they reach you? (optional)" value={f.contact} onChange={(e) => setF({ ...f, contact: e.target.value })} />
          {state && state !== "sent" && <p role="alert" className="text-bad">{state}</p>}
          <button className="btn">Send request</button>
        </form>
      )}
    </details>
  );
}
