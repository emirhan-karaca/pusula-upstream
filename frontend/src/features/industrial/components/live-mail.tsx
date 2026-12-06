"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { z } from "zod";
import { read, url } from "../api";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { qty } from "../format";
import { href } from "../navigation";
import { ThreadModelReview, type ModelSource } from "./live-model-review";
import { Action, Badge, Grid, Modal, Panel } from "./ui";

const schema = z.object({
  enabled: z.boolean(), can_manage: z.boolean(), mode: z.enum(["disabled", "test", "live"]),
  candidates: z.array(z.object({ id: z.string(), name: z.string(), verified: z.boolean() })),
  threads: z.array(z.object({
    id: z.string(), status: z.string(), reason: z.string().nullable(), name: z.string(),
    messages: z.array(z.object({ id: z.string(), sender: z.string(), state: z.string(), body: z.string(), created_at: z.string() })),
    attachments: z.array(z.object({ id: z.string(), message_id: z.string(), filename: z.string(), media_type: z.string() })),
    terms: z.record(z.string(), z.string().nullable()),
  })),
});
type MailState = z.infer<typeof schema>;
const wavTypes = new Set(["audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"]);

function modelSources(thread: MailState["threads"][number]): ModelSource[] {
  const replies = thread.messages.filter((message) => message.sender === "supplier" && message.state === "received");
  return [
    ...replies.flatMap((message, index): ModelSource[] => message.body.trim().length < 10 ? [] :
      [{ id: message.id, label: "Tedarikçi mesajı " + (index + 1), kind: "message" }]),
    ...thread.attachments.flatMap((file): ModelSource[] => {
      const audio = wavTypes.has(file.media_type);
      if ((!audio && file.media_type !== "image/png") || !replies.some((reply) => reply.id === file.message_id)) return [];
      return [{ id: file.id, label: file.filename, kind: "attachment", audio }];
    }),
  ];
}
const path = "/api/v2/industrial/mail";
const requestsSchema = z.array(z.object({ id: z.string(), lane: z.enum(["search", "opportunity"]),
  name: z.string(), unit: z.string(), quantity: z.coerce.number(), deadline: z.string() }));
const contactsSchema = z.array(z.object({ id: z.string(), name: z.string() }));
const statuses: Record<string, string> = {
  queued: "Gönderim sırasında", waiting: "Yanıt bekleniyor", review: "Kararınız gerekli",
  closed: "Kapandı", taken_over: "Size devredildi",
};
const delivery: Record<string, string> = {
  queued: "Sırada", sending: "Gönderiliyor", sent: "SMTP kabul etti", unknown: "Teslim belirsiz",
  rejected: "Gönderim tamamlanmadı", received: "Yanıt alındı",
};

function useMailRequests() {
  const { apiBase } = useIndustrial();
  const [requests, setRequests] = useState<z.infer<typeof requestsSchema>>([]);
  useEffect(() => {
    const controller = new AbortController();
    void read(path + "/requests", { signal: controller.signal }, apiBase).then((payload) => {
      if (!controller.signal.aborted) setRequests(requestsSchema.parse(payload));
    }).catch(() => {});
    return () => controller.abort();
  }, [apiBase]);
  return requests;
}

export function LiveOpportunityCards() {
  const opportunities = useMailRequests().filter((item) => item.lane === "opportunity");
  return opportunities.map((item) => <Panel key={item.id} className="ix-opportunity">
    <h2>{item.name} için daha uygun alım koşulları olabilir</h2>
    <p>İki alternatiften güncel fiyat, teslim ve ödeme koşullarını öğrenin.</p>
    <Link className="ix-button primary" href={href("sourcing") + "?campaign=" + item.id}>İki alternatifi incele</Link>
  </Panel>);
}

function NewRequest({ w, onClose, onCreate }: { w: Workspace; onClose: () => void; onCreate: (id: string) => void }) {
  const { apiBase } = useIndustrial();
  const [contacts, setContacts] = useState<z.infer<typeof contactsSchema>>();
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const requestKey = useRef<{ body: string; key: string }>(null);
  useEffect(() => {
    const controller = new AbortController();
    void read(path + "/contacts", { signal: controller.signal }, apiBase).then((data) => {
      if (!controller.signal.aborted) setContacts(contactsSchema.parse(data));
    }).catch(() => { if (!controller.signal.aborted) setError("Tedarikçi adresleri alınamadı."); });
    return () => controller.abort();
  }, [apiBase]);
  return <Modal title="Yeni tedarik talebi" onClose={() => { if (!busy) onClose(); }}>
    <form className="ix-access-form" onSubmit={async (event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      setBusy(true);
      setError("");
      try {
        const body = JSON.stringify({ ...Object.fromEntries(fields), supplier_ids: selected });
        if (requestKey.current?.body !== body) requestKey.current = { body, key: crypto.randomUUID() };
        const response = z.object({ id: z.string() }).parse(await read(path + "/requests", {
          method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": requestKey.current.key },
          body,
        }, apiBase));
        onCreate(response.id);
      } catch { setError("Talep oluşturulamadı. Miktar ve teslim tarihini kontrol edin."); }
      finally { setBusy(false); }
    }}>
      <label>Malzeme <select name="material_id" required>{w.materials.map((item) =>
        <option value={item.id} key={item.id}>{item.name} · {item.sku}</option>)}</select></label>
      <label>Miktar <input type="number" min="0.000001" step="0.000001" name="quantity" required /></label>
      <label>Son teslim <input type="date" name="deadline" required /></label>
      <label>Teslim yeri <input name="destination" defaultValue={w.company.location} maxLength={120} required /></label>
      <label>Belge gereksinimi <input name="certificate" maxLength={80} required /></label>
      <fieldset disabled={busy}>
        <legend>Doğrulanmış tedarikçiler · {selected.length}/30</legend>
        {!!contacts?.length && <Action onClick={() => setSelected(contacts.slice(0, 30).map((row) => row.id))}>İlk 30 firmayı seç</Action>}
        {contacts?.map((row) => <label key={row.id} className="ix-row">
          <input type="checkbox" checked={selected.includes(row.id)} disabled={selected.length === 30 && !selected.includes(row.id)}
            onChange={(event) => setSelected(event.target.checked ? [...selected, row.id] : selected.filter((id) => id !== row.id))} />
          {row.name}
        </label>)}
      </fieldset>
      {error && <p role="alert">{error}</p>}
      <Action primary type="submit" disabled={busy || !selected.length}>Talebi oluştur</Action>
    </form>
  </Modal>;
}

export function LiveMail({ w, campaign, offerView = false }: { w: Workspace; campaign?: string; offerView?: boolean }) {
  const { apiBase } = useIndustrial();
  const [data, setData] = useState<MailState>();
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState<string>();
  const [approval, setApproval] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [creating, setCreating] = useState(false);
  const requests = useMailRequests();
  const router = useRouter();
  const campaignId = campaign || w.rfq.id;
  const request = requests.find((row) => row.id === campaignId);
  const endpoint = path + "/campaigns/" + encodeURIComponent(campaignId);
  useEffect(() => {
    const controller = new AbortController();
    void read(endpoint, { signal: controller.signal }, apiBase).then((payload) => {
      if (!controller.signal.aborted) setData(schema.parse(payload));
    }).catch(() => { if (!controller.signal.aborted) setError("Görüşme kayıtları yüklenemedi."); });
    return () => controller.abort();
  }, [apiBase, endpoint]);

  async function action(route: string, body?: object) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      if (body) await read(route, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) }, apiBase);
      else if (route !== endpoint) await read(route, { method: "POST" }, apiBase);
      setData(schema.parse(await read(endpoint, {}, apiBase)));
      setApproval(false);
      if (route.endsWith("/poll")) setNotice("Posta kutusu ve gönderim sırası kontrol edildi.");
      if (route.endsWith("/connection-check")) setNotice("SMTP ve IMAP bağlantısı doğrulandı.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "İşlem tamamlanamadı.");
    } finally { setBusy(false); }
  }
  const thread = data?.threads.find((row) => row.id === open);
  const businessDate = new Intl.DateTimeFormat("tr-TR", { dateStyle: "short", timeStyle: "short", timeZone: "Europe/Istanbul" });
  return <>
    <Panel>
      <div className="ix-between">
        <div><h2>{request?.name ?? "Teklif talebi"}</h2>{request && <p>{qty(request.quantity)} {request.unit} · Son teslim {request.deadline}</p>}</div>
        <Badge tone={data?.enabled ? "green" : "warning"}>{data?.mode === "test" ? "İzinli test adresleri"
          : data?.enabled ? "Kurumsal e-posta" : "E-posta bağlantısı bekleniyor"}</Badge>
      </div>
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {!!requests.length && <label>Talep <select value={campaignId} onChange={(event) =>
        router.push(href(offerView ? "offers" : "sourcing") + "?campaign=" + event.target.value)}>
        {requests.map((item) => <option key={item.id} value={item.id}>
          {item.lane === "opportunity" ? "Alım fırsatı" : "Normal arama"} · {item.name} · {qty(item.quantity)}
        </option>)}
      </select></label>}
      {data?.can_manage && <div className="ix-actions">
        {!offerView && <Action disabled={busy} onClick={() => setCreating(true)}>Yeni tedarik talebi</Action>}
        <Action disabled={busy || !data.enabled} onClick={() => void action(path + "/connection-check")}>Posta bağlantısını test et</Action>
        <Action disabled={busy || !data.enabled || !data.threads.length} onClick={() => void action(path + "/poll")}>Posta kutusunu kontrol et</Action>
        <Action disabled={busy} onClick={() => void action(endpoint)}>Durumu yenile</Action>
      </div>}
      {!offerView && data && !data.threads.length && <fieldset className="ix-approval-form" disabled={busy || !data.can_manage || !data.enabled}>
        <legend>Teklif istenecek firmalar</legend>
        {data.candidates.map((row) => <label className="ix-row" key={row.id}>
          <input type="checkbox" disabled={!row.verified} checked={selected.includes(row.id)}
            onChange={(event) => setSelected(event.target.checked ? [...selected, row.id] : selected.filter((id) => id !== row.id))} />
          {row.name}{!row.verified && " · Doğrulanmış e-posta gerekli"}
        </label>)}
        <Action primary disabled={!selected.length} onClick={() => setApproval(true)}>Seçilen firmalarla görüşmeyi onayla</Action>
      </fieldset>}
    </Panel>
    {!!data?.threads.length && <section className="ix-list">
      {data.threads.map((row) => <button className="ix-row conversation-row" key={row.id} onClick={() => setOpen(row.id)}>
        <span className="grow"><b>{row.name}</b>{offerView && <small>{Object.entries(row.terms)
          .map(([key, value]) => key + " · " + (value ?? "Çelişkili")).join(" / ") || "Kaynak incelemesi bekleniyor"}</small>}</span>
        <Badge>{statuses[row.status]}</Badge>
      </button>)}
    </section>}
    {creating && <NewRequest w={w} onClose={() => setCreating(false)} onCreate={(id) => {
      setCreating(false);
      router.push(href("sourcing") + "?campaign=" + id);
    }} />}
    {approval && <Modal title={selected.length + " firmaya teklif talebi gönderilsin mi?"} onClose={() => { if (!busy) setApproval(false); }}>
      <p>Seçilen firmalardan stok, fiyat, termin ve ödeme koşulları istenecek. Ticari taahhütler ekip incelemesine gider.</p>
      <ul>{data?.candidates.filter((row) => selected.includes(row.id)).map((row) => <li key={row.id}>{row.name}</li>)}</ul>
      <Action primary disabled={busy} onClick={() => void action(endpoint + "/authorize", { supplier_ids: selected, confirmed: true })}>Onayla ve gönderim sırasına al</Action>
    </Modal>}
    {thread && <Modal title={thread.name} label={statuses[thread.status]} drawer onClose={() => setOpen(undefined)}>
      {thread.reason && <p>{thread.reason}</p>}
      {!!Object.keys(thread.terms).length && <Grid items={Object.entries(thread.terms).map(([key, value]) => [key, value ?? "Çelişkili"])} />}
      {thread.messages.map((message) => <div key={message.id} className={"ix-message " + message.sender}>
        <small>{message.sender === "buyer" ? "Pusula" : thread.name} · {delivery[message.state]} · {businessDate.format(new Date(message.created_at))}</small>
        <p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{message.body}</p>
        {thread.attachments.filter((file) => file.message_id === message.id).map((file) => (
          <a className="ix-button" key={file.id} href={url(path + "/attachments/" + file.id, apiBase)} download>{file.filename}</a>
        ))}
      </div>)}
      <ThreadModelReview key={thread.id} thread={thread.id} sources={modelSources(thread)} canManage={!!data?.can_manage} />
      {data?.can_manage && ["review", "queued", "waiting"].includes(thread.status) &&
        <Action disabled={busy} onClick={() => void action(path + "/threads/" + thread.id + "/handoff", { decision: "taken_over" })}>Görüşmeyi bana devret</Action>}
    </Modal>}
  </>;
}
