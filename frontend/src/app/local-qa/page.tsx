import { Suspense } from "react";
import { notFound } from "next/navigation";
import { connection } from "next/server";
import { ManualQA } from "@/features/industrial/manual-qa/panel";
import "../industrial/industrial.css";
import "./qa.css";

async function LocalQA() {
  await connection();
  if (process.env.PUSULA_MANUAL_QA !== "1") notFound();
  return <ManualQA />;
}

export default function Page() {
  return <Suspense fallback={<main className="qa-layout">QA açılıyor…</main>}><LocalQA /></Suspense>;
}
