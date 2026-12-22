"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import useSession from "@/components/useSession";
import NewWeddingForm from "@/components/NewWeddingForm";
import { Badge, SignOut, Stat, ThemeToggle } from "@/components/ui";

// Photographer: warm, spacious and photo-forward. Sees only their own weddings.
export default function PhotographerDashboard() {
  const me = useSession("photographer");
  const [ov, setOv] = useState(null);
  const [weds, setWeds] = useState([]);
  const [adding, setAdding] = useState(false);
  const [err, setErr] = useState("");
  const load = useCallback(() => {
    Promise.all([api("/photographer/overview"), api("/weddings")]).then(([o, w]) => { setOv(o); setWeds(w); }).catch((e) => setErr(e.message));
  }, []);
  useEffect(() => { if (me) load(); }, [me, load]);
  if (!me) return null;

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between px-6 py-5">
        <h1 className="text-2xl">WedSnap</h1>
        <div className="flex items-center gap-2 text-sm text-mute">
          <span className="hidden sm:inline">{me.display_name || me.email}</span>
          <ThemeToggle />
          <Link href="/settings" className="btn-ghost">Settings</Link>
          <SignOut />
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-6 pb-16">
        <div className="mt-6 mb-8 flex items-end justify-between gap-4">
          <h2 className="text-4xl">Your weddings</h2>
          <button className="btn" onClick={() => setAdding(!adding)}>{adding ? "Cancel" : "New wedding"}</button>
        </div>
        {ov?.announcement && <p role="status" className="mb-6 rounded-xl bg-gold-soft p-3 text-sm">{ov.announcement}</p>}
        {err && <p role="alert" className="text-sm text-bad mb-4">{err}</p>}
        {adding && <div className="mb-8"><NewWeddingForm onCreated={() => { setAdding(false); load(); }} /></div>}
        <div className="grid grid-cols-2 gap-4 md:grid-cols-3">
          <Stat big label="Weddings" value={ov?.weddings_total} />
          <Stat big label="Active now" value={ov?.weddings_active} />
          <Stat big label="Photos uploaded" value={ov?.photos_total} />
          <Stat label="Saving or waiting for face search" value={ov ? ov.in_progress + ov.awaiting_processing : undefined} />
          <Stat label="Ready for guests" value={ov?.processed} />
          <Stat label="Failed uploads" value={ov?.failed} />
        </div>
        <div className="mt-10 space-y-3">
          {weds.map((w) => (
            <Link key={w.id} href={`/photographer/weddings/${w.id}`} className="card flex items-center justify-between gap-4 hover:border-gold">
              <div><div className="font-serif text-2xl">{w.name}</div>
                <div className="text-sm text-mute">{w.wedding_date ? new Date(w.wedding_date).toLocaleDateString() : "No date set"}{w.venue ? `, ${w.venue}` : ""} · {w.photo_count} photos</div></div>
              <Badge status={w.status} />
            </Link>
          ))}
          {ov && !weds.length && !adding && (
            <div className="rounded-3xl bg-gold-soft p-10 text-center">
              <p className="font-serif text-2xl">No weddings yet</p>
              <p className="mt-2 text-sm text-mute">Create your first wedding to get its guest QR code.</p>
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
