"use client";

import Image from "next/image";
import { useSearchParams } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { startMicrophone } from "./audio";
import { TranscriptReview } from "./transcript-review";
import { VoiceComparison, voiceModels, type VoiceModel } from "./voice-comparison";

const API = "http://127.0.0.1:8225/api/v2/industrial";
const QA = API + "/manual-qa";

type Availability = {
  budget: { limit: number; used_or_reserved: number };
  samples: string[];
  max_audio_seconds: number;
  max_audio_bytes: number;
  max_image_bytes: number;
};
type Analysis = {
  model?: string;
  httpStatus?: number;
  provider?: string;
  providerMs?: number;
  status: "review" | "failed";
  validTool?: boolean;
  validSchema?: boolean;
  actionStatus?: string;
  fields: Record<string, string | number>;
  transcript?: string;
  normalizedTranscript?: string;
  citedFields?: Record<string, { value: string; source: string }>;
  uncertainFields?: string[];
  unreportedFields?: string[];
  voiceTerms?: Record<string, string | number>;
  commercialExtractionStatus?: "reported" | "unresolved";
  finance?: string;
  missing?: string[];
  missingField?: string;
};
type Run = {
  id: string;
  source_sha256: string;
  source_message: string;
  operation: "image" | "voice" | "text";
  stt_model?: VoiceModel | null;
  catalog_match?: string | null;
  catalog_technical_review?: string | null;
  versions?: TranscriptVersion[];
  review_required: boolean;
  task_state: string;
  ledger_status: "unknown" | "reserved" | "settled" | null;
  actual_usd: number | null;
  reserved_usd?: number | null;
  dispatch?: string;
  analysis: Analysis | null;
};

type TranscriptVersion = { id: string; text: string; kind: "normalized" | "corrected"; sha256: string };

const labels: Record<string, string> = {
  code: "Ürün kodu", description: "Açıklama", quantity: "Miktar", unit: "Birim",
  priceUnit: "Fiyat birimi", unitPrice: "Birim fiyat", currency: "Para birimi",
  discountPct: "İskonto (%)", vatPct: "KDV (%)", freight: "Nakliye",
  subtotal: "Ara toplam", total: "Genel toplam", delivery: "Teslim tarihi",
  paymentDays: "Ödeme vadesi (gün)", warranty: "Garanti", returns: "İade",
  validUntil: "Geçerlilik", specification: "Teknik özellik", stock: "Stok durumu",
  stockQuantity: "Stok miktarı", stockUnit: "Stok birimi", deliveryDays: "Teslim süresi (gün)",
  deliveryDayType: "Teslim süresi gün türü",
  futureQuantity: "Gelecekte teslim edilebilir miktar", futureUnit: "Gelecek teslim birimi",
  codeQualifier: "Teknik kod eki", alternativeCode: "Alternatif ürün kodu",
};
const finance: Record<string, string> = {
  matched: "Tutarlar hesapla eşleşiyor", incomplete: "Mutabakat için finansal alanlar eksik",
  conflicting: "Belgedeki tutarlar hesapla çelişiyor",
};

async function request<T>(url: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(url, { ...options, credentials: "include", cache: "no-store" });
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw new Error(typeof failure?.detail === "string" ? failure.detail : `Yerel QA isteği başarısız (HTTP ${response.status}).`);
  }
  return response.status === 204 ? (undefined as T) : response.json() as Promise<T>;
}

function Preview({ src, voice }: { src: string; voice: boolean }) {
  return voice
    ? <audio controls preload="metadata" src={src} aria-label="Özgün ses kaydı" />
    : <Image className="qa-preview" unoptimized width={600} height={350} src={src} alt="Özgün sentetik teklif" />;
}

function Result({ run }: { run: Run }) {
  const { analysis } = run;
  const fields = { ...analysis?.fields, ...analysis?.voiceTerms };
  const mediaVoice = run.operation === "voice";
  const source = `${QA}/runs/${run.id}/source`;
  const status = analysis?.status === "review"
    ? "Gözlem kaydedildi, insan incelemesi gerekli."
    : analysis?.status === "failed"
      ? "Canlı model analizi başarısız."
      : run.dispatch === "denied"
        ? "Çağrı başlatılamadı. Bütçe ve QA yetkisini kontrol edin."
        : "Henüz doğrulanmış model sonucu yok. Kaydı sorgulayabilirsiniz.";
  return (
    <section aria-label="Canlı QA sonucu">
      <h2>Kaynağa bağlı sonuç</h2>
      <p role="status">{status}</p>
      <Preview src={source} voice={run.operation === "voice"} />
      <p><a href={source} target="_blank" rel="noreferrer">Özgün kaynağı aç</a></p>
      <dl>
        <dt>Kaynak kimliği</dt><dd>{run.source_message}</dd>
        <dt>SHA-256</dt><dd><small>{run.source_sha256}</small></dd>
        <dt>Model</dt><dd>{analysis?.model ?? "—"}</dd>
        <dt>HTTP / gecikme</dt><dd>{analysis?.httpStatus ?? "—"}{analysis?.providerMs !== undefined && ` / ${analysis.providerMs} ms`}</dd>
        <dt>Harcama</dt><dd>{run.actual_usd === null ? (run.ledger_status === "unknown" ? "Belirsiz, rezervasyon korunuyor" : "—") : `${run.actual_usd.toFixed(8)} USD`}</dd>
        {run.reserved_usd != null && <><dt>İstek rezervasyonu</dt><dd>{run.reserved_usd.toFixed(8)} USD</dd></>}
        <dt>Şema</dt><dd>{analysis?.validSchema === true ? "Geçti" : analysis?.validSchema === false ? "Reddedildi" : "—"}</dd>
        {run.operation === "image" && <><dt>Araç çağrısı</dt><dd>{analysis?.validTool ? "Sağlayıcının araç çağrısı doğrulandı" : "—"}</dd></>}
        <dt>Finansal kontrol</dt><dd>{analysis?.finance ? finance[analysis.finance] : "—"}</dd>
        <dt>İnsan incelemesi</dt><dd>{run.review_required ? "Açık" : "—"}</dd>
      </dl>
      {mediaVoice && <>
        <TranscriptReview key={run.id} transcript={analysis?.transcript} normalized={analysis?.normalizedTranscript ?? analysis?.transcript} />
        {analysis?.transcript && <TranscriptPipeline key={run.id} run={run} />}
      </>}
      {(mediaVoice || Object.keys(fields).length > 0) && <><h2>Yapılandırılmış ticari alanlar</h2>
        {mediaVoice && <p>{analysis?.commercialExtractionStatus === "reported"
          ? "Transkriptten çıkarılan alanlar insan incelemesine açık."
          : "Yapılandırılmış ticari alan bildirilemedi."}</p>}
        <dl>{Object.entries(fields).map(([key, value]) => (
          <Field key={key} label={labels[key] ?? key} value={value} />
        ))}</dl>
      </>}
      {analysis?.missing?.length ? <p>Bilinmiyor · {analysis.missing.map(key => labels[key] ?? key).join(", ")}</p> : null}
    </section>
  );
}

function TranscriptPipeline({ run }: { run: Run }) {
  const normalized = run.analysis?.normalizedTranscript ?? run.analysis?.transcript ?? "";
  const [draft, setDraft] = useState(normalized);
  const [version, setVersion] = useState<TranscriptVersion>();
  const [approved, setApproved] = useState(false);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState("");
  const [second, setSecond] = useState<Run>();
  const [truth, setTruth] = useState<Record<string, string>>({});
  const cited = second?.analysis?.citedFields ?? {};
  const reviewed = Object.entries(truth).filter(([, value]) => value.trim());
  const numericFields = ["quantity", "stockQuantity", "futureQuantity", "unitPrice", "deliveryDays", "paymentDays"];
  const numeric = (value: string) => Number(value.includes(",") ? value.replaceAll(".", "").replace(",", ".") : value);
  const correct = reviewed.filter(([key, value]) => {
    const actual = cited[key]?.value;
    if (actual === undefined) return false;
    return numericFields.includes(key) ? numeric(actual) === numeric(value.trim()) : actual === value.trim();
  }).length;

  async function save(correction?: string) {
    setPending(true);
    setApproved(false);
    setVersion(undefined);
    setFailure("");
    try {
      setVersion(await request<TranscriptVersion>(QA + "/runs/" + run.id + "/transcripts", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(correction === undefined ? {} : { correction }),
      }));
    } catch (error) { setFailure((error as Error).message); }
    finally { setPending(false); }
  }

  async function analyzeVersion() {
    if (!version || !approved || pending) return;
    setPending(true);
    setApproved(false);
    setFailure("");
    setSecond(undefined);
    setTruth({});
    try {
      setSecond(await request<Run>(QA + "/runs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: crypto.randomUUID(), operation: "text", transcript_id: version.id,
          sha256: version.sha256, fictionalOnly: true, providerConsent: true }),
      }));
    } catch (error) { setFailure((error as Error).message); }
    finally { setPending(false); }
  }

  return <div className="qa-stack">
    <h2>Normalize edilmiş transkript</h2>
    <p>{normalized}</p>
    <p>Ham kayıt ve transkript korunur. Bu aşamada yalnızca seçilen metin Together üzerinden Muse Glimmer’a gönderilir.</p>
    <label>Dinleyerek yaptığınız düzeltme
      <textarea rows={3} disabled={pending} value={draft} maxLength={12000} onChange={event => {
        setDraft(event.target.value); setVersion(undefined); setApproved(false);
      }} />
    </label>
    <div className="qa-actions">
      <button disabled={pending} onClick={() => void save()}>Normalize metni seç</button>
      <button disabled={pending || !draft.trim()} onClick={() => void save(draft)}>Düzeltmeyi ayrı sürüm olarak kaydet</button>
    </div>
    {version && <>
      <p>{version.kind === "corrected" ? "Seçilen kullanıcı düzeltmesi" : "Seçilen normalize sürüm"}</p>
      <blockquote>{version.text}</blockquote>
      <label><input type="checkbox" checked={approved} disabled={pending} onChange={event => setApproved(event.target.checked)} />
        Bu sürümün kurgusal içeriğini bir canlı Glimmer çağrısıyla göndermeyi onaylıyorum.</label>
      <button disabled={!approved || pending} onClick={() => void analyzeVersion()}>Glimmer ile metni analiz et</button>
    </>}
    {failure && <p role="alert">{failure}</p>}
    {second && <div className="qa-stack">
      <h2>Glimmer ticari gözlemi</h2>
      <p role="status">{second.analysis?.status === "review" ? "İnsan incelemesi gerekli." : "Canlı analiz doğrulanamadı."}</p>
      <p>Teknik katalog eşleşmesi · {second.catalog_match ?? "Eşleşme yok veya kod belirsiz"}
        {second.catalog_technical_review && " · " + ({
          code_match: "Kod eşleşti, teknik uygunluk inceleme bekliyor",
          qualifier_review: "Teknik kod eki kaynakta doğrulanamadı",
          qualifier_match: "Kod eki katalogla eşleşiyor",
          qualifier_conflict: "Kod eki katalogla çelişiyor",
        }[second.catalog_technical_review] ?? second.catalog_technical_review)}</p>
      <p>Finansal doğrulama · {second.analysis?.finance ? finance[second.analysis.finance] : "—"}</p>
      {second.analysis?.uncertainFields?.length ? <p>Belirsiz veya çelişkili · {second.analysis.uncertainFields.map(key => labels[key] ?? key).join(", ")}</p> : null}
      {second.analysis?.unreportedFields?.length ? <p>Kaynakta tanınan ancak Glimmer’ın bildirmediği alanlar · {second.analysis.unreportedFields.map(key => labels[key] ?? key).join(", ")}</p> : null}
      <dl>{Object.entries(cited).map(([key, item]) => (
        <Field key={key} label={labels[key] ?? key} value={`${item.value} · Kaynak: ${item.source}`} />
      ))}</dl>
      <details><summary>Ticari alan doğruluğunu ölç</summary>
        {Object.keys(labels).map(key => <label key={key}>{labels[key]}
          <input value={truth[key] ?? ""} onChange={event => setTruth({ ...truth, [key]: event.target.value })} />
        </label>)}
        <p>{reviewed.length ? `Tam değer eşleşmesi · ${correct}/${reviewed.length}` : "Beklenen alanları girin. Karşılaştırma tarayıcıda yapılır."}</p>
      </details>
    </div>}
  </div>;
}

function Field({ label, value }: { label: string; value: string | number }) {
  const translated: Record<string, string> = {
    available: "Stokta var", unavailable: "Stokta yok", business: "İş günü", calendar: "Takvim günü",
  };
  return <><dt>{label}</dt><dd>{typeof value === "string" ? translated[value] ?? value : value}</dd></>;
}

export function ManualQA() {
  const params = useSearchParams();
  const input = params.get("source");
  const transfer = params.get("transfer");
  const [availability, setAvailability] = useState<Availability>();
  const [kind, setKind] = useState<"image" | "voice">(input === "image" ? "image" : "voice");
  const [voiceModel, setVoiceModel] = useState<VoiceModel>("meta/muse-voice-transcribe-1.0");
  const [voiceRuns, setVoiceRuns] = useState<Partial<Record<VoiceModel, Run>>>({});
  const [file, setFile] = useState<File>();
  const [preview, setPreview] = useState<string>();
  const [fictional, setFictional] = useState(false);
  const [consent, setConsent] = useState(false);
  const [phase, setPhase] = useState<"idle" | "connecting" | "recording" | "sending">("idle");
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Run>();
  const [lastId, setLastId] = useState<string>();
  const stop = useRef<((keep?: boolean) => void) | null>(null);
  const captureController = useRef<AbortController | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const occupied = useRef(false);
  const sourceGeneration = useRef(0);

  useEffect(() => {
    void request<Availability>(QA + "/status").then(setAvailability).catch(() => {});
    return () => captureController.current?.abort();
  }, []);

  useEffect(() => {
    if (preview) return () => URL.revokeObjectURL(preview);
  }, [preview]);

  const source = useCallback((next?: File) => {
    sourceGeneration.current++;
    setFile(next);
    setPreview(next ? URL.createObjectURL(next) : undefined);
    setFictional(false);
    setConsent(false);
    setVoiceRuns({});
    setResult(undefined);
    setLastId(undefined);
    setError("");
  }, []);

  useEffect(() => {
    const origin = window.location.origin.replace(/:3225$/, ":3202");
    const opener = window.opener as Window | null;
    if (!opener || !transfer || !/^[a-f0-9-]{36}$/.test(transfer) ||
        !/^http:\/\/(127\.0\.0\.1|localhost):3202$/.test(origin)) return;
    function receive(event: MessageEvent) {
      if (event.origin !== origin || event.source !== opener || event.data?.type !== "pusula.qa.source" ||
          event.data.nonce !== transfer || !(event.data.file instanceof File)) return;
      const file = event.data.file;
      if (file.size > 16 * 1024 * 1024 || !(input === "image" ? /\.png$/i : /\.wav$/i).test(file.name)) return;
      source(file);
      window.removeEventListener("message", receive);
      window.opener = null;
    }
    window.addEventListener("message", receive);
    opener.postMessage({ type: "pusula.qa.ready", nonce: transfer }, origin);
    return () => window.removeEventListener("message", receive);
  }, [input, source, transfer]);

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    setError("");
    try {
      await request<void>(API + "/session", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: fields.get("username"), password: fields.get("password") }),
      });
      setAvailability(await request<Availability>(QA + "/status"));
    } catch (err) { setError((err as Error).message); }
  }

  async function record() {
    if (occupied.current || !availability) return;
    occupied.current = true;
    if (fileInput.current) fileInput.current.value = "";
    source();
    setElapsed(0);
    setPhase("connecting");
    const controller = new AbortController();
    captureController.current = controller;
    try {
      stop.current = await startMicrophone(availability.max_audio_seconds, setElapsed, capture => {
        occupied.current = false;
        stop.current = null;
        captureController.current = null;
        setPhase("idle");
        if (capture instanceof Error) setError(capture.message);
        else source(capture);
      }, controller.signal);
      setPhase("recording");
    } catch (err) {
      if (controller.signal.aborted) return;
      captureController.current = null;
      occupied.current = false;
      setPhase("idle");
      setError(err instanceof Error ? err.message : "Mikrofon açılamadı.");
    }
  }

  async function send() {
    if (occupied.current || !availability || !file || !fictional || !consent) return;
    const maxBytes = kind === "voice" ? availability.max_audio_bytes : availability.max_image_bytes;
    if (file.size < 44 || file.size > maxBytes) {
      setError(`Dosya boyutu geçersiz. Üst sınır ${maxBytes / 1048576} MiB.`);
      return;
    }
    occupied.current = true;
    const id = crypto.randomUUID();
    setPhase("sending");
    setLastId(id);
    setResult(undefined);
    setConsent(false);
    setError("");
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
      const sha256 = Array.from(hash, byte => byte.toString(16).padStart(2, "0")).join("");
      let text = "";
      for (let i = 0; i < bytes.length; i += 8192) text += String.fromCharCode(...bytes.subarray(i, i + 8192));
      const data = btoa(text);
      const run = await request<Run>(QA + "/runs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id, operation: kind, sha256, data, fictionalOnly: true, providerConsent: true,
          ...(kind === "voice" ? { stt_model: voiceModel } : {}) }),
      });
      setResult(run);
      if (kind === "voice") setVoiceRuns(previous => ({ ...previous, [voiceModel]: run }));
      setAvailability(await request<Availability>(QA + "/status"));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      occupied.current = false;
      setPhase("idle");
    }
  }

  async function refresh() {
    if (!lastId) return;
    const generation = sourceGeneration.current;
    setError("");
    try {
      const run = await request<Run>(QA + "/runs/" + lastId);
      if (generation !== sourceGeneration.current) return;
      setResult(run);
      const selected = run.stt_model;
      if (selected) setVoiceRuns(previous => ({ ...previous, [selected]: run }));
      setAvailability(await request<Availability>(QA + "/status"));
    } catch (err) { setError((err as Error).message); }
  }

  const busy = phase !== "idle";
  const model = kind === "voice" ? voiceModels[voiceModel] : "Muse Glimmer";
  const formatTime = (seconds: number) =>
    `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${(seconds % 60).toString().padStart(2, "0")}`;
  return (
    <main className="qa-layout">
      <header><small>Pusula · Yerel manuel test</small><h1>Canlı model QA</h1><p>Sentetik teklifleri ve kurgusal ses kayıtlarını ayrı QA ortamında doğrulayın.</p></header>
      {error && <p role="alert">{error}</p>}
      {!availability ? (
        <section><h2>QA oturumu</h2><form className="qa-login" onSubmit={signIn}>
          <label>Kullanıcı adı<input name="username" autoComplete="username" required defaultValue="demirtas" /></label>
          <label>QA parolası<input name="password" type="password" autoComplete="current-password" required /></label>
          <button data-primary="true">Oturum aç</button>
        </form></section>
      ) : (
        <>
          <section aria-label="Kaynak seçimi" className="qa-stack">
            <h2>1. Kaynağı seçin ve önizleyin</h2>
            <div className="qa-actions">
              <button type="button" data-primary={kind === "voice"} disabled={busy} onClick={() => { setKind("voice"); source(); }}>Ses</button>
              <button type="button" data-primary={kind === "image"} disabled={busy} onClick={() => { setKind("image"); source(); }}>Teklif görseli</button>
            </div>
            {kind === "voice" ? <>
              <p>En fazla {availability.max_audio_seconds} saniye kaydedin veya {availability.max_audio_bytes / 1048576} MiB boyuta kadar mono PCM16 WAV yükleyin.</p>
              <div className="qa-actions">
                {phase === "recording"
                  ? <>
                    <button type="button" onClick={() => stop.current?.()}>Kaydı durdur</button>
                    <span role="timer" aria-label="Geçen kayıt süresi">{formatTime(elapsed)} / {formatTime(availability.max_audio_seconds)}</span>
                  </>
                  : <button type="button" disabled={busy} onClick={() => void record()}>{phase === "connecting" ? "Mikrofon izni bekleniyor…" : "Kaydı başlat"}</button>}
                {file && !busy && <button type="button" onClick={() => {
                  if (fileInput.current) fileInput.current.value = "";
                  source();
                  setElapsed(0);
                }}>Kaydı sil</button>}
              </div>
            </> : <p>Yüklemek için sunucu özetleriyle doğrulanmış örnekler: {availability.samples.map(name => (
              <span key={name}><a href={QA + "/samples/" + name}>{name}</a>{" "}</span>
            ))}</p>}
            <label className="qa-drop" onDragOver={event => event.preventDefault()} onDrop={event => {
              event.preventDefault();
              if (busy) return;
              if (fileInput.current) fileInput.current.value = "";
              source(event.dataTransfer.files[0]);
            }}>{kind === "voice" ? "WAV yükle veya bırak" : "Sentetik PNG yükle veya bırak"}
              <input ref={fileInput} key={kind} disabled={busy} type="file" accept={kind === "voice" ? ".wav,audio/wav" : ".png,image/png"}
                onChange={event => source(event.target.files?.[0])} />
            </label>
            {preview && <Preview src={preview} voice={kind === "voice"} />}
          </section>
          <section className="qa-stack">
            <h2>2. Sağlayıcıya tek gönderimi onaylayın</h2>
            {kind === "voice" && <label>Transkripsiyon modeli
              <select value={voiceModel} disabled={busy} onChange={event => {
                setVoiceModel(event.target.value as VoiceModel);
                setConsent(false);
              }}>
                {Object.entries(voiceModels).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label>}
            <p>Seçili {kind === "voice" ? "ses kaydı, sesiniz dahil" : "görsel"}, OpenRouter üzerinden {model} sağlayıcısına iletilir. Dosya seçme ve önizleme yereldir.</p>
            {kind === "voice" && <p>Karşılaştırmak için aynı kaydı seçili tutup ikinci modeli ayrıca onaylayın. Whisper Türkçe dil koduyla çağrılır. Glimmer aşaması, seçilen transkript için ayrı bir onaydan sonra çalışır.</p>}
            <p>QA harcaması veya rezervasyonu · {availability.budget.used_or_reserved.toFixed(8)} / {availability.budget.limit.toFixed(2)} USD</p>
            <label><input type="checkbox" disabled={!file || busy} checked={fictional} onChange={event => setFictional(event.target.checked)} />
              Kaynak yalnızca kurgusal ticari veriler içeriyor. Müşteri verisi, gizli bilgi veya gerçek belge içermiyor.</label>
            <label><input type="checkbox" disabled={!file || busy} checked={consent} onChange={event => setConsent(event.target.checked)} />
              Bu kaynağın üçüncü taraf model sağlayıcısına bir kez gönderilmesine onay veriyorum.</label>
            <div className="qa-actions">
              <button data-primary="true" disabled={!file || !fictional || !consent || busy} onClick={() => void send()}>{phase === "sending" ? "Canlı sonuç bekleniyor…" : `${model} ile canlı analiz başlat`}</button>
              {lastId && <button disabled={busy} onClick={() => void refresh()}>Sonucu sorgula</button>}
            </div>
          </section>
          {kind === "voice" && (voiceRuns["meta/muse-voice-transcribe-1.0"] || voiceRuns["openai/whisper-large-v3"]) && (
            <VoiceComparison key={preview} runs={voiceRuns} onInspect={selected => setResult(voiceRuns[selected])} />
          )}
          {result && <Result key={result.id} run={result} />}
        </>
      )}
    </main>
  );
}
