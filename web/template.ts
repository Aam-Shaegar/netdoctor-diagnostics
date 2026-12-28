import type { Profile } from "./company";
import { profileValue } from "./profile";
import { type Values, numeric, integer } from "./portal/policy";
import { type Unit, display } from "./portal/money";

export interface Template {
  format: "setup.v1";
  profile: Profile;
  terms: Values;
  unit: Unit | null;
}

export const fileName = "netdoctor-setup.json";
export const sameUnit = (a: Unit | null, b: Unit | null) =>
  a?.code === b?.code && a?.digits === b?.digits;
export const unitLabel = (u: Unit | null) =>
  u ? u.code + " · шаг " + display(1, u) : "Без кода · целые единицы";

const dnsName = (host: string) => {
  const labels = host.split(".");
  const last = labels.at(-1)!;
  return (
    host.length <= 253 &&
    labels.length > 1 &&
    /^[a-z]{2,}$/.test(last) &&
    !["localhost", "local"].includes(last) &&
    labels.every((x) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(x))
  );
};
function allowedLink(url: string) {
  const parts = /^https:\/\/([a-z0-9.-]+)(\/[a-zA-Z0-9._~/-]*)?$/.exec(url);
  return Boolean(
    parts &&
    dnsName(parts[1]) &&
    !(parts[2] || "").split("/").some((part) => part === "." || part === ".."),
  );
}

const plain = (value: string, limit: number) =>
  value.trim() === value &&
  [...value].length <= limit &&
  !/[<>\p{C}\p{Z}]/u.test(value.replaceAll(" ", ""));

export function profileFault(p: Profile): string {
  if ([...p.name].length < 2 || !plain(p.name, 56))
    return "Введите название от 2 до 56 знаков без разметки.";
  if (!/^[A-ZА-ЯЁ0-9]{1,3}$/.test(p.initials))
    return "В сокращении нужны от одной до трёх заглавных букв или цифр.";
  if (!plain(p.greeting, 160) || !plain(p.hours, 80))
    return "Проверьте текст приветствия и часы работы. Уберите разметку и пробелы по краям.";
  const digits = p.phone.replace(/\D/g, "").length;
  if (
    p.phone &&
    (p.phone.length > 26 ||
      !/^\+?[0-9][0-9 ()-]*[0-9]$/.test(p.phone) ||
      digits < 5 ||
      digits > 15)
  )
    return "Проверьте телефон. Нужны от 5 до 15 цифр без добавочного номера.";
  if (
    p.support_url &&
    (p.support_url.length > 240 || !allowedLink(p.support_url))
  )
    return "Для поддержки укажите HTTPS-страницу с доменом в нижнем регистре без порта и параметров.";
  return "";
}

export async function readTemplate(file: File): Promise<Template> {
  const invalid = Error(
    "Выберите шаблон NetDoctor в формате setup.v1, до 64 КБ.",
  );
  if (!file.size || file.size > 65536) throw invalid;
  let parsed;
  try {
    parsed = JSON.parse(
      new TextDecoder("utf-8", { fatal: true }).decode(
        await file.arrayBuffer(),
      ),
    );
  } catch {
    throw invalid;
  }
  if (
    !parsed ||
    typeof parsed !== "object" ||
    parsed.format !== "setup.v1" ||
    Object.keys(parsed).sort().join() !== "format,profile,terms,unit"
  )
    throw invalid;
  const profile = profileValue(parsed.profile, invalid);
  const fault = profileFault(profile);
  if (fault) throw Error(fault);
  const { terms, unit } = parsed;
  if (
    !terms ||
    typeof terms !== "object" ||
    Object.keys(terms).length !== numeric.length ||
    !numeric.every(
      ([key, , min, max]) =>
        Object.hasOwn(terms, key) && integer(terms[key], min, max),
    )
  )
    throw invalid;
  if (
    unit !== null &&
    (!unit ||
      typeof unit !== "object" ||
      Object.keys(unit).length !== 2 ||
      typeof unit.code !== "string" ||
      !/^[A-Z]{3}$/.test(unit.code) ||
      !integer(unit.digits, 0, 4))
  )
    throw invalid;
  return { format: "setup.v1", profile, terms, unit };
}

export function previewTotal(values: Values, count: bigint) {
  const cap = BigInt(values.monthly_cap);
  const used = count > cap ? cap : count;
  const monthly = used * BigInt(values.line_minor);
  const total = monthly + (count > 0n ? BigInt(values.setup_minor) : 0n);
  return { used, monthly, total };
}
