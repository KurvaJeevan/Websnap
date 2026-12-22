"use client";
import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api } from "@/lib/api";

export default function Invite() {
  const { token } = useParams();
  const router = useRouter();
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");

  async function submit(e) {
    e.preventDefault(); setErr("");
    try { await api("/auth/accept-invite", { method: "POST", body: { token, password: pw } }); router.replace("/login"); }
    catch (ex) { setErr(ex.message); }
  }
  return (
    <main className="min-h-screen grid place-items-center px-4">
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4 p-8">
        <h1 className="text-3xl">Set your password</h1>
        <p className="text-sm text-mute">Use at least 8 characters. This link works once.</p>
        <input className="input" type="password" minLength={8} required autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        {err && <p role="alert" className="text-sm text-bad">{err}</p>}
        <button className="btn w-full">Save password</button>
      </form>
    </main>
  );
}
