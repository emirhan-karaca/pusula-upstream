"use client";

import { useEffect, useRef, useState } from "react";
import { useCampaignAgent } from "../campaign-agent";
import { useIndustrial } from "../context";
import { campaignPath } from "../decision-api";
import { supplierDisplayName } from "../supplier-display";
import type { Workspace } from "../domain";
import { shortDate } from "../format";
import { Messages } from "./outreach-records";
import { Action, Badge, Modal } from "./ui";

const types = [
  ["Satın alma faturası", "Kayıtları incele"], ["Fiyat teklifi", "Doğrulanmış sentetik PNG"],
  ["Proforma fatura", "Dosya analizi kapalı"], ["İrsaliye", "Kayıtları incele"],
  ["Satın alma siparişi", "Kayıtları incele"], ["Teknik ürün belgesi", "Dosya analizi kapalı"],
  ["Sesli satın alma talebi", "Otomatik talep oluşturma kapalı"], ["Sesli tedarikçi teklifi", "Kurgusal ses QA"],
] as const;

function Camera({ close }: { close: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "error">("loading");
  const [captured, setCaptured] = useState(false);
  useEffect(() => {
    let active = true;
    let stream: MediaStream | undefined;
    void (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
        if (!active || !video.current) { stream.getTracks().forEach(track => track.stop()); return; }
        video.current.srcObject = stream;
        setState("ready");
      } catch { if (active) setState("error"); }
    })();
    return () => { active = false; stream?.getTracks().forEach(track => track.stop()); };
  }, []);
  function take() {
    const frame = video.current;
    const surface = canvas.current;
    if (!frame?.videoWidth || !surface) return;
    surface.width = frame.videoWidth;
    surface.height = frame.videoHeight;
    surface.getContext("2d")?.drawImage(frame, 0, 0);
    setCaptured(true);
  }
  return <Modal title="Kamera önizlemesi" onClose={close}>
    <p>Görüntü bu tarayıcıda kalır. Canlı görsel analizde yalnızca doğrulanmış sentetik PNG örnekleri kullanılır.</p>
    {state === "error" && <p role="alert">Kamera açılamadı. Erişim iznini veya cihaz bağlantısını kontrol edin.</p>}
    {state === "loading" && <p role="status">Kamera izni bekleniyor…</p>}
    <video ref={video} autoPlay muted playsInline hidden={captured || state !== "ready"} />
    <canvas ref={canvas} className="ix-camera-frame" hidden={!captured} aria-label="Yerel fotoğraf önizlemesi" />
    <div className="ix-actions">{state === "ready" && (captured ? <Action onClick={() => setCaptured(false)}>Yeniden çek</Action> :
      <Action primary onClick={take}>Fotoğraf çek</Action>)}<Action onClick={close}>Kapat</Action></div>
  </Modal>;
}

export function DocumentIntake({ w }: { w: Workspace }) {
  const { qaUrl, apiBase } = useIndustrial();
  const { value } = useCampaignAgent();
  const [camera, setCamera] = useState(false);
  const [selection, setSelection] = useState<string>();
  const [localFile, setLocalFile] = useState<File>();
  const [intakeError, setIntakeError] = useState("");
  const handoff = useRef<(() => void) | null>(null);
  useEffect(() => () => handoff.current?.(), []);
  const campaign = value?.campaign.id ?? w.rfq.id;
  const sources = (value?.conversations ?? []).flatMap(t => t.messages.filter(m => m.sender === "supplier" && m.mime).map(m => ({ t, m })));
  const current = sources.find(({ m }) => m.id === selection);
  const record = w.documents.find(doc => doc.id === selection);
  function choose(file?: File) {
    if (!file) return;
    if (!/\.(png|wav)$/i.test(file.name)) {
      setLocalFile(undefined);
      setIntakeError("Yerel QA yalnızca doğrulanmış sentetik PNG ve kurgusal WAV kaynaklarını işler.");
      return;
    }
    setIntakeError("");
    setLocalFile(file);
  }
  function openQA() {
    if (!qaUrl || !localFile) return;
    handoff.current?.();
    const target = new URL(qaUrl);
    const nonce = crypto.randomUUID();
    target.searchParams.set("source", localFile.name.toLowerCase().endsWith(".wav") ? "voice" : "image");
    target.searchParams.set("transfer", nonce);
    const receiving = window.open(target, "_blank");
    if (!receiving) { setIntakeError("QA penceresi açılamadı. Açılır pencereye izin verip yeniden deneyin."); return; }
    function ready(event: MessageEvent) {
      if (event.origin !== target.origin || event.source !== receiving || event.data?.type !== "pusula.qa.ready" ||
          event.data.nonce !== nonce) return;
      receiving?.postMessage({ type: "pusula.qa.source", nonce, file: localFile }, target.origin);
      handoff.current?.();
    }
    window.addEventListener("message", ready);
    const timeout = setTimeout(() => {
      handoff.current?.();
      setIntakeError("Yerel QA dosyayı alamadı. QA’yı açıp dosyayı oradan seçin.");
    }, 10_000);
    handoff.current = () => {
      window.removeEventListener("message", ready);
      clearTimeout(timeout);
      handoff.current = null;
    };
  }
  return <>
    <section className="ix-drop ix-intake"
      onDragOver={event => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; }}
      onDrop={event => { event.preventDefault(); if (qaUrl) choose(event.dataTransfer.files[0]); }}>
      <h2>Fotoğraf çekin, dosya bırakın veya konuşun</h2>
      <p>Teklif belgelerini ve sesli yanıtları kaynaklarıyla inceleyin. Görsel ve ses analizi ayrı yerel QA oturumunda yürütülür.</p>
      <div className="ix-actions">
        <Action className="ix-ink" onClick={() => setCamera(true)}>Kamerayı aç</Action>
        {qaUrl ? <>
          <label className="ix-button ix-file-picker">Dosya seç<input type="file" accept=".png,.wav,image/png,audio/wav"
            onChange={event => { choose(event.currentTarget.files?.[0]); event.currentTarget.value = ""; }} /></label>
          <a className="ix-button primary" href={qaUrl + "?source=voice"}>Sesle anlat</a>
        </> : <><Action disabled>Dosya seç</Action><Action primary disabled>Sesle anlat</Action></>}
      </div>
      {localFile && <div className="ix-actions"><span role="status">{localFile.name} · Yerel seçim</span>
        <Action onClick={openQA}>QA’da incele</Action><Action onClick={() => { setLocalFile(undefined); handoff.current?.(); }}>Kaldır</Action></div>}
      {intakeError && <p role="alert">{intakeError}</p>}
      <small>{qaUrl ? "QA · Doğrulanmış sentetik PNG ve kurgusal WAV · Her model gönderimi için ayrı onay" :
        "Yerel analiz oturumu bu ortamda etkin değil. Kayıtlı kaynaklar aşağıda."}</small>
    </section>
    <div className="ix-doc-types ix-type-cards">
      {types.map(([name, note], index) => <div key={name}><span aria-hidden="true">{index > 5 ? "◉" : "▤"}</span>
        <div><b>{name}</b><small>{note}</small></div>
      </div>)}
    </div>
    <section className="ix-list">
      <div className="ix-record-heading ix-label">SON BELGELER</div>
      {sources.map(({ t, m }) => <button className="ix-row" key={m.id} onClick={() => setSelection(m.id)}>
        <span className="grow"><b>{m.mime === "audio/wav" ? "Sesli tedarikçi teklifi" : "Görsel fiyat teklifi"}</b>
          <small>{t.name} · {shortDate(m.created_at, true)}</small></span>
        <Badge tone={m.model_analysis?.status === "failed" ? "red" : "neutral"}>
          {m.model_analysis?.status === "failed" ? "Analiz başarısız" : m.model_analysis?.status === "review" ? "İnceleme bekliyor" : "Kaynak hazır"}
        </Badge>
      </button>)}
      {w.documents.map(doc => <button className="ix-row" key={doc.id} onClick={() => setSelection(doc.id)}>
        <span className="grow"><b>{doc.kind}</b><small>{supplierDisplayName(doc.source)} · {doc.reference}</small></span>
        <Badge tone={doc.status === "approved" ? "green" : "neutral"}>{doc.status === "approved" ? "Onaylı kayıt" : "Kaynak belge"}</Badge>
      </button>)}
      {!sources.length && !w.documents.length && <p className="ix-empty">Henüz belge kaydı yok.</p>}
    </section>
    {camera && <Camera close={() => setCamera(false)} />}
    {current && <Modal title={current.t.name} label="TEKLİF KAYNAĞI" drawer onClose={() => setSelection(undefined)}>
      <Messages rows={[current.m]} path={campaignPath(campaign)} base={apiBase} />
    </Modal>}
    {record && <Modal title={record.kind} label={record.reference} drawer onClose={() => setSelection(undefined)}>
      <p>{supplierDisplayName(record.source)} · {shortDate(record.date, true)}</p>
      <p>{record.note}</p>
    </Modal>}
  </>;
}
