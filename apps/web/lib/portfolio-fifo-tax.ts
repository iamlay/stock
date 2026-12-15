import { shanghaiToday, type Entry, type Position } from "./portfolio-positions";

export type FifoDividendTaxSummary = {
  isEtfExempt: boolean;
  totalShares: number;
  taxFreeShares: number;
  tenPercentTaxShares: number;
  twentyPercentTaxShares: number;
  daysUntilNextTaxFree: number | null;
  hasSnapshotBaseline: boolean;
};

type Lot = {
  date: string;
  shares: number;
};

function parseDayMs(isoDate: string): number {
  const [y, m, d] = isoDate.slice(0, 10).split("-").map(Number);
  if (!y || !m || !d) return Date.now();
  return Date.UTC(y, m - 1, d);
}

export function computeFifoDividendTaxQuota(
  position: Position,
  entries: Entry[],
  asOfDate: string = shanghaiToday(),
): FifoDividendTaxSummary {
  const isEtf = position.instrument_type === "etf";
  const currentQty = Math.max(0, Math.round(Number(position.quantity) || 0));
  if (isEtf || currentQty <= 0) {
    return {
      isEtfExempt: isEtf,
      totalShares: currentQty,
      taxFreeShares: isEtf ? currentQty : 0,
      tenPercentTaxShares: 0,
      twentyPercentTaxShares: 0,
      daysUntilNextTaxFree: null,
      hasSnapshotBaseline: false,
    };
  }

  const active = entries
    .filter(
      (e) =>
        e.active &&
        e.code === position.code &&
        e.kind !== "preference" &&
        e.kind !== "reversal",
    )
    .sort((a, b) =>
      a.event_date === b.event_date
        ? a.day_order - b.day_order
        : a.event_date.localeCompare(b.event_date),
    );

  let lots: Lot[] = [];
  let hasSnapshotBaseline = false;

  for (const row of active) {
    const qty = Math.max(0, Math.round(Number(row.quantity) || 0));
    if (["snapshot", "opening", "rebase", "adjustment"].includes(row.kind)) {
      lots = qty > 0 ? [{ date: row.event_date, shares: qty }] : [];
      hasSnapshotBaseline = true;
    } else if (["buy", "bonus", "reinvest"].includes(row.kind)) {
      if (qty > 0) {
        lots.push({ date: row.event_date, shares: qty });
      }
    } else if (row.kind === "sell") {
      let remainingToSell = qty;
      while (remainingToSell > 0 && lots.length > 0) {
        const head = lots[0];
        if (head.shares <= remainingToSell) {
          remainingToSell -= head.shares;
          lots.shift();
        } else {
          head.shares -= remainingToSell;
          remainingToSell = 0;
        }
      }
    }
  }

  if (lots.length === 0 && currentQty > 0) {
    lots = [{ date: position.known_since, shares: currentQty }];
    hasSnapshotBaseline = true;
  }

  const nowMs = parseDayMs(asOfDate);
  const dayMs = 86_400_000;
  let taxFree = 0;
  let tenPct = 0;
  let twentyPct = 0;
  let minDaysToFree: number | null = null;

  for (const lot of lots) {
    if (lot.shares <= 0) continue;
    const heldDays = Math.max(0, Math.floor((nowMs - parseDayMs(lot.date)) / dayMs));
    if (heldDays > 365) {
      taxFree += lot.shares;
    } else {
      if (heldDays > 30) {
        tenPct += lot.shares;
      } else {
        twentyPct += lot.shares;
      }
      const left = Math.max(1, 366 - heldDays);
      if (minDaysToFree === null || left < minDaysToFree) {
        minDaysToFree = left;
      }
    }
  }

  return {
    isEtfExempt: false,
    totalShares: taxFree + tenPct + twentyPct,
    taxFreeShares: taxFree,
    tenPercentTaxShares: tenPct,
    twentyPercentTaxShares: twentyPct,
    daysUntilNextTaxFree: minDaysToFree,
    hasSnapshotBaseline,
  };
}
