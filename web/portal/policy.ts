import { nodes, type NodeId } from "./api";

import type { Unit } from "./money";

export const numeric = [
  ["grant_seconds", "Срок кода, секунд", 30, 600],
  ["report_days", "Хранение отчёта, дней", 1, 14],
  ["monthly_cap", "Лимит оплачиваемых линий", 0, 10000000],
  ["line_minor", "Тариф за линию", 0, 1000000000],
  ["setup_minor", "Подключение", 0, 1000000000],
  ["minute_minor", "Минута оператора", 0, 1000000000],
  ["visit_minor", "Стоимость выезда", 0, 1000000000],
] as const;

export type Key = (typeof numeric)[number][0];
export type Inputs = Record<Key, string>;
export type Values = Record<Key, number>;
export interface Policy extends Values {
  revision: number;
  pilot: boolean;
  integration: boolean;
  nodes: NodeId[];
  allowed_clients: string[];
}

export function asInputs(source: Values): Inputs {
  return Object.fromEntries(
    numeric.map(([k]) => [k, String(source[k])]),
  ) as Inputs;
}

export function integer(n: unknown, min: number, max: number): n is number {
  return (
    typeof n === "number" && Number.isSafeInteger(n) && n >= min && n <= max
  );
}

export function amounts(fields: Inputs): Values | null {
  const values = {} as Values;
  for (const [key, , min, max] of numeric) {
    const n = Number(fields[key]);
    if (!/^[0-9]+$/.test(fields[key]) || !integer(n, min, max)) return null;
    values[key] = n;
  }
  return values;
}

export async function readPolicy(
  file: File,
  unit: Unit | null,
): Promise<Inputs> {
  if (file.size > 4096) throw Error();
  const text = new TextDecoder("utf-8", { fatal: true }).decode(
    await file.arrayBuffer(),
  );
  const source = JSON.parse(text);
  if (
    !source ||
    (unit
      ? source.format !== "policy.v2" ||
        source.unit?.code !== unit.code ||
        source.unit?.digits !== unit.digits ||
        Object.keys(source.unit).length !== 2
      : source.format !== "policy.v1") ||
    Object.keys(source).length !== numeric.length + (unit ? 2 : 1) ||
    !numeric.every(
      ([k, , min, max]) =>
        Object.hasOwn(source, k) && integer(source[k], min, max),
    )
  )
    throw Error();
  return asInputs(source);
}

export function draft(
  form: FormData,
  revision: number,
  values: Values,
): Policy | null {
  const versions = String(form.get("versions") ?? "")
    .split(/[,\s]+/)
    .filter(Boolean);
  if (
    !versions.length ||
    versions.length > 20 ||
    new Set(versions).size !== versions.length ||
    !versions.every((v) => /^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$/.test(v))
  )
    return null;
  return {
    ...values,
    revision,
    allowed_clients: versions,
    integration: form.has("integration"),
    pilot: form.has("pilot"),
    nodes: form
      .getAll("nodes")
      .filter(
        (id): id is NodeId =>
          typeof id === "string" && Object.hasOwn(nodes, id),
      ),
  };
}

export const numberFormat = new Intl.NumberFormat("ru-RU");

export function differences(before: Policy, after: Policy) {
  const changes: string[][] = [];
  for (const [key, label] of numeric) {
    if (before[key] !== after[key])
      changes.push([
        label,
        numberFormat.format(before[key]),
        numberFormat.format(after[key]),
      ]);
  }
  const list = (policy: Policy) =>
    policy.nodes
      .map((id) => nodes[id])
      .sort()
      .join(", ") || "Нет";
  for (const [label, prev, next] of [
    ["Узлы", list(before), list(after)],
    [
      "Версии",
      before.allowed_clients.join(", "),
      after.allowed_clients.join(", "),
    ],
    ["Пилот", before.pilot ? "Да" : "Нет", after.pilot ? "Да" : "Нет"],
    [
      "Обмен",
      before.integration ? "Да" : "Нет",
      after.integration ? "Да" : "Нет",
    ],
  ])
    if (prev !== next) changes.push([label, prev, next]);
  return changes;
}
