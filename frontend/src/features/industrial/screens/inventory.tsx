"use client";
import Link from "next/link";
import { useEffect } from "react";
import { useIndustrial } from "../context";
import { useSearchParams } from "next/navigation";
import {
  Bar,
  BarChart,
  LabelList,
  Rectangle,
  type BarShapeProps,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { Material, Workspace } from "../domain";
import { levels, num, qty, shortDate, time } from "../format";
import { href } from "../navigation";
import { supplier } from "../selectors";
import { Authorize } from "../components/authorization";
import { Badge, Go, Grid, PageHead, Panel, WorkspaceScreen } from "../components/ui";

function Charts({ m, w }: { m: Material; w: Workspace }) {
  const points = m.forecast.points.map((p) => ({ ...p, day: shortDate(p.date), band: [p.lower, p.upper] }));
  const consumption = w.movements.filter(
    (x) => x.materialId === m.id && x.quantity < 0 && (!x.kind || x.kind === "consumption"),
  );
  let history;
  if (m.forecast.asOf) {
    const end = Date.parse(m.forecast.asOf);
    const week = 7 * 86400000;
    const weeks = Math.min(8, Math.ceil((m.forecast.historyDays ?? 0) / 7));
    history = Array.from({ length: weeks }, (_, index) => {
      const start = end - (weeks - index) * week;
      return {
        period: shortDate(new Date(start).toISOString().slice(0, 10)),
        value: consumption
          .filter((item) => Date.parse(item.date) >= start && Date.parse(item.date) < start + week)
          .reduce((sum, item) => sum - item.quantity, 0),
      };
    });
  } else {
    history = consumption
      .toSorted((a, b) => a.date.localeCompare(b.date))
      .map((item, index) => ({ period: "H" + (index + 1), value: -item.quantity }));
  }
  return (
    <>
      {points.length > 0 && (
        <Panel>
          <div className="ix-label">STOK TAHMİNİ · {points.length} GÜN</div>
          <div
            className="ix-chart"
            role="img"
            aria-label={m.name + " için beklenen stok ve belirsizlik aralığı"}
          >
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart data={points} barCategoryGap="8%" margin={{ left: 2, right: 8, top: 18, bottom: 0 }}>
                <XAxis dataKey="day" tickLine={false} axisLine={false} minTickGap={24} />
                <XAxis xAxisId="balance" dataKey="day" hide />
                <YAxis hide domain={[0, (max: number) => Math.max(max, m.stock.safety) * 1.08]} />
                <Tooltip />
                <Bar
                  dataKey="band"
                  name="Tahmin aralığı"
                  fill="#e3e8fb"
                  radius={2}
                  isAnimationActive={false}
                />
                <Bar
                  xAxisId="balance"
                  dataKey="expected"
                  name="Beklenen stok"
                  maxBarSize={16}
                  minPointSize={2}
                  isAnimationActive={false}
                  shape={({ x, y, width, height, index }: BarShapeProps) => {
                    const balance = points[index].expected;
                    const fill =
                      index === 0
                        ? "#17181b"
                        : balance === 0
                          ? "#ad423b"
                          : balance <= m.stock.safety
                            ? "#dbb279"
                            : "#cdd0d6";
                    return (
                      <Rectangle
                        x={x + width * 0.12}
                        y={y}
                        width={width * 0.76}
                        height={height}
                        radius={[2, 2, 0, 0]}
                        fill={fill}
                      />
                    );
                  }}
                />
                <ReferenceLine y={m.stock.safety} stroke="#ac7927" strokeDasharray="4 3" />
                {m.forecast.outDate && points.some((p) => p.date === m.forecast.outDate) && (
                  <ReferenceLine
                    x={shortDate(m.forecast.outDate)}
                    stroke="#ad423b"
                    label={{ value: "Tükenme", position: "top", fontSize: 10, fill: "#ad423b" }}
                  />
                )}
                {m.stock.incoming
                  .filter((i) => points.some((p) => p.date === i.date))
                  .map((i) => (
                    <ReferenceLine
                      key={i.source}
                      x={shortDate(i.date)}
                      stroke="#38805c"
                      label={{ value: "Giriş", position: "top", fontSize: 10, fill: "#38805c" }}
                    />
                  ))}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <small>Mavi bant tüketim belirsizliğini, kesikli çizgi güvenlik stoğunu gösterir.</small>
        </Panel>
      )}
      {history.length > 0 && (
        <Panel>
          <div className="ix-label">HAFTALIK TÜKETİM · SON {history.length} HAFTA</div>
          <div className="ix-chart small" role="img" aria-label="Haftalık tüketim">
            <ResponsiveContainer width="100%" height="100%" minWidth={0}>
              <BarChart data={history} margin={{ top: 16, right: 4, left: 4, bottom: 0 }}>
                <XAxis dataKey="period" axisLine={false} tickLine={false} />
                <Tooltip />
                <Bar
                  dataKey="value"
                  name={"Tüketim (" + m.unit + ")"}
                  maxBarSize={38}
                  shape={({ x, y, width, height, index }: BarShapeProps) => (
                    <Rectangle
                      x={x}
                      y={y}
                      width={width}
                      height={height}
                      radius={[3, 3, 0, 0]}
                      fill={index === history.length - 1 ? "#17181b" : "#cdd0d6"}
                    />
                  )}
                  radius={[3, 3, 0, 0]}
                  isAnimationActive={false}
                >
                  <LabelList
                    dataKey="value"
                    position="top"
                    fontSize={10}
                    fill="#73767e"
                    formatter={(value) => (typeof value === "number" ? qty(value) : "")}
                  />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>
      )}
    </>
  );
}
function Inventory({ w }: { w: Workspace }) {
  const selected = useSearchParams().get("material");
  const { visit, mode } = useIndustrial();
  useEffect(() => {
    if (selected === w.rfq.materialId) visit("inventory");
  }, [selected, w.rfq.materialId, visit]);
  const m = w.materials.find((m) => m.id === selected) ?? w.materials[0],
    f = m.forecast;
  const fmt = (n: number | null) => (n === null ? "—" : qty(n) + " " + m.unit);
  const days = (n: number | null) => (n === null ? "—" : num(n) + " gün");
  const lead = m.stock.leadDays + (m.stock.leadUnit === "business" ? " iş günü" : " takvim günü");
  return (
    <>
      <PageHead
        label={"STOK ZEKÂSI · KAYNAK " + (m.source ?? w.erp.name).toLocaleUpperCase("tr")}
        title="Ne zaman biter, ne zaman sipariş vermeli?"
      />
      <div className={"ix-master " + (selected ? "has-selection" : "")}>
        <div className="ix-materials">
          {w.materials.map((x) => (
            <Link
              key={x.id}
              aria-current={m.id === x.id ? "true" : undefined}
              href={href("inventory") + "?material=" + encodeURIComponent(x.id)}
              scroll={false}
            >
              <div>
                <b>{x.name}</b>
                <Badge tone={x.forecast.level}>{levels[x.forecast.level]}</Badge>
              </div>
              <small>
                {x.sku} · {qty(x.stock.onHand)} {x.unit}
                {x.forecast.coverDays !== null && " · ~" + days(x.forecast.coverDays)}
              </small>
              <div className="ix-track">
                <i style={{ width: Math.min(100, ((x.forecast.coverDays ?? 0) / 40) * 100) + "%" }} />
              </div>
            </Link>
          ))}
        </div>
        <div className="ix-detail">
          <Link className="ix-back" href={href("inventory")}>
            ← Malzemeler
          </Link>
          <header>
            <Badge tone={f.level}>{levels[f.level]}</Badge>
            <h2>{m.name}</h2>
            <small>
              {m.sku} · {m.line} · {supplier(w, m.incumbentId)}
            </small>
            {m.updatedAt && (
              <small>
                {m.source} · {m.specification} · Güncellendi {shortDate(m.updatedAt, true)}{" "}
                {time(m.updatedAt)}
              </small>
            )}
          </header>
          <div className="ix-notice">
            <b>Pusula’nın değerlendirmesi</b>
            <p>
              {fmt(m.stock.onHand)} kullanılabilir stok.{" "}
              {m.stock.daily === null
                ? "Tükenme tarihi için tüketim geçmişi yetersiz."
                : "Günlük beklenen tüketim " +
                  fmt(m.stock.daily) +
                  ". " +
                  (f.outDate ? "Tahmini tükenme " + shortDate(f.outDate) + ". " : "")}
              {" Mevcut tedarik süresi " + lead + "."}
            </p>
            {f.confidence && (
              <small>
                {f.historyDays} gün geçmiş
                {f.confidence === "low" && " · Düşük güven, planlamadan önce teyit edin"}
                {f.confidence === "insufficient" && " · Yetersiz veri"}
              </small>
            )}
          </div>
          <Grid
            items={[
              ["Mevcut stok", fmt(m.stock.onHand)],
              ["Günlük tüketim", fmt(m.stock.daily)],
              [
                "Haftalık tüketim",
                fmt(mode === "mock" && m.stock.daily !== null ? m.stock.daily * 7 : (f.weekly ?? null)),
              ],
              [
                "Tahmini tükenme",
                f.outDate
                  ? shortDate(f.outDate) + " · " + days(f.coverDays)
                  : f.confidence === "insufficient"
                    ? "Veri yetersiz"
                    : "Tahmin ufkunda yok",
              ],
              [
                "Güvenlik stoğu",
                fmt(m.stock.safety) + (f.safetyDays === null ? "" : " · ~" + days(f.safetyDays)),
              ],
              ["Tedarik süresi", lead],
              [
                "Beklenen giriş",
                m.stock.incoming.map((i) => shortDate(i.date) + " · " + fmt(i.quantity)).join(", ") || "Yok",
              ],
              [
                "Yeniden sipariş noktası",
                fmt(f.reorderPoint) + (f.reorderDate ? " · " + shortDate(f.reorderDate) : ""),
              ],
              ["Önerilen miktar", fmt(f.suggested)],
              ...(w.foundation
                ? ([
                    [
                      "Fiziksel stok / rezerve",
                      fmt(m.stock.physical ?? null) + " / " + fmt(m.stock.reserved ?? null),
                    ],
                    ["Fiziksel stok tükenme tahmini", f.physicalOutDate ? shortDate(f.physicalOutDate) : "—"],
                    ["Güvenlik stoğu eşiğine ulaşma", f.safetyDate ? shortDate(f.safetyDate) : "—"],
                  ] as [string, string][])
                : []),
            ]}
          />
          <Charts m={m} w={w} />
          <p className="ix-footnote">
            {f.lowDays !== null &&
              f.highDays !== null &&
              "Tükenme aralığı " + num(f.lowDays) + "–" + num(f.highDays) + " takvim günü. "}
            Beklenen giriş teslimat teyidine kadar mevcut stoka eklenmez.
          </p>
          {m.id === w.rfq.materialId &&
            (w.foundation ? (
              <Go to="sourcing">Örnek kampanyayı incele</Go>
            ) : w.rfq.status === "awaiting_approval" ? (
              <Authorize w={w} label="Tedarik görüşmelerini başlat" />
            ) : (
              <Go to={w.rfq.status === "running" ? "sourcing" : "offers"}>Kampanyayı incele</Go>
            ))}
        </div>
      </div>
    </>
  );
}
export function InventoryScreen() {
  return <WorkspaceScreen>{(w) => <Inventory w={w} />}</WorkspaceScreen>;
}
