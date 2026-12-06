"use client";
import { useEffect, useState } from "react";
import type { IndustrialDocument } from "../domain";
import { money, qty, shortDate } from "../format";
import { Action, Badge, Panel } from "../components/ui";

export function DemoDocumentPreview({
  doc,
  review,
  back,
}: {
  doc: IndustrialDocument;
  review: () => void;
  back: () => void;
}) {
  const [reading, setReading] = useState(!doc.transcript);
  useEffect(() => {
    if (!reading) return;
    const timer = window.setTimeout(review, 900);
    return () => window.clearTimeout(timer);
  }, [reading, review]);
  return (
    <>
      <div>
        <Action onClick={back}>← Belge türleri</Action>
      </div>
      <Panel>
        <Badge tone="blue">SENTETİK ÖRNEK</Badge>
        <div className="ix-paper">
          <div className="ix-label">
            {doc.kind.toLocaleUpperCase("tr")} · {doc.reference}
          </div>
          <h2>{doc.source}</h2>
          <small>{shortDate(doc.date, true)}</small>
          {doc.transcript ? (
            <div className="ix-wave" aria-label="Temsili ses dalgası">
              {Array.from({ length: 28 }, (_, i) => (
                <i key={i} style={{ height: 12 + ((i * 19) % 37) + "px" }} />
              ))}
            </div>
          ) : (
            doc.lines.map((l) => (
              <div key={l.raw} className="ix-between">
                <span>
                  {l.raw} · {qty(l.quantity)} {l.unit}
                </span>
                <b>{money(Math.round(l.quantity * l.unitPrice), 2)}</b>
              </div>
            ))
          )}
        </div>
        <p role="status">
          {reading
            ? "Örnek kayıttaki alanlar incelemeye hazırlanıyor."
            : "Sentetik ses örneği hazır. Metni ve çıkarılan alanları inceleyebilirsiniz."}
        </p>
        <Action primary onClick={reading ? review : () => setReading(true)}>
          {reading ? "İncelemeye geç" : "Örnek sesi çözümle"}
        </Action>
      </Panel>
    </>
  );
}
