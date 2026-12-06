"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { FileText, Mic, ScanLine } from "lucide-react";
import { OpportunityScope, useIndustrial } from "../context";
import type { InvoiceSummary } from "../api";
import type { IndustrialDocument, Workspace } from "../domain";
import { DocumentIntake } from "../components/document-intake";
import { PurchaseCapture } from "../components/purchase-opportunity";
import { LiveSavings } from "../components/live-savings";
import { documentLine } from "../domain";
import { money, num, shortDate } from "../format";
import { supplierDisplayName } from "../supplier-display";
import { Action, Badge, Grid, PageHead, Panel, WorkspaceScreen } from "../components/ui";
const DemoDocumentPreview = dynamic(() =>
  import("../mock/document-preview").then((m) => m.DemoDocumentPreview),
);

function Confirmed() {
  const [rows, setRows] = useState<InvoiceSummary[] | null>(null),
    [error, setError] = useState(""),
    [refresh, setRefresh] = useState(0);
  useEffect(() => {
    const ctrl = new AbortController();
    import("../api")
      .then((api) => api.confirmedInvoices(ctrl.signal))
      .then((items) => {
        if (!ctrl.signal.aborted) {
          setRows(items);
          setError("");
        }
      })
      .catch(() => {
        if (!ctrl.signal.aborted) {
          setRows(null);
          setError("Fatura listesi alınamadı.");
        }
      });
    return () => ctrl.abort();
  }, [refresh]);
  return (
    <Panel>
      <div className="ix-between">
        <h2>Onaylı faturalar</h2>
        <Action onClick={() => setRefresh((n) => n + 1)}>Listeyi yenile</Action>
      </div>
      {error ? (
        <p role="alert">{error}</p>
      ) : rows === null ? (
        <p>Faturalar yükleniyor…</p>
      ) : !rows.length ? (
        <p>Bu çalışma alanında onaylı fatura yok.</p>
      ) : (
        rows.map((r) => (
          <div key={r.id} className="ix-row">
            <div className="grow">
              <b>{r.supplier ? supplierDisplayName(r.supplier) : "Tedarikçi belirtilmedi"}</b>
              <small>
                {r.invoiceNumber ?? "Belge numarası belirtilmedi"} · {r.date ?? "Tarih belirtilmedi"}
              </small>
            </div>
            <span>{r.total == null ? "—" : num(r.total, 2) + " " + (r.currency ?? "")}</span>
          </div>
        ))
      )}
      {process.env.NEXT_PUBLIC_USE_MOCK_API === "false" && (
        <Link className="ix-button" href="/capture?type=invoice" prefetch={false}>
          Fatura inceleme akışını aç
        </Link>
      )}
    </Panel>
  );
}
function Review({ doc: d, onBack }: { doc: IndustrialDocument; onBack: () => void }) {
  const { run, busy } = useIndustrial();
  const [lines, setLines] = useState(d.lines),
    [checked, setChecked] = useState(false);
  const valid = documentLine.array().safeParse(lines).success;
  const difference = lines.reduce(
    (sum, l) =>
      sum + (l.expectedPrice === null ? 0 : Math.round((l.unitPrice - l.expectedPrice) * l.quantity)),
    0,
  );
  const approved = d.status === "approved";
  return (
    <>
      <div>
        <Action onClick={onBack}>← Belge türleri</Action>
      </div>
      <Panel>
        <div className="ix-label">
          {d.kind.toLocaleUpperCase("tr")} · {shortDate(d.date, true)}
        </div>
        <h2>
          {d.reference} · {supplierDisplayName(d.source)}
        </h2>
        {d.transcript && <blockquote>“{d.transcript}”</blockquote>}
        {d.note && <p>{d.note}</p>}
        {d.fields.length > 0 && <Grid items={d.fields} />}
        {lines.map((l, i) => (
          <fieldset key={i} disabled={approved || busy} className="ix-line-fields">
            <legend>BELGEDE · {l.raw}</legend>
            <label>
              Malzeme
              <input
                value={l.name}
                onChange={(e) =>
                  setLines(lines.map((v, j) => (j === i ? { ...v, name: e.target.value } : v)))
                }
              />
            </label>
            <label>
              Miktar ({l.unit})
              <input
                type="number"
                min="0.001"
                step="any"
                value={Number.isFinite(l.quantity) ? l.quantity : ""}
                onChange={(e) =>
                  setLines(lines.map((v, j) => (j === i ? { ...v, quantity: e.target.valueAsNumber } : v)))
                }
              />
            </label>
            <label>
              Birim fiyat (TL)
              <input
                type="number"
                min="0"
                step="0.01"
                value={Number.isFinite(l.unitPrice) ? l.unitPrice / 100 : ""}
                onChange={(e) =>
                  setLines(
                    lines.map((v, j) =>
                      j === i ? { ...v, unitPrice: Math.round(e.target.valueAsNumber * 100) } : v,
                    ),
                  )
                }
              />
            </label>
          </fieldset>
        ))}
        {lines.length > 0 && valid && (
          <p>
            <b>
              Toplam ·{" "}
              {money(
                lines.reduce((n, l) => n + Math.round(l.quantity * l.unitPrice), 0),
                2,
              )}{" "}
              + KDV
            </b>
          </p>
        )}
        {valid && difference !== 0 && (
          <div className="ix-notice warning">
            Sipariş fiyatıyla olası fark {money(difference, 2)}. Kaynağı kontrol edin.
          </div>
        )}
        {approved ? (
          <Badge tone="green">Kullanıcı onayıyla kaydedildi</Badge>
        ) : (
          <>
            <label className="ix-check">
              <input type="checkbox" checked={checked} onChange={(e) => setChecked(e.target.checked)} />
              Alanları ve varsa farkları kontrol ettim
            </label>
            <Action
              primary
              disabled={busy || !valid || !checked}
              onClick={() => void run({ type: "approve-document", documentId: d.id, lines, checked })}
            >
              Onayla ve kaydet
            </Action>
          </>
        )}
      </Panel>
    </>
  );
}
function Library({ w }: { w: Workspace }) {
  const { mode, run, busy } = useIndustrial(),
    [id, setId] = useState<string | null>(null);
  const [previewId, setPreviewId] = useState<string | null>(null);
  const selected = w.documents.find((d) => d.id === id);
  const preview = w.documents.find((d) => d.id === previewId);
  const review = useCallback(async () => {
    if (previewId && (await run({ type: "review-document", documentId: previewId }))) {
      setId(previewId);
      setPreviewId(null);
    }
  }, [run, previewId]);
  const open = async (d: IndustrialDocument) => {
    if (mode === "mock" && d.status === "available") {
      setPreviewId(d.id);
      return;
    }
    if (d.status !== "available" || (await run({ type: "review-document", documentId: d.id }))) setId(d.id);
  };
  const sample = w.documents.find((d) => d.lines.length > 0),
    voice = w.documents.find((d) => d.transcript);
  if (selected) return <Review key={selected.id} doc={selected} onBack={() => setId(null)} />;
  if (mode === "mock" && preview)
    return (
      <DemoDocumentPreview key={preview.id} doc={preview} review={review} back={() => setPreviewId(null)} />
    );
  return (
    <>
      {mode === "mock" && <PurchaseCapture w={w} />}
      <div className="ix-drop">
        <ScanLine size={28} />
        <h2>{mode === "mock" ? "Sentetik belge veya ses kaydı seçin" : "Belgeler ve ses kayıtları"}</h2>
        <p>Çıkarılan alanları kontrol edip onaylayın.</p>
        <div className="ix-actions">
          {sample && (
            <Action primary disabled={busy} onClick={() => void open(sample)}>
              Belgeyi incele
            </Action>
          )}
          {voice && (
            <Action disabled={busy} onClick={() => void open(voice)}>
              Sesli talebi incele
            </Action>
          )}
        </div>
      </div>
      {mode === "mock" && <div className="ix-label">DEMO · DOĞRULANMIŞ SENTETİK ÖRNEKLER</div>}
      <div className="ix-doc-types">
        {w.documents.map((d) => (
          <button key={d.id} disabled={busy} onClick={() => void open(d)}>
            {d.transcript ? <Mic size={17} /> : <FileText size={17} />}
            <b>{d.kind}</b>
          </button>
        ))}
      </div>
      <div>
        <div className="ix-label section-label">SON BELGELER</div>
        <div className="ix-list">
          {w.documents.map((d) => (
            <button className="ix-row" key={d.id} onClick={() => void open(d)}>
              <div className="grow">
                <b>{d.kind}</b>
                <small>
                  {d.source} · {d.reference}
                </small>
              </div>
              <Badge tone={d.status === "approved" ? "green" : "neutral"}>
                {d.status === "approved"
                  ? "Onaylandı"
                  : d.status === "review"
                    ? "Kontrol bekliyor"
                    : "Kaynak belge"}
              </Badge>
            </button>
          ))}
        </div>
      </div>
    </>
  );
}
function DocumentsContent() {
  const { mode, data, separateApi, needsLogin, loading, qaUrl } = useIndustrial();
  return (
    <div className="ix-page">
      <PageHead label={"BELGE VE SESLİ VERİ GİRİŞİ" + (qaUrl ? " · MUSE GLIMMER · MUSE VOICE TRANSCRIBE" : "")} title="Belgeyi verin, gerisini Pusula okusun." />
      {mode === "api" && !separateApi && !data?.foundation && !needsLogin && !loading && <Confirmed />}
      <WorkspaceScreen>
        {(w) =>
          w.foundation?.dataset === "live" ? (
            <><LiveSavings w={w} /><Panel><p>Satın alma kayıtlarını veri bağlantıları ekranından aktarabilirsiniz.</p></Panel><Library w={w} /></>
          ) : w.foundation ? (
            <DocumentIntake w={w} />
          ) : (
            <Library w={w} />
          )
        }
      </WorkspaceScreen>
    </div>
  );
}

function SelectedDocuments() {
  const opportunity = useSearchParams().get("flow") === "opportunity";
  return <OpportunityScope enabled={opportunity}><DocumentsContent /></OpportunityScope>;
}

export function DocumentsScreen() {
  return <Suspense fallback={<Panel><p role="status">Belgeler yükleniyor…</p></Panel>}><SelectedDocuments /></Suspense>;
}
