"use client";
import { useState, type FormEvent } from "react";
import type { Candidate } from "./discovered-suppliers";
import { Action } from "./ui";

export type Scope = {
  action: "approve_outreach";
  suppliers: string[];
  fields: string[];
  discoveryRevision: number;
  maxMessages: number;
  maxTasks: number;
  maxFollowups: number;
  concurrency: number;
};

const optionalFields = {
  specification: "Teknik şartname",
  certificate: "Belge gereksinimi",
  destination: "Teslim yeri",
};

export function OutreachApproval({
  rows,
  busy,
  approve,
  onCancel,
}: {
  rows: Candidate[];
  busy: boolean;
  approve: (scope: Scope) => void;
  onCancel: () => void;
}) {
  const candidates = rows.filter((c) => c.contact_eligible);
  const initialSelection = candidates.slice(0, 30).map((c) => c.supplier_id);
  const [selected, setSelected] = useState<string[]>(() => initialSelection);
  const [rounds, setRounds] = useState(3);
  if (!candidates.length) return null;
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!selected.length || busy) return;
    const form = new FormData(e.currentTarget);
    approve({
      action: "approve_outreach",
      discoveryRevision: candidates[0].revision,
      suppliers: selected,
      fields: ["material", "quantity", "deadline", ...form.getAll("share").map(String)],
      maxFollowups: rounds,
      maxTasks: Number(form.get("tasks")),
      maxMessages: Number(form.get("messages")),
      concurrency: Number(form.get("slots")),
    });
  }
  return (
      <form className="ix-approval-form" onSubmit={submit}>
        <fieldset disabled={busy}>
          <legend>Görüşülecek firmaları onaylayın</legend>
          <div className="ix-selection-summary">
            <div><b>{selected.length}</b><span> / {candidates.length} firma seçili</span></div>
            <p>Normal aramada iletişime uygun en fazla 30 firmayla görüşebilirsiniz. Seçimi değiştirebilirsiniz.</p>
            <div className="ix-actions">
              <Action type="button" onClick={() => setSelected(initialSelection)}>İlk {initialSelection.length} firmayı seç</Action>
              <Action type="button" onClick={() => setSelected([])}>Seçimi temizle</Action>
            </div>
          </div>
          {candidates.map((c) => (
            <label className="ix-row" key={c.supplier_id}>
              <input
                type="checkbox"
                aria-label={c.evidence.name}
                checked={selected.includes(c.supplier_id)}
                disabled={!selected.includes(c.supplier_id) && selected.length >= 30}
                onChange={(e) =>
                  setSelected(
                    e.target.checked
                      ? [...selected, c.supplier_id]
                      : selected.filter((id) => id !== c.supplier_id),
                  )
                }
              />
              <span className="grow"><b>{c.evidence.name}</b><small>{c.evidence.city} · {c.evidence.channel}</small></span>
            </label>
          ))}
        </fieldset>
        <fieldset disabled={busy}>
          <legend>Paylaşılacak bilgiler</legend>
          <p>Her talep malzeme kodunu, onaylanan miktarı ve termini içerir.</p>
          {Object.entries(optionalFields).map(([key, label]) => (
            <label key={key} className="ix-row">
              <input type="checkbox" name="share" value={key} />
              {label}
            </label>
          ))}
        </fieldset>
        <fieldset disabled={busy || !selected.length}>
          <legend>Bir saat geçerli görüşme sınırları</legend>
          <label className="ix-row">
            Tedarikçi başına takip{" "}
            <input
              type="number"
              required
              value={rounds}
              min={0}
              max={3}
              onChange={(e) => setRounds(Number(e.target.value))}
            />
          </label>
          <label className="ix-row">
            Toplam mesaj{" "}
            <input
              key={selected.length + "-" + rounds}
              name="messages"
              type="number"
              required
              min={selected.length}
              max={selected.length * (1 + rounds)}
              defaultValue={selected.length * (1 + rounds)}
            />
          </label>
          <label className="ix-row">
            Görev bütçesi{" "}
            <input
              key={selected.length}
              name="tasks"
              type="number"
              required
              min={selected.length}
              max={600}
              defaultValue={selected.length * 16}
            />
          </label>
          <label className="ix-row">
            Eşzamanlı görev <input name="slots" type="number" required min={1} max={4} defaultValue={3} />
          </label>
        </fieldset>
        <div className="ix-actions">
          <Action onClick={onCancel} disabled={busy}>Vazgeç</Action>
          <Action primary type="submit" disabled={busy || !selected.length}>İletişimi onayla ve başlat</Action>
        </div>
      </form>
  );
}
