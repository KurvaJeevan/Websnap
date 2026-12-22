"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, HOME, uploadFile } from "@/lib/api";
import { getTheme, setTheme } from "@/lib/theme";
import useSession from "@/components/useSession";
import { Badge, SignOut, fmtDate } from "@/components/ui";

const THEMES = [
  { id: "light", label: "Light", hint: "Warm ivory canvas" },
  { id: "dark", label: "Dark", hint: "Low-light charcoal" },
  { id: "system", label: "System", hint: "Match your device" },
];

export default function SettingsPage() {
  const initialMe = useSession();
  const [me, setMe] = useState(null);
  const [theme, setThemeState] = useState("light");
  const [sessions, setSessions] = useState(null);

  // Profile & studio branding
  const [profile, setProfile] = useState({ display_name: "", phone: "", studio_name: "" });
  const [profileMsg, setProfileMsg] = useState("");
  const [profileErr, setProfileErr] = useState("");
  const [logoBusy, setLogoBusy] = useState(false);
  const logoInput = useRef(null);

  // Password change
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  const [pwMsg, setPwMsg] = useState("");
  const [pwErr, setPwErr] = useState("");
  const [pwBusy, setPwBusy] = useState(false);

  // Sessions
  const [sessMsg, setSessMsg] = useState("");
  const [sessErr, setSessErr] = useState("");

  useEffect(() => {
    setThemeState(getTheme());
  }, []);

  useEffect(() => {
    if (!initialMe) return;
    setMe(initialMe);
    setProfile({
      display_name: initialMe.display_name || "",
      phone: initialMe.phone || "",
      studio_name: initialMe.studio_name || "",
    });
  }, [initialMe]);

  const loadSessions = useCallback(() => {
    api("/auth/sessions").then(setSessions).catch(() => {});
  }, []);
  useEffect(() => {
    if (me) loadSessions();
  }, [me, loadSessions]);

  function chooseTheme(mode) {
    setThemeState(mode);
    setTheme(mode);
  }

  async function saveProfile(e) {
    e.preventDefault();
    setProfileMsg("");
    setProfileErr("");
    try {
      const updated = await api("/auth/profile", {
        method: "PATCH",
        body: {
          display_name: profile.display_name.trim(),
          phone: profile.phone.trim() || null,
          studio_name: profile.studio_name.trim() || null,
        },
      });
      setMe(updated);
      setProfileMsg("Profile saved.");
    } catch (ex) {
      setProfileErr(ex.message);
    }
  }

  async function onLogoChange(file) {
    if (!file) return;
    setLogoBusy(true);
    setProfileMsg("");
    setProfileErr("");
    try {
      const updated = await uploadFile("/auth/studio-logo", file);
      setMe(updated);
      setProfileMsg("Studio logo updated.");
    } catch (ex) {
      setProfileErr(ex.message);
    } finally {
      setLogoBusy(false);
    }
  }

  async function removeLogo() {
    if (!confirm("Remove your studio logo? It will no longer appear on wedding cover pages.")) return;
    setLogoBusy(true);
    setProfileMsg("");
    setProfileErr("");
    try {
      const updated = await api("/auth/studio-logo", { method: "DELETE" });
      setMe(updated);
      setProfileMsg("Studio logo removed.");
    } catch (ex) {
      setProfileErr(ex.message);
    } finally {
      setLogoBusy(false);
    }
  }

  async function changePassword(e) {
    e.preventDefault();
    setPwMsg("");
    setPwErr("");
    if (pw.new_password.length < 8) {
      setPwErr("New password must be at least 8 characters.");
      return;
    }
    if (pw.new_password !== pw.confirm) {
      setPwErr("New password and confirmation do not match.");
      return;
    }
    setPwBusy(true);
    try {
      const r = await api("/auth/change-password", {
        method: "POST",
        body: { current_password: pw.current_password, new_password: pw.new_password },
      });
      setPw({ current_password: "", new_password: "", confirm: "" });
      setPwMsg(
        r.signed_out_others
          ? `Password changed. Signed out ${r.signed_out_others} other device${r.signed_out_others === 1 ? "" : "s"}.`
          : "Password changed.",
      );
      loadSessions();
    } catch (ex) {
      setPwErr(ex.message);
    } finally {
      setPwBusy(false);
    }
  }

  async function signOutOthers() {
    setSessMsg("");
    setSessErr("");
    try {
      const r = await api("/auth/sessions/others", { method: "DELETE" });
      setSessMsg(
        r.revoked
          ? `Signed out ${r.revoked} other device${r.revoked === 1 ? "" : "s"}.`
          : "No other active sessions found.",
      );
      loadSessions();
    } catch (ex) {
      setSessErr(ex.message);
    }
  }

  if (!me) return null;
  const backHref = HOME[me.role] || "/";
  const isPhotographer = me.role === "photographer";

  return (
    <div className="min-h-screen">
      <header className="flex items-center justify-between px-6 py-4 border-b border-stone bg-surface">
        <div className="flex items-center gap-4">
          <Link href={backHref} className="text-sm text-mute hover:text-ink">← Dashboard</Link>
          <h1 className="text-xl">Settings</h1>
        </div>
        <div className="flex items-center gap-3 text-sm text-mute">
          <span className="hidden sm:inline">{me.display_name || me.email}</span>
          <SignOut />
        </div>
      </header>

      <main className="mx-auto max-w-3xl p-6 space-y-6">
        {/* Account summary */}
        <section className="card flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="font-serif text-2xl">{me.display_name || me.email}</div>
            <div className="text-sm text-mute">{me.email}</div>
          </div>
          <Badge status="active" label={me.role} />
        </section>

        {/* Appearance / Theme */}
        <section className="card space-y-3">
          <div>
            <h2 className="text-xl">Appearance</h2>
            <p className="text-sm text-mute">Choose how WedSnap looks on this device.</p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            {THEMES.map((t) => {
              const active = theme === t.id;
              return (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => chooseTheme(t.id)}
                  className={`rounded-xl border p-4 text-left transition ${
                    active ? "border-gold bg-gold-soft" : "border-stone hover:border-gold/60"
                  }`}
                >
                  <div className="text-sm font-medium">{t.label}</div>
                  <div className="mt-0.5 text-xs text-mute">{t.hint}</div>
                </button>
              );
            })}
          </div>
        </section>

        {/* Photographer profile & studio branding */}
        {isPhotographer && (
          <section className="card space-y-4">
            <div>
              <h2 className="text-xl">Profile &amp; studio branding</h2>
              <p className="text-sm text-mute">
                Your studio name and logo can be shown on every wedding&apos;s guest cover page.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-4 rounded-xl border border-stone p-4">
              {me.studio_logo_url ? (
                <img
                  src={me.studio_logo_url}
                  alt="Studio logo"
                  className="h-20 w-20 rounded-xl border border-stone bg-ivory object-contain p-1"
                />
              ) : (
                <div className="grid h-20 w-20 place-items-center rounded-xl border border-dashed border-stone text-xs text-mute">
                  No logo
                </div>
              )}
              <div className="space-y-2">
                <div className="text-sm font-medium">Studio logo</div>
                <p className="text-xs text-mute">
                  PNG with transparent background recommended (JPG, WebP, HEIC, AVIF also supported).
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="btn-ghost"
                    disabled={logoBusy}
                    onClick={() => logoInput.current.click()}
                  >
                    {logoBusy ? "Uploading…" : me.studio_logo_url ? "Change logo" : "Upload logo"}
                  </button>
                  {me.studio_logo_url && (
                    <button
                      type="button"
                      className="btn-ghost text-bad"
                      disabled={logoBusy}
                      onClick={removeLogo}
                    >
                      Remove
                    </button>
                  )}
                  <input
                    ref={logoInput}
                    type="file"
                    accept="image/*,.heic,.heif,.avif"
                    className="hidden"
                    onChange={(e) => {
                      onLogoChange(e.target.files[0]);
                      e.target.value = "";
                    }}
                  />
                </div>
              </div>
            </div>

            <form onSubmit={saveProfile} className="grid gap-3 sm:grid-cols-2">
              <label className="block text-sm">
                Your name
                <input
                  className="input mt-1"
                  required
                  maxLength={120}
                  value={profile.display_name}
                  onChange={(e) => setProfile({ ...profile, display_name: e.target.value })}
                />
              </label>
              <label className="block text-sm">
                Phone (optional)
                <input
                  className="input mt-1"
                  maxLength={30}
                  value={profile.phone}
                  onChange={(e) => setProfile({ ...profile, phone: e.target.value })}
                />
              </label>
              <label className="block text-sm sm:col-span-2">
                Studio name (shown on cover pages)
                <input
                  className="input mt-1"
                  maxLength={120}
                  placeholder="e.g. Royal Lens Photography"
                  value={profile.studio_name}
                  onChange={(e) => setProfile({ ...profile, studio_name: e.target.value })}
                />
              </label>
              <div className="sm:col-span-2 flex flex-wrap items-center gap-3">
                <button className="btn">Save profile</button>
                {profileMsg && <span role="status" className="text-sm text-ok">{profileMsg}</span>}
                {profileErr && <span role="alert" className="text-sm text-bad">{profileErr}</span>}
              </div>
            </form>
          </section>
        )}

        {/* Change password */}
        <section className="card space-y-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <h2 className="text-xl">Change password</h2>
              <p className="text-sm text-mute">Changing your password signs out all other devices.</p>
            </div>
            <Link href="/forgot-password" className="text-xs text-gold hover:underline">
              Forgot your current password?
            </Link>
          </div>
          <form onSubmit={changePassword} className="space-y-3 max-w-md">
            <label className="block text-sm">
              Current password
              <input
                className="input mt-1"
                type="password"
                required
                autoComplete="current-password"
                value={pw.current_password}
                onChange={(e) => setPw({ ...pw, current_password: e.target.value })}
              />
            </label>
            <label className="block text-sm">
              New password
              <input
                className="input mt-1"
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                placeholder="At least 8 characters"
                value={pw.new_password}
                onChange={(e) => setPw({ ...pw, new_password: e.target.value })}
              />
            </label>
            <label className="block text-sm">
              Confirm new password
              <input
                className="input mt-1"
                type="password"
                required
                minLength={8}
                autoComplete="new-password"
                value={pw.confirm}
                onChange={(e) => setPw({ ...pw, confirm: e.target.value })}
              />
            </label>
            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button className="btn" disabled={pwBusy}>
                {pwBusy ? "Updating…" : "Update password"}
              </button>
              {pwMsg && <span role="status" className="text-sm text-ok">{pwMsg}</span>}
              {pwErr && <span role="alert" className="text-sm text-bad">{pwErr}</span>}
            </div>
          </form>
        </section>

        {/* Active sessions / Security */}
        <section className="card space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-xl">Active sessions</h2>
              <p className="text-sm text-mute">
                {sessions ? `${sessions.active_count} active session${sessions.active_count === 1 ? "" : "s"} on your account.` : "Loading…"}
              </p>
            </div>
            <button
              type="button"
              className="btn-ghost"
              disabled={!sessions || sessions.active_count <= 1}
              onClick={signOutOthers}
            >
              Sign out other devices
            </button>
          </div>
          {sessions?.sessions?.length > 0 && (
            <div className="divide-y divide-stone rounded-xl border border-stone text-sm">
              {sessions.sessions.map((s) => (
                <div key={s.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                  <div>
                    <span className="font-medium">{s.is_current ? "This device" : "Other session"}</span>
                    <span className="ml-2 text-xs text-mute">Signed in {fmtDate(s.created_at)}</span>
                  </div>
                  <span className="text-xs text-mute">Last active {fmtDate(s.last_seen)}</span>
                </div>
              ))}
            </div>
          )}
          {sessMsg && <p role="status" className="text-sm text-ok">{sessMsg}</p>}
          {sessErr && <p role="alert" className="text-sm text-bad">{sessErr}</p>}
        </section>
      </main>
    </div>
  );
}
