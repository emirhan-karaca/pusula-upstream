"use client";
import { useState } from "react";
import { useIndustrial } from "../context";
import type { Workspace } from "../domain";
import { erpStates, num, shortDate, time } from "../format";
import { Action, Badge, Grid, Modal, PageHead, Panel, WorkspaceScreen } from "../components/ui";
import { LiveData } from "../components/live-data";

function Connection({ w }: { w: Workspace }) {
  const { mode, run, busy, importFile } = useIndustrial(),
    [show, setShow] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const e = w.erp;
  const allowed = w.foundation?.canSync ?? true;
  const live = w.foundation?.dataset === "live";
  return (
    <>
      <PageHead label="ERP ENTEGRASYONU" title="Pusula ERP’nizin yerine geçmez, onunla çalışır." />
      <Panel>
        <div className="ix-between">
          <div>
            <h2>
              {e.name}
              {mode === "mock" ? " (demo ortamı)" : ""}
            </h2>
            <p>
              Son senkron {e.lastSync ? shortDate(e.lastSync) + " " + time(e.lastSync) : "bildirilmedi"}
              {e.schedule.length > 0 && " · " + e.schedule.join(" ve ")}
            </p>
          </div>
          <Badge tone={e.status === "connected" ? "green" : "warning"}>{erpStates[e.status]}</Badge>
        </div>
        <Grid
          items={[
            ["Stok hareketi", num(e.movementCount)],
            ["Satın alma satırı", num(e.purchaseCount)],
            ["Malzeme kartı", w.materials.length],
            ["Tedarikçi kartı", w.suppliers.filter((s) => s.history).length],
          ]}
        />
        {!live && <Action disabled={busy || !allowed} onClick={() => void run({ type: "sync" })}>
          Senkronizasyonu yenile
        </Action>}
      </Panel>
      {(!w.foundation || e.warnings.length > 0) && (
        <div className="ix-notice warning">
          <div className="ix-label">SENKRONİZASYON UYARILARI · {e.warnings.length}</div>
          {e.warnings.map((v) => (
            <p key={v}>{v}</p>
          ))}
        </div>
      )}
      {w.foundation && (
        <Panel>
          <div className="ix-label">VERİ KAYNAKLARI</div>
          {w.foundation.connections.map((connection) => (
            <div className="ix-row" key={connection.id}>
              <div className="grow">
                <b>{connection.id === "synthetic" ? "Sentetik ERP" : connection.id === "erp_live" ? "ERP bağlantısı" : "Excel / CSV"}</b>
                <p>
                  {connection.lastAttempt
                    ? "Son deneme " + shortDate(connection.lastAttempt) + " " + time(connection.lastAttempt)
                    : "Henüz aktarım yapılmadı"}
                </p>
                {live && connection.lastSync && <small>Son başarılı aktarım {shortDate(connection.lastSync)} {time(connection.lastSync)}</small>}
                {connection.lastAttempt && !connection.report.issues.length && (
                  <small>
                    {Object.values(connection.report.changes).reduce((sum, count) => sum + count, 0)} değişen
                    kayıt
                  </small>
                )}
                {connection.report.issues.map((issue, index) => (
                  <p key={index}>
                    {issue.row ? "Satır " + issue.row + " · " : ""}
                    {issue.field ? issue.field + " · " : ""}
                    {issueMessage(issue.code)}
                  </p>
                ))}
              </div>
              <Badge tone={connection.status === "connected" ? "green" : "warning"}>
                {erpStates[connection.status]}
              </Badge>
            </div>
          ))}
        </Panel>
      )}
      <div className="ix-split">
        <Panel>
          <div className="ix-label">ERİŞİM İZİNLERİ</div>
          <Grid
            items={[
              ["Stok ve satın alma okuma", "Açık"],
              ["Bağlantı türü", e.readOnly ? "Salt okuma" : "Yetkili yazma"],
              ["Sipariş taslağı", w.foundation ? "Sonraki faz" : "Kullanıcı onayıyla"],
            ]}
          />
        </Panel>
        {live ? <LiveData allowed={allowed} /> : <Panel>
          <div className="ix-label">DOSYA İLE VERİ YÜKLEME</div>
          <p>
            {w.foundation
              ? "Malzeme, stok, hareket, açık sipariş, beklenen giriş ve üretim ihtiyacını içe aktarın."
              : "Stok hareketleri ve satın alma satırları için Excel / CSV aktarımı."}
          </p>
          {mode === "mock" ? (
            <Action onClick={() => setShow(true)}>Örnek dosyayı incele</Action>
          ) : w.foundation ? (
            allowed ? (
              <form
                className="ix-access-form"
                onSubmit={async (event) => {
                  event.preventDefault();
                  const form = event.currentTarget;
                  if (file && (await importFile(file))) {
                    form.reset();
                    setFile(null);
                  }
                }}
              >
                <label>
                  ERP veri dosyası
                  <input
                    type="file"
                    accept=".csv,.xlsx"
                    onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                  />
                </label>
                <small>UTF-8 CSV veya tek sayfalı XLSX · en fazla 1 MiB</small>
                <Action primary type="submit" disabled={!file || busy}>
                  Dosyayı içe aktar
                </Action>
              </form>
            ) : (
              <small>İçe aktarma için planlamacı yetkisi gerekir.</small>
            )
          ) : (
            <small>Dosya aktarımı entegrasyonu bekleniyor.</small>
          )}
        </Panel>}
      </div>
      <Panel>
        <div className="ix-label">PLANLANAN BAĞLANTILAR</div>
        {e.planned.map((n) => (
          <div className="ix-between" key={n}>
            <b>{n}</b>
            <Badge>Planlanıyor</Badge>
          </div>
        ))}
      </Panel>
      {show && (
        <Modal title="Sentetik aktarım önizlemesi" onClose={() => setShow(false)}>
          <p>
            Örnek dosyada {w.materials.length} malzeme ve {w.purchases.length} satın alma satırı bulunuyor.
            Mevcut dış kayıt kimlikleri korunur.
          </p>
          <Action
            primary
            disabled={busy}
            onClick={async () => {
              if (await run({ type: "demo-import" })) setShow(false);
            }}
          >
            Örnek aktarımı simüle et
          </Action>
        </Modal>
      )}
    </>
  );
}
const issues: Record<string, string> = {
  invalid_columns: "Sütun başlıklarını kontrol edin.",
  invalid_value: "Hatalı veya eksik değer.",
  duplicate_in_file: "Dosyada aynı dış kayıt kimliği tekrarlanıyor.",
  conflicting_movement_id: "Dış kayıt kimliği farklı hareket değerleriyle kaydedilmiş.",
  older_stock_snapshot: "Stok tarihi mevcut kayıttan eski.",
  unknown_material_or_balance: "Malzeme veya stok kaydı bulunamadı.",
  formula_or_excel_error: "Excel formülü veya hata hücresi bulundu.",
  unreadable_file: "Dosya okunamadı.",
  movement_after_opening_balance: "Bu hareket stok açılış tarihi öncesinde olmalı.",
  arrivals_exceed_open_order: "Giriş miktarı açık sipariş bakiyesini aşıyor.",
  synthetic_source_unavailable: "Sentetik ERP kaynağı okunamadı.",
};
const issueMessage = (code: string) => issues[code] ?? "Aktarım doğrulanamadı.";
export function ErpScreen() {
  return <WorkspaceScreen>{(w) => <Connection w={w} />}</WorkspaceScreen>;
}
