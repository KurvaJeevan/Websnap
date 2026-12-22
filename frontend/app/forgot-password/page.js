"use client";
import { useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

export default function ForgotPassword() {
  const [email, setEmail] = useState("");
  const [done, setDone] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault(); setErr(""); setBusy(true);
    try { setDone(await api("/auth/forgot-password", { method: "POST", body: { email } })); }
    catch (ex) { setErr(ex.message); } finally { setBusy(false); }
  }

  const note = {
    email: "If that email belongs to an account, we’ve sent a reset link. It works once and lasts 1 hour. Check your spam folder too.",
    console: "Email isn’t set up on this server yet. The reset link has been printed in the API window (where uvicorn is running). Open it from there.",
    none: "Email isn’t set up on this server, so we can’t send a link. Please contact the person who runs WedSnap.",
  };

  return (
    <main className="min-h-screen grid place-items-center px-4">
      <div className="card w-full max-w-sm space-y-4 p-8">
        <h1 className="text-3xl">Reset your password</h1>
        {done ? (
          <>
            <p role="status" className="text-sm">{note[done.delivery]}</p>
            <Link href="/login" className="btn inline-block">Back to sign in</Link>
          </>
        ) : (
          <form onSubmit={submit} className="space-y-4">
            <p className="text-sm text-mute">Enter your account email and we’ll send you a link to choose a new password.</p>
            <input className="input" type="email" required autoComplete="username" placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            {err && <p role="alert" className="text-sm text-bad">{err}</p>}
            <button className="btn w-full" disabled={busy}>{busy ? "Sending…" : "Send reset link"}</button>
            <Link href="/login" className="block text-center text-sm text-mute hover:text-ink">Back to sign in</Link>
          </form>
        )}
      </div>
    </main>
  );
}
