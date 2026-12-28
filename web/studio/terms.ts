import type { Unit } from "../portal/money";
import { numeric, type Values, type Inputs, integer } from "../portal/policy";

export const blank: Values = {
  grant_seconds: 600,
  report_days: 14,
  monthly_cap: 1000,
  setup_minor: 0,
  line_minor: 0,
  minute_minor: 0,
  visit_minor: 0,
};

export function fields(value: Values, unit: Unit | null): Inputs {
  const scale = unit?.digits ?? 0;
  const result = {} as Inputs;
  for (const [k] of numeric) {
    const raw = String(value[k]).padStart(scale + 1, "0");
    result[k] =
      scale && k.endsWith("_minor")
        ? raw.slice(0, -scale) + "," + raw.slice(-scale)
        : String(value[k]);
  }
  return result;
}

export type Issue = { key: keyof Inputs; message: string };
export function parse(form: Inputs, unit: Unit | null): Values | Issue {
  const result = {} as Values;
  for (const [key, label, min, max] of numeric) {
    const [main, fraction = ""] = form[key].replace(",", ".").split(".");
    const digits = key.endsWith("_minor") ? (unit?.digits ?? 0) : 0;
    if (
      !/^[0-9]{1,10}([,.][0-9]{1,4})?$/.test(form[key]) ||
      fraction.length > digits
    )
      return {
        key,
        message:
          label +
          " — " +
          (digits
            ? "до " + digits + " знаков после запятой."
            : "нужно целое неотрицательное число."),
      };
    const value = Number(main + fraction.padEnd(digits, "0"));
    if (!integer(value, min, max))
      return {
        key,
        message:
          label +
          " — от " +
          min +
          " до " +
          (max / 10 ** digits).toLocaleString("ru-RU") +
          ".",
      };
    result[key] = value;
  }
  return result;
}
