"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { api, HOME } from "@/lib/api";

export default function Root() {
  const router = useRouter();
  useEffect(() => { api("/auth/me").then((u) => router.replace(HOME[u.role])).catch(() => router.replace("/login")); }, [router]);
  return null;
}
