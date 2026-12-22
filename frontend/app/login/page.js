"use client";
import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, setCsrf, HOME } from "@/lib/api";
import { ThemeToggle } from "@/components/ui";

export default function Login() {
  const router = useRouter();
  const [f, setF] = useState({ email: "", password: "" });
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault(); setBusy(true); setErr("");
    try {
      const u = await api("/auth/login", { method: "POST", body: f });
      setCsrf(u.csrf_token); router.replace(HOME[u.role]);
    } catch (ex) { setErr(ex.message); setBusy(false); }
  }

  return (
    <main className="min-h-screen grid place-items-center px-4">
      <div className="fixed right-4 top-4"><ThemeToggle /></div>
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4 p-8">
        <div>
          <h1 className="text-3xl">WedSnap</h1>
          <p className="text-sm text-mute mt-1">Sign in to manage your weddings.</p>
        </div>
        <label className="block text-sm">Email
          <input className="input mt-1" type="email" required autoComplete="username" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} />
        </label>
        <div className="space-y-1">
          <div className="flex items-center justify-between text-sm">
            <label htmlFor="login-password">Password</label>
            <Link href="/forgot-password" className="text-xs text-gold hover:underline">Forgot password?</Link>
          </div>
          <input id="login-password" className="input" type="password" required autoComplete="current-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} />
        </div>
        {err && <p role="alert" className="text-sm text-bad">{err}</p>}
        <button className="btn w-full" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}
