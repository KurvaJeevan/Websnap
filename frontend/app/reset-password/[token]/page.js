"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";

export default function ResetPassword() {
  const { token } = useParams();
  const [valid, setValid] = useState(null);
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [err, setErr] = useState("");
  const [done, setDone] = useState(false);

  useEffect(() => { api(`/auth/reset/${token}`).then((r) => setValid(r.valid)).catch(() => setValid("error")); }, [token]);

  async function submit(e) {
    e.preventDefault(); setErr("");
    if (pw !== pw2) { setErr("The two passwords don’t match."); return; }
    try { await api("/auth/reset-password", { method: "POST", body: { token, password: pw } }); setDone(true); }
    catch (ex) { setErr(ex.message); }
  }

  const box = (children) => <main className="min-h-screen grid place-items-center px-4"><div className="card w-full max-w-sm space-y-4 p-8">{children}</div></main>;
  if (valid === null) return null;
  if (valid === "error") return box(<><h1 className="text-2xl">We couldn’t check this link</h1><p className="text-sm text-mute">The server may be restarting. Please try again in a moment.</p></>);
  if (done) return box(<><h1 className="text-3xl">Password changed</h1><p className="text-sm text-mute">You’ve been signed out everywhere. Sign in with your new password.</p><Link href="/login" className="btn inline-block">Sign in</Link></>);
  if (!valid) return box(<><h1 className="text-2xl">This link has expired or was already used</h1><p className="text-sm text-mute">Reset links work once and last 1 hour.</p><Link href="/forgot-password" className="btn inline-block">Get a new link</Link></>);
  return box(
    <form onSubmit={submit} className="space-y-4">
      <h1 className="text-3xl">Choose a new password</h1>
      <p className="text-sm text-mute">Use at least 8 characters.</p>
      <input className="input" type="password" minLength={8} required autoComplete="new-password" placeholder="New password" value={pw} onChange={(e) => setPw(e.target.value)} />
      <input className="input" type="password" minLength={8} required autoComplete="new-password" placeholder="Type it again" value={pw2} onChange={(e) => setPw2(e.target.value)} />
      {err && <p role="alert" className="text-sm text-bad">{err}</p>}
      <button className="btn w-full">Save new password</button>
    </form>
  );
}
