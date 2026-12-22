"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, setCsrf, HOME } from "@/lib/api";

/** Loads the signed-in user and bounces to /login or to the user's own dashboard. */
export default function useSession(requiredRole) {
  const router = useRouter();
  const [me, setMe] = useState(null);
  useEffect(() => {
    api("/auth/me")
      .then((u) => {
        setCsrf(u.csrf_token);
        if (requiredRole && u.role !== requiredRole) router.replace(HOME[u.role]);
        else setMe(u);
      })
      .catch(() => router.replace("/login"));
  }, [requiredRole, router]);
  return me;
}
