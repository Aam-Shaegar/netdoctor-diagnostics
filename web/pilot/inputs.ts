import type { Unit } from "../portal/money";
import { issue, arms, type Arm, type Cohort, type Snapshot } from "./math";

export const rows: [keyof Cohort, string, string][] = [
  ["cases", "Обращения", "Открыты за один и тот же период, без отмен."],
  ["solved", "Из них решено", "Закрытые в каждой группе."],
  ["mature", "Прошло семь дней", "Сколько решений наблюдали всю неделю."],
  ["repeats", "С повтором", "Хотя бы один повтор по линии за семь дней."],
  ["zero", "Без затрат", "Все обращения с нулевыми расходами."],
  ["cost", "Все затраты", "Операторы, выезды, инфраструктура и установка."],
];

export const example: Snapshot = {
  format: "pilot.v1",
  source: "scenario",
  month: null,
  instant: null,
  unit: { code: "RUB", digits: 2 },
  groups: {
    usual: {
      cases: 500,
      solved: 500,
      mature: 500,
      repeats: 45,
      zero: 0,
      cost: "30000000",
    },
    assisted: {
      cases: 480,
      solved: 480,
      mature: 480,
      repeats: 36,
      zero: 0,
      cost: "23520000",
    },
  },
  extra: "960000",
};
export const blank: Snapshot = {
  format: "pilot.v1",
  source: "scenario",
  month: null,
  instant: null,
  unit: null,
  groups: {
    usual: { cases: 0, solved: 0, mature: 0, repeats: 0, zero: 0, cost: "0" },
    assisted: {
      cases: 0,
      solved: 0,
      mature: 0,
      repeats: 0,
      zero: 0,
      cost: "0",
    },
  },
  extra: "0",
};

type TextGroup = Record<keyof Cohort, string>;
export interface Fields {
  usual: TextGroup;
  assisted: TextGroup;
  code: string;
  digits: number;
  extra: string;
}
export function major(minor: string, digits: number) {
  const n = minor.padStart(digits + 1, "0");
  return digits ? n.slice(0, -digits) + "," + n.slice(-digits) : n;
}
export function asForm(s: Snapshot): Fields {
  const digits = s.unit?.digits ?? 0;
  function group(v: Cohort) {
    const inputs = {} as TextGroup;
    for (const [key] of rows)
      inputs[key] = key === "cost" ? major(v.cost, digits) : String(v[key]);
    return inputs;
  }
  return {
    usual: group(s.groups.usual),
    assisted: group(s.groups.assisted),
    code: s.unit?.code ?? "",
    digits,
    extra: major(s.extra, digits),
  };
}
function amount(text: string, digits: number) {
  if (!/^[0-9]{1,30}([,.][0-9]{1,4})?$/.test(text)) return null;
  const [whole, cents = ""] = text.replace(",", ".").split(".");
  if (cents.length > digits) return null;
  const raw = BigInt(whole + cents.padEnd(digits, "0")).toString();
  return raw.length <= 30 ? raw : null;
}

export type Fault = { field: string; message: string };
export function parse(form: Fields): Snapshot | Fault {
  const digits = form.digits;
  if ((form.code || digits) && !/^[A-Z]{3}$/.test(form.code))
    return {
      field: "code",
      message:
        "Укажите три латинские буквы кода или выберите целые единицы без кода.",
    };
  const unit: Unit | null = form.code ? { code: form.code, digits } : null;
  const groups = {} as Record<Arm, Cohort>;
  const money = digits
    ? "Не более " + digits + " знаков после запятой."
    : "Нужно целое число в выбранных единицах.";
  for (const a of arms) {
    const g = {} as Cohort;
    for (const [k] of rows) {
      const field = a + "-" + k;
      const v = form[a][k];
      if (k === "cost") {
        const cost = amount(v, digits);
        if (cost === null)
          return { field, message: "Проверьте сумму. " + money };
        g.cost = cost;
      } else {
        if (!/^[0-9]{1,16}$/.test(v) || !Number.isSafeInteger(Number(v)))
          return {
            field,
            message: "Введите целое число от нуля до 9 007 199 254 740 991.",
          };
        g[k] = Number(v);
      }
    }
    const message = issue(g);
    if (message)
      return {
        field:
          a +
          "-" +
          (g.solved > g.cases
            ? "solved"
            : g.mature > g.solved
              ? "mature"
              : g.repeats > g.mature
                ? "repeats"
                : g.zero > g.cases
                  ? "zero"
                  : "cost"),
        message,
      };
    groups[a] = g;
  }
  const extra = amount(form.extra, digits);
  if (extra === null)
    return {
      field: "extra",
      message: "Проверьте дополнительные расходы. " + money,
    };
  return { ...blank, groups, unit, extra };
}
