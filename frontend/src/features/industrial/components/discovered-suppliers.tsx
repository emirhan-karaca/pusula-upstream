"use client";
import { useEffect, useState } from "react";
import { z } from "zod";
import { read } from "../api";
import { shortDate } from "../format";
import { supplierDisplayName } from "../supplier-display";

export const candidateSchema = z.object({
  supplier_id: z.string(), revision: z.number().int(), contact_eligible: z.boolean(),
  technical_status: z.enum(["compatible", "incompatible", "verify"]),
  evidence: z.object({ name: z.string(), reason: z.string(), matched: z.array(z.string()),
    missing: z.array(z.string()), conflicts: z.array(z.string()), source: z.string(), asOf: z.string(),
    city: z.string(), channel: z.string(), category: z.string(), existingParticipant: z.boolean() }),
}).transform((candidate) => ({
  ...candidate,
  evidence: { ...candidate.evidence, name: supplierDisplayName(candidate.evidence.name) },
}));
export type Candidate = z.infer<typeof candidateSchema>;
export function DiscoveredSuppliers({ rows }: { rows: Candidate[] }) {
  if (!rows.length) return null;
  return <details><summary>Keşif sonuçları · {rows.length} kayıt</summary>
    {rows.map(({ supplier_id, evidence: e, contact_eligible }) => <p key={supplier_id}>
      <b>{e.name}</b> · {e.reason} {contact_eligible ? "Sentetik iletişime aday." : "İletişime kapalı."}<br/>
      {e.matched.length > 0 && "Eşleşen alanlar: " + e.matched.join(", ") + ". "}
      {e.missing.length > 0 && "Teyit bekleyen: " + e.missing.join(", ") + ". "}
      {e.conflicts.length > 0 && "Uyuşmayan: " + e.conflicts.join(", ") + ". "}
      {e.source} · {shortDate(e.asOf,true)}
    </p>)}
  </details>;
}
export function useCandidates(path: string, cursor: number | undefined, base?: string) {
  const [result, setResult] = useState<{path:string; rows:Candidate[]; error?:string}>();
  useEffect(() => {
    if (cursor === undefined) return;
    const controller = new AbortController();
    void read(path + "/discovery", {signal:controller.signal}, base).then((data) => {
      if (!controller.signal.aborted) setResult({path,rows:candidateSchema.array().parse(data)});
    }).catch(() => { if (!controller.signal.aborted) setResult({path,rows:[],error:"Keşif sonuçları alınamadı."}); });
    return () => controller.abort();
  }, [path,cursor,base]);
  return result?.path === path ? result : undefined;
}
