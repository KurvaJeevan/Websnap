"use client";
import { useParams } from "next/navigation";
import useSession from "@/components/useSession";
import WeddingManager from "@/components/WeddingManager";

export default function Page() {
  const me = useSession("photographer");
  const { id } = useParams();
  return me ? <WeddingManager id={id} me={me} backHref="/photographer" /> : null;
}
