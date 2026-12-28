import type { Statement, Group } from "../portal/month";
import type { Unit } from "../portal/money";

export const arms = ["usual", "assisted"] as const;
export type Arm = (typeof arms)[number];
export type Cohort = {
  cases: number;
  solved: number;
  mature: number;
  repeats: number;
  zero: number;
  cost: string;
};
export type Snapshot = {
  format: "pilot.v1";
  source: "monthly" | "lab" | "scenario";
  month: string | null;
  instant: string | null;
  unit: Unit | null;
  groups: Record<Arm, Cohort>;
  extra: string;
};

function subset(group?: Group): Cohort {
  if (!group)
    return { cases: 0, solved: 0, mature: 0, repeats: 0, zero: 0, cost: "0" };
  return {
    cases: group.cases,
    solved: group.solved,
    mature: group.mature,
    repeats: group.repeats,
    zero: group.zero_cost,
    cost: group.cost_minor_exact,
  };
}

export function snapshot(
  data: Statement,
  unit: Unit | null,
  lab: boolean,
): Snapshot {
  return {
    format: "pilot.v1",
    source: lab ? "lab" : "monthly",
    month: data.period.slice(0, 7),
    instant: new Date(data.as_of).toISOString(),
    unit: unit ? { code: unit.code, digits: unit.digits } : null,
    groups: {
      usual: subset(data.groups.find((g) => g.arm === "usual")),
      assisted: subset(data.groups.find((g) => g.arm === "assisted")),
    },
    extra: "0",
  };
}

export function issue(g: Cohort) {
  if (g.solved > g.cases) return "Решений больше, чем обращений.";
  if (g.mature > g.solved)
    return "Наблюдения должны относиться к решённым обращениям.";
  if (g.repeats > g.mature)
    return "Повторов больше, чем завершённых наблюдений.";
  if (g.zero > g.cases)
    return "Проверьте число обращений с нулевыми расходами.";
  if (g.zero === g.cases && g.cost !== "0")
    return "Нет обращений с расходами. Проверьте сумму.";
  if (BigInt(g.cost) < BigInt(g.cases - g.zero))
    return "Укажите расходы или исправьте число обращений с нулевыми затратами.";
  return "";
}

const keys = (value: unknown, expected: string[]) =>
  !!value &&
  typeof value === "object" &&
  !Array.isArray(value) &&
  Object.keys(value).length === expected.length &&
  expected.every((k) => Object.hasOwn(value, k));
const amount = (n: unknown) =>
  typeof n === "string" && /^(0|[1-9][0-9]{0,29})$/.test(n);
const count = (n: unknown) =>
  typeof n === "number" && Number.isSafeInteger(n) && n >= 0;

export function decode(text: string): Snapshot {
  const invalid = Error(
    "Нужен исходный файл pilot.v1 из кабинета или калькулятора.",
  );
  let s: Snapshot;
  try {
    s = JSON.parse(text);
  } catch {
    throw invalid;
  }
  if (
    JSON.stringify(s) !== text.replace(/[ \t\r\n]/g, "") ||
    !keys(s, [
      "format",
      "source",
      "month",
      "instant",
      "unit",
      "groups",
      "extra",
    ]) ||
    s.format !== "pilot.v1" ||
    !["monthly", "lab", "scenario"].includes(s.source) ||
    !amount(s.extra) ||
    !keys(s.groups, arms.slice())
  )
    throw invalid;
  if (s.source === "scenario") {
    if (s.month !== null || s.instant !== null) throw invalid;
  } else {
    if (
      typeof s.month !== "string" ||
      !/^\d{4}-(0[1-9]|1[0-2])$/.test(s.month) ||
      typeof s.instant !== "string" ||
      !Number.isFinite(Date.parse(s.instant)) ||
      new Date(s.instant).toISOString() !== s.instant ||
      s.extra !== "0"
    )
      throw invalid;
  }
  if (
    s.unit !== null &&
    (!keys(s.unit, ["code", "digits"]) ||
      typeof s.unit.code !== "string" ||
      !/^[A-Z]{3}$/.test(s.unit.code) ||
      !count(s.unit.digits) ||
      s.unit.digits > 4)
  )
    throw invalid;
  for (const a of arms) {
    const g = s.groups[a];
    if (
      !keys(g, ["cases", "solved", "mature", "repeats", "zero", "cost"]) ||
      ![g.cases, g.solved, g.mature, g.repeats, g.zero].every(count) ||
      !amount(g.cost) ||
      issue(g)
    )
      throw invalid;
  }
  return s;
}

export function ratio(n: bigint, d: bigint) {
  if (!d) return "—";
  const abs = n < 0n ? -n : n;
  const bps = (abs * 10000n + d / 2n) / d;
  if (!bps && n !== 0n) return n < 0n ? "<0" : ">0";
  const part = (bps % 100n).toString().padStart(2, "0").replace(/0+$/, "");
  return (
    (n < 0n ? "−" : "") +
    (bps / 100n).toLocaleString("ru-RU") +
    (part ? "," + part : "")
  );
}

export function results(s: Snapshot) {
  const { usual: u, assisted: a } = s.groups;
  const uc = BigInt(u.cost),
    ac = BigInt(a.cost) + BigInt(s.extra);
  const us = BigInt(u.solved),
    as = BigInt(a.solved);
  const um = BigInt(u.mature),
    am = BigInt(a.mature);
  const basis = uc * as;
  const effect = basis - ac * us;
  const repeats = BigInt(a.repeats) * um - BigInt(u.repeats) * am;
  const observed = am * um;
  const costKnown = !!(basis && us);
  const costMet = costKnown ? effect * 10n >= basis : null;
  const repeatsMet = observed ? repeats <= 0n : null;
  const reserve = costKnown ? (basis * 9n) / (us * 10n) - ac : null;
  const saving = costKnown ? ratio(effect, basis) : null;
  const delta = observed ? ratio(repeats, observed) : null;
  return {
    costMet,
    repeatsMet,
    reserve,
    saving: saving === "10" && costMet === false ? "<10" : saving,
    delta,
    pending: u.solved - u.mature + (a.solved - a.mature),
    open: u.cases - u.solved + (a.cases - a.solved),
    zero: u.zero + a.zero,
  };
}
