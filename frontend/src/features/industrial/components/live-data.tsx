"use client";

import { useState } from "react";
import { z } from "zod";
import { read, url } from "../api";
import { useIndustrial } from "../context";
import { issueSchema } from "../domain";
import { Action, Grid, Panel } from "./ui";

const gateway = "/api/v2/industrial/data";
const previewSchema = z.object({
  plan_id: z.string().uuid(),
  counts: z.record(z.string(), z.number()),
  sample: z.record(z.string(), z.array(z.record(z.string(), z.unknown()))),
});
const labels: Record<string, string> = {
  suppliers: "Tedarikçi", materials: "Malzeme", inventory: "Stok",
  stock_movements: "Stok hareketi", purchase_records: "Satın alma",
  open_purchase_orders: "Açık sipariş", expected_arrivals: "Beklenen teslimat", production_requirements: "Üretim ihtiyacı",
};
const issues: Record<string, string> = {
  source_conflict: "Aynı kayıt başka bir kaynaktan farklı değerle geldi. Mevcut kayıt korundu.",
  conflicting_purchase_id: "Satın alma kimliği farklı bir kayıtla çakışıyor.",
  duplicate_in_file: "Aynı kayıt kimliği dosyada birden fazla kez kullanılmış.",
  invalid_columns: "Sütunlar eşleşmedi. Başlıkları denetleyin veya eşleştirmeyi düzenleyin.",
  invalid_mapping: "Eşleştirmede dosyada bulunmayan bir sütun var.",
  invalid_value: "Eksik veya geçersiz değer.",
  unknown_supplier: "Tedarikçi kartı bulunamadı.",
  unknown_material: "Malzeme kartı bulunamadı.",
  erp_connection_failed: "ERP bağlantısı veya yanıt biçimi doğrulanamadı.",
};
type Mapping = { source: string; target: string };

export function LiveData({ allowed }: { allowed: boolean }) {
  const { apiBase, refresh } = useIndustrial();
  const [file, setFile] = useState<File>();
  const [mapping, setMapping] = useState<Mapping[]>([]);
  const [columns, setColumns] = useState<string[]>([]);
  const [preview, setPreview] = useState<z.infer<typeof previewSchema>>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const [connectionChecked, setConnectionChecked] = useState(false);

  async function prepare(source: "file" | "erp") {
    setBusy(true);
    setError("");
    setPreview(undefined);
    setSaved(false);
    try {
      if (source === "file" && !file) return;
      const data = Object.fromEntries(mapping.filter((entry) => entry.source.trim() && entry.target)
        .map((entry) => [entry.source.trim().toLowerCase(), entry.target]));
      const query = new URLSearchParams({
        format: file?.name.toLowerCase().endsWith(".xlsx") ? "xlsx" : "csv",
        mapping: JSON.stringify(data),
      });
      const endpoint = gateway + (source === "file" ? "/preview?" + query : "/erp/preview");
      const result = await fetch(url(endpoint, apiBase), {
        method: "POST", credentials: "include", cache: "no-store",
        headers: source === "file" ? { "Content-Type": "application/octet-stream" } : undefined,
        body: source === "file" ? file : undefined, signal: AbortSignal.timeout(30000),
      });
      const payload: unknown = await result.json();
      if (!result.ok) {
        const report = z.object({ detail: z.object({ issues: z.array(issueSchema) }) }).safeParse(payload);
        throw new Error(report.success ? report.data.detail.issues.slice(0, 8).map((issue) =>
          (issue.row ? "Satır " + issue.row + " · " : "") +
          (issue.field ? issue.field + " · " : "") +
          (issues[issue.code] ?? issue.code)).join("\n") : "Önizleme oluşturulamadı. Bağlantıyı ve dosyayı kontrol edin.");
      }
      setPreview(previewSchema.parse(payload));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Veri okunamadı.");
    } finally { setBusy(false); }
  }

  async function commit() {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      await read(gateway + "/plans/" + preview.plan_id + "/commit", { method: "POST" }, apiBase);
      setPreview(undefined);
      setSaved(true);
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Aktarım kaydedilemedi."); }
    finally { setBusy(false); }
  }

  async function addMapping() {
    try {
      if (!columns.length) {
        const fields = z.object({ fields: z.array(z.string()) }).parse(await read(gateway + "/columns", {}, apiBase));
        setColumns(fields.fields);
      }
      setMapping((rows) => [...rows, { source: "", target: "" }]);
    } catch { setError("Sütun listesi alınamadı."); }
  }

  return <Panel>
    <div className="ix-between">
      <h2>Veri aktarımı</h2>
      <a className="ix-button" href="/pusula-veri-sablonu.xlsx" download>Excel şablonu</a>
    </div>
    <p>Dosyayı yükleyin veya bağlı ERP’yi okuyun. Değişiklikleri önizledikten sonra kaydedin.</p>
    {allowed ? <div className="ix-access-form">
      <label>Excel veya CSV dosyası <input type="file" accept=".csv,.xlsx" disabled={busy}
        onChange={(event) => { setFile(event.target.files?.[0]); setPreview(undefined); }} /></label>
      <details>
        <summary>Sütun eşleştirmesini düzelt</summary>
        {mapping.map((entry, index) => <div className="ix-actions" key={index}>
          <label>Dosyadaki başlık <input value={entry.source} disabled={busy} onChange={(event) => {
            setMapping((rows) => rows.map((row, i) => i === index ? { ...row, source: event.target.value } : row));
            setPreview(undefined);
          }} /></label>
          <label>Pusula alanı <select value={entry.target} disabled={busy} onChange={(event) => {
            setMapping((rows) => rows.map((row, i) => i === index ? { ...row, target: event.target.value } : row));
            setPreview(undefined);
          }}><option value="">Alan seçin</option>{columns.map((column) => <option key={column}>{column}</option>)}</select></label>
          <Action disabled={busy} onClick={() => { setMapping((rows) => rows.filter((_, i) => i !== index)); setPreview(undefined); }}>Kaldır</Action>
        </div>)}
        <Action disabled={busy} onClick={() => void addMapping()}>Sütun eşle</Action>
      </details>
      <div className="ix-actions">
        <Action primary disabled={!file || busy} onClick={() => void prepare("file")}>Dosyayı önizle</Action>
        <Action disabled={busy} onClick={() => void prepare("erp")}>ERP verisini önizle</Action>
        <Action disabled={busy} onClick={async () => {
          setBusy(true); setError(""); setConnectionChecked(false);
          try {
            await read(gateway + "/erp/check", { method: "POST" }, apiBase);
            setConnectionChecked(true);
          } catch { setError("ERP bağlantısı doğrulanamadı."); }
          finally { setBusy(false); }
        }}>ERP bağlantısını test et</Action>
      </div>
    </div> : <small>Aktarımı yalnızca planlamacı onaylayabilir.</small>}
    {error && <p role="alert" style={{ whiteSpace: "pre-line" }}>{error}</p>}
    {saved && <p role="status">Veriler kaydedildi. Stok görünümü güncellendi.</p>}
    {connectionChecked && <p role="status">Salt okunur ERP bağlantısı doğrulandı.</p>}
    {preview && <>
      <h3>Aktarım önizlemesi</h3>
      <Grid items={Object.entries(preview.counts).map(([type, count]) => [labels[type] ?? type, count + " değişen kayıt"])} />
      {Object.entries(preview.sample).map(([type, rows]) => <details key={type}>
        <summary>{labels[type] ?? type} örnek satırları</summary>
        {rows.map((row, index) => <p key={index}>{Object.entries(row).filter(([, value]) => value != null)
          .map(([field, value]) => field + " " + String(value)).join(" · ")}</p>)}
      </details>)}
      <Action primary disabled={busy} onClick={() => void commit()}>Aktarımı onayla ve kaydet</Action>
    </>}
  </Panel>;
}
