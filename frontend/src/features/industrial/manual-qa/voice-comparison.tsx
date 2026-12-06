import { useState } from "react";
import { distance, words } from "./transcript-review";

export const voiceModels = {
  "meta/muse-voice-transcribe-1.0": "Muse Voice Transcribe",
  "openai/whisper-large-v3": "Whisper Large V3",
} as const;
export type VoiceModel = keyof typeof voiceModels;

type ComparisonRun = {
  source_sha256: string;
  actual_usd: number | null;
  analysis: {
    status: "review" | "failed";
    transcript?: string;
    fields: Record<string, string | number>;
    voiceTerms?: Record<string, string | number>;
    providerMs?: number;
  } | null;
};

const critical = {
  code: "Teknik ürün kodu", stock: "Stok durumu", stockQuantity: "Stok miktarı", stockUnit: "Stok birimi",
  quantity: "Miktar", unit: "Birim", unitPrice: "Birim fiyat", currency: "Para birimi", delivery: "Teslim tarihi",
  deliveryDays: "Teslim süresi", deliveryDayType: "Teslim süresi türü", paymentDays: "Ödeme vadesi",
};
const numberFields = new Set(["stockQuantity", "quantity", "unitPrice", "deliveryDays", "paymentDays"]);
function equivalent(key: string, first: string | number | undefined, second: string | number | undefined) {
  if (first === undefined || second === undefined) return first === second;
  const a = String(first).trim();
  const b = String(second).trim();
  if (!numberFields.has(key)) return a.toLocaleLowerCase("tr") === b.toLocaleLowerCase("tr");
  const canonical = (v: string) => Number(v.includes(",") ? v.replaceAll(".", "").replace(",", ".") : v);
  return canonical(a) === canonical(b);
}

export function VoiceComparison({ runs, onInspect }: {
  runs: Partial<Record<VoiceModel, ComparisonRun>>;
  onInspect: (model: VoiceModel) => void;
}) {
  const [reference, setReference] = useState("");
  const [truth, setTruth] = useState<Record<string, string>>({});
  const hashes = new Set(Object.values(runs).flatMap(run => run ? [run.source_sha256] : []));
  if (hashes.size > 1) {
    return <section role="alert">Kaynak özetleri farklı. Karşılaştırma için iki modelde aynı kaydı kullanın.</section>;
  }
  const referenceWords = words(reference);
  const referenceChars = Array.from(referenceWords.join(" "));
  const models = Object.keys(voiceModels) as VoiceModel[];
  const terms = models.map(model => ({ ...runs[model]?.analysis?.fields, ...runs[model]?.analysis?.voiceTerms }));
  const complete = models.every(model => !!runs[model]?.analysis?.transcript);
  const conflicts = complete ? Object.entries(critical).filter(([key]) => !equivalent(key, terms[0][key], terms[1][key])) : [];
  const expected = Object.entries(truth).filter(([, value]) => value.trim());
  const percent = (a: number, b: number) => (a / b).toLocaleString("tr-TR", { style: "percent", maximumFractionDigits: 2 });

  return <section aria-label="Ses modellerini karşılaştır" className="qa-stack">
    <h2>Aynı kaynak, iki model</h2>
    <label>Ortak referans transkript
      <textarea maxLength={3000} rows={3} value={reference} onChange={event => setReference(event.target.value)} />
    </label>
    {conflicts.length > 0 && <p role="alert">İnsan incelemesi gerekli · {conflicts.map(([, title]) => title).join(", ")}</p>}
    <div className="qa-compare">
      {models.map((model, index) => {
        const run = runs[model];
        const transcript = run?.analysis?.transcript;
        const actualWords = words(transcript ?? "");
        const found = expected.filter(([key, value]) => equivalent(key, terms[index][key], value)).length;
        return <article key={model} className="qa-stack">
          <h3>{voiceModels[model]}</h3>
          <p>{transcript || (run ? "Canlı transkript alınamadı." : "Bu model için henüz onaylı çağrı yok.")}</p>
          <dl>
            <dt>WER</dt><dd>{referenceWords.length && transcript ? percent(distance(referenceWords, actualWords), referenceWords.length) : "—"}</dd>
            <dt>CER</dt><dd>{referenceChars.length && transcript ? percent(distance(referenceChars, Array.from(actualWords.join(" "))), referenceChars.length) : "—"}</dd>
            <dt>Ticari alan doğruluğu</dt><dd>{expected.length && transcript ? `${found}/${expected.length}` : "—"}</dd>
            <dt>Sağlayıcı gecikmesi</dt><dd>{run?.analysis?.providerMs != null ? `${run.analysis.providerMs} ms` : "—"}</dd>
            <dt>Gerçek maliyet</dt><dd>{run?.actual_usd != null ? `${run.actual_usd.toFixed(8)} USD` : "—"}</dd>
          </dl>
          {run && <button type="button" onClick={() => onInspect(model)}>Sonucu ve kaynak alanlarını incele</button>}
        </article>;
      })}
    </div>
    <details>
      <summary>Ticari alanları karşılaştır ve beklenen değerleri gir</summary>
      <table>
        <thead><tr><th scope="col">Alan</th><th scope="col">Muse</th><th scope="col">Whisper</th><th scope="col">Beklenen değer</th></tr></thead>
        <tbody>{Object.entries(critical).map(([field, title]) => <tr key={field}>
          <th scope="row">{title}</th><td>{terms[0][field] ?? "—"}</td><td>{terms[1][field] ?? "—"}</td>
          <td><input aria-label={`Beklenen ${title}`} value={truth[field] ?? ""} onChange={event => setTruth({ ...truth, [field]: event.target.value })} /></td>
        </tr>)}</tbody>
      </table>
    </details>
  </section>;
}
