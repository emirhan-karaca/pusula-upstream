import { PageIntro } from "@/components/shared/page-intro";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatDecimal } from "@/lib/format";
import type { InvoiceIssue, InvoiceLine, InvoiceRecord } from "@/types/domain";

const units = ["adet", "kg", "g", "L", "mL", "koli", "kutu", "paket", "kasa", "şişe", "viyol", "çuval", "kavanoz", "teneke", "blok", "m", "m²", "rulo", "çift", "takım", "top"];
const headerTextFields = [
  ["supplier", "Tedarikçi"], ["date", "Fatura tarihi"], ["invoiceNumber", "Fatura numarası"],
] as const;
const amountFields = [
  ["subtotal", "Belgedeki ara toplam"], ["taxTotal", "Vergi toplamı"],
  ["discountTotal", "İskonto toplamı"], ["total", "Belgedeki genel toplam"],
] as const;

function missingLabel(issue: InvoiceIssue, line?: InvoiceLine) {
  if (!line || issue.field === "lineTotal" || issue.field === "scale") return true;
  if (issue.field === "quantity") return line.quantity == null;
  if (issue.field === "unitPrice") return line.unitPrice == null;
  if (issue.field === "unit") return !line.unit?.trim();
  if (issue.field === "name") return !line.name?.trim();
  return true;
}

export function readyToSave(invoice: InvoiceRecord, lines: InvoiceLine[], demo: boolean) {
  return (invoice.currency === "TRY" || (demo && !invoice.currency)) && lines.length > 0
    && lines.every((line) => line.name?.trim() && line.unit?.trim()
      && (line.quantity ?? 0) > 0 && (line.unitPrice ?? 0) > 0 && !line.needsReview)
    && !(invoice.issues ?? []).some((issue) => issue.blocking && !issue.lineId);
}

export function InvoiceReview({
  invoice, lines, demo, busy, onInvoiceChange, onLineChange, onSave,
}: {
  invoice: InvoiceRecord;
  lines: InvoiceLine[];
  demo: boolean;
  busy: boolean;
  onInvoiceChange: (invoice: InvoiceRecord) => void;
  onLineChange: (id: string, values: Partial<InvoiceLine>) => void;
  onSave: () => void;
}) {
  const issues = invoice.issues ?? [];
  const headerFeedback = (field: InvoiceIssue["field"]) =>
    issues.find((issue) => issue.field === field && !issue.lineId)?.message;
  const totalComparison = (issue: InvoiceIssue) =>
    (issue.field === "subtotal" || issue.field === "total" || issue.field === "discountTotal")
    && invoice[issue.field] != null;
  const editHeader = (field: keyof InvoiceRecord, value: string | number | null) => {
    const financial = amountFields.some(([name]) => name === field);
    onInvoiceChange({
      ...invoice,
      [field]: value,
      issues: issues.filter((issue) => {
        if (issue.lineId) return true;
        if (issue.field === field) return issue.blocking && value == null;
        return !financial || !totalComparison(issue);
      }),
    });
  };
  const editLine = (line: InvoiceLine, values: Partial<InvoiceLine>) => {
    onLineChange(line.id, { ...values, normalizedPrice: null, total: null });
    onInvoiceChange({
      ...invoice,
      computedSubtotal: null,
      issues: issues.filter((issue) => !totalComparison(issue)),
    });
  };
  const pending = !readyToSave(invoice, lines, demo) || issues.length > 0;

  return (
    <>
      <PageIntro
        eyebrow={invoice.invoiceNumber ? "KONTROL · " + invoice.invoiceNumber : "FATURA KONTROLÜ"}
        title={lines.length + " kalem okudum. " + (pending ? "İşaretli alanları kontrol edin." : "Onayınıza hazır.")}
        description="Zorunlu satır alanlarını doğrulayın. Okunamayan tedarikçi, tarih ve fatura numarası boş kalabilir."
      />
      <div className="grid gap-3 rounded-2xl border border-line bg-surface p-4 sm:grid-cols-2 xl:grid-cols-4">
        {headerTextFields.map(([field, label]) => (
          <label key={field} className="flex flex-col gap-1.5 text-xs text-ink-2">
            {label}
            <Input
              value={invoice[field] ?? ""}
              placeholder={field === "date" ? "GG.AA.YYYY" : "İsteğe bağlı"}
              onChange={(event) => editHeader(field, event.currentTarget.value || null)}
            />
            {headerFeedback(field) && <span className="text-opportunity">{headerFeedback(field)}</span>}
          </label>
        ))}
        <label className="flex flex-col gap-1.5 text-xs text-ink-2">
          Para birimi
          <select
            value={invoice.currency ?? (demo ? "TRY" : "")}
            required
            onChange={(event) => editHeader("currency", event.currentTarget.value || null)}
            className="h-8 rounded-lg border border-input bg-background px-2 text-ink"
          >
            <option value="">Birim seçin</option>
            <option value="TRY">TRY · Türk lirası</option>
            <option value="USD">USD · ABD doları</option>
            <option value="EUR">EUR · Euro</option>
            <option value="GBP">GBP · Sterlin</option>
          </select>
          {headerFeedback("currency") && <span className="text-opportunity">{headerFeedback("currency")}</span>}
          {invoice.currency && invoice.currency !== "TRY" ? <span className="text-opportunity">Kayıt TL ile yapılabilir.</span> : null}
        </label>
        {amountFields.map(([field, label]) => (
          <label key={field} className="flex flex-col gap-1.5 text-xs text-ink-2">
            {label}
            <Input
              type="number" min="0" step="0.01" value={invoice[field] ?? ""}
              onChange={(event) => {
                const number = event.currentTarget.valueAsNumber;
                editHeader(field, Number.isFinite(number) ? number : null);
              }}
            />
            {headerFeedback(field) && <span className="text-opportunity">{headerFeedback(field)}</span>}
          </label>
        ))}
        {invoice.computedSubtotal != null && (
          <p className="text-xs text-ink-2">
            Hesaplanan satır toplamı <span className="font-semibold text-ink">{formatDecimal(invoice.computedSubtotal)}</span>
          </p>
        )}
        {invoice.maskedFields.length > 0 && (
          <p className="text-xs text-ink-2">Maskelenen alanlar · {invoice.maskedFields.join(" · ")}</p>
        )}
      </div>
      <div className="grid gap-3">
        {lines.map((line, index) => {
          const lineIssues = issues.filter((issue) => issue.lineId === line.id && missingLabel(issue, line));
          const dairyExample = demo && line.rawName?.includes(" TY ");
          return (
            <article key={line.id} className="flex flex-col gap-3 rounded-[1.1rem] border bg-surface p-4">
              <div className="flex flex-wrap items-center gap-2 text-xs text-ink-3">
                <span>Satır {index + 1}</span>
                {line.rawName && <span>{line.rawName}</span>}
                {line.confidence != null && <span className="ml-auto">Güven %{line.confidence}</span>}
              </div>
              <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <label className="flex flex-col gap-1.5 text-xs text-ink-2">
                  Ürün adı
                  <Input
                    id={"invoice-product-" + line.id} value={line.name ?? ""} required
                    onChange={(event) => onLineChange(line.id, { name: event.currentTarget.value || null })}
                  />
                </label>
                <label className="flex flex-col gap-1.5 text-xs text-ink-2">
                  Miktar
                  <Input
                    type="number" min="0" step="any" required value={line.quantity ?? ""}
                    onChange={(event) => {
                      const number = event.currentTarget.valueAsNumber;
                      editLine(line, { quantity: Number.isFinite(number) ? number : null });
                    }}
                  />
                </label>
                <label className="flex flex-col gap-1.5 text-xs text-ink-2">
                  Satın alma birimi
                  <select
                    value={line.unit ?? ""} required
                    onChange={(event) => editLine(line, { unit: event.currentTarget.value || null })}
                    className="h-8 rounded-lg border border-input bg-background px-2 text-ink"
                  >
                    <option value="">Birim seçin</option>
                    {line.unit && !units.includes(line.unit) && <option value={line.unit}>{line.unit}</option>}
                    {units.map((unit) => <option key={unit}>{unit}</option>)}
                  </select>
                </label>
                <label className="flex flex-col gap-1.5 text-xs text-ink-2">
                  Birim fiyat
                  <Input
                    type="number" min="0" step="any" required value={line.unitPrice ?? ""}
                    onChange={(event) => {
                      const number = event.currentTarget.valueAsNumber;
                      editLine(line, { unitPrice: Number.isFinite(number) ? number : null });
                    }}
                  />
                </label>
              </div>
              {line.normalizedPrice && <p className="text-sm">Hesaplanan birim fiyat · <strong>{line.normalizedPrice}</strong></p>}
              {line.total != null && <p className="text-xs text-ink-2">Hesaplanan satır tutarı · {formatDecimal(line.total)}</p>}
              {lineIssues.map((issue) => <p key={issue.field} className="text-xs text-opportunity">{issue.message}</p>)}
              {line.needsReview ? (
                <div className="rounded-xl bg-opportunity-soft p-3 text-sm">
                  <p>{dairyExample ? "“TY” kısaltması tam yağlı olarak okundu." : "Bu satırı belgeyle karşılaştırıp onaylayın."}</p>
                  <Button
                    type="button" className="mt-2 rounded-full"
                    onClick={() => onLineChange(line.id, { needsReview: false })}
                  >
                    {dairyExample ? "Evet, tam yağlı" : "Satırı onayla"}
                  </Button>
                </div>
              ) : null}
            </article>
          );
        })}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="button" onClick={onSave} disabled={busy || !readyToSave(invoice, lines, demo)} className="h-12 rounded-full px-6">
          Onayla ve kaydet
        </Button>
        <span className="text-xs text-ink-2">Fiyatlar ve toplamlar kayıttan önce sunucuda yeniden doğrulanır.</span>
      </div>
    </>
  );
}
