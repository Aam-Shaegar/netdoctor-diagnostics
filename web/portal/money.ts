import { type API, useResource } from "./api";

export interface Unit {
  code: string;
  digits: number;
}
export interface UnitInfo {
  unit: (Unit & { registered_at: string }) | null;
}

export function useUnit(api: API) {
  return useResource<UnitInfo>(api, "accounting/unit");
}

export function display(amount: bigint | string | number, unit?: Unit | null) {
  const [raw, fraction = ""] = String(amount).split(",");
  const n = BigInt(raw);
  const digits = unit?.digits ?? 0;
  const divisor = 10n ** BigInt(digits);
  const whole = (n / divisor).toLocaleString("ru-RU");
  const decimal =
    (digits ? (n % divisor).toString().padStart(digits, "0") : "") + fraction;
  return whole + (decimal ? "," + decimal : "");
}

export function amountWithUnit(amount: bigint | number, unit?: Unit | null) {
  return display(amount, unit) + (unit ? " " + unit.code : "");
}

export function minorLabel(unit?: Unit | null) {
  if (!unit) return "мин. ден. ед.";
  return unit.digits ? unit.code + " × " + display(1, unit) : unit.code;
}
