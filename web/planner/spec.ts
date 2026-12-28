export const defaults = {
  organization: "",
  administrator: "owner",
  service: "",
  alpha: "",
  beta: "",
  east: "",
  west: "",
  host: "",
  port: "5432",
  name: "netdoctor",
  owner: "nd_owner",
  api: "nd_cabinet",
  worker: "nd_worker",
  uid: "10001",
  gid: "10001",
  application: "",
  point: "",
};
export type Values = typeof defaults;
export type Field = keyof Values;
export type Problems = Partial<Record<Field | "bundle", string>>;
export type Mode = "production" | "staging";
export type Kit = {
  architecture: "amd64" | "arm64";
  fingerprint: string;
  application: string;
  point: string;
  edge: string;
};
export type Config = { form: Values; mode: Mode; offline: boolean; kit?: Kit };
const token = /^[a-z0-9_-]{2,40}$/;
const account = /^[a-z][a-z0-9_]{1,39}$/;
const digest = /^[0-9a-f]{64}$/;
function exact(
  value: unknown,
  keys: string[],
): value is Record<string, unknown> {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.keys(value).sort().join("\n") === [...keys].sort().join("\n") &&
    keys.every((name) => Object.hasOwn(value, name))
  );
}
function manifestParts(
  data: unknown,
  names: string[],
): data is Record<string, string> {
  return (
    exact(data, names) &&
    names.every((name) => {
      const hash = data[name];
      return (
        typeof hash === "string" && digest.test(hash) && new Set(hash).size > 1
      );
    }) &&
    new Set(Object.values(data)).size === names.length
  );
}
async function raw(file: File, max: number) {
  if (!file.size || file.size > max) throw Error();
  const bytes = await file.arrayBuffer();
  const text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  const data: unknown = JSON.parse(text);
  return { bytes, data };
}
export async function readKit(file: File): Promise<Kit> {
  const { bytes, data } = await raw(file, 8192);
  if (
    !exact(data, ["format", "architecture", "files", "images"]) ||
    (data.format !== "servers.v1" && data.format !== "servers.v2") ||
    (data.architecture !== "amd64" && data.architecture !== "arm64") ||
    !manifestParts(data.files, [
      "manage.py",
      "images.tar.gz",
      "README.md",
      ...(data.format === "servers.v2" ? ["plan.html"] : []),
    ]) ||
    !manifestParts(data.images, ["application", "point", "operator", "edge"])
  )
    throw Error();
  const hashes = data.images;
  const ref = (key: string) =>
    "netdoctor-enterprise:" + data.architecture + "-" + key + "-" + hashes[key];
  const fingerprint = Array.from(
    new Uint8Array(await crypto.subtle.digest("SHA-256", bytes)),
    (i) => i.toString(16).padStart(2, "0"),
  ).join("");
  return {
    architecture: data.architecture,
    fingerprint,
    application: ref("application"),
    point: ref("point"),
    edge: ref("edge"),
  };
}
export function host(value: string) {
  const labels = value.split(".");
  const last = labels.at(-1) ?? "";
  return (
    labels.length >= 2 &&
    value.length <= 253 &&
    /^[a-z]{2,}$/.test(last) &&
    !["localhost", "local"].includes(last) &&
    labels.every((label) =>
      /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label),
    )
  );
}
export function normalize(value: string) {
  return value
    .trim()
    .replace(/^https:\/\//i, "")
    .replace(/\/$/, "")
    .toLowerCase();
}
function positive(value: string, limit: number) {
  return /^[1-9][0-9]{0,9}$/.test(value) && Number(value) <= limit;
}
function registry(value: string) {
  const parts =
    /^([a-z0-9.-]+)(?::([1-9][0-9]{0,4}))?(?:\/[a-z0-9]+(?:[._-][a-z0-9]+)*)+@sha256:([a-f0-9]{64})$/.exec(
      value,
    );
  return (
    value.length >= 76 &&
    value.length <= 360 &&
    parts &&
    host(parts[1]) &&
    (!parts[2] || positive(parts[2], 65535)) &&
    new Set(parts[3]).size > 1
  );
}
function ipv4(value: string) {
  const groups = value.split(".");
  if (
    groups.length !== 4 ||
    !groups.every((s) => /^(?:0|[1-9][0-9]{0,2})$/.test(s) && Number(s) <= 255)
  )
    return false;
  const [a, b] = groups.map(Number);
  return a !== 0 && a !== 127 && a < 224 && !(a === 169 && b === 254);
}
export function observer(value: string) {
  if (ipv4(value)) return value;
  if (!/^[a-f0-9:]+$/i.test(value) || !value.includes(":")) return "";
  try {
    const text = new URL("https://[" + value + "]/").hostname.slice(1, -1);
    const prefix = parseInt(text.split(":")[0] || "0", 16);
    return (prefix >= 0x2000 && prefix < 0x4000) ||
      (prefix >= 0xfc00 && prefix <= 0xfdff)
      ? text
      : "";
  } catch {
    return "";
  }
}
export function problems({ form: v, offline, kit }: Config): Problems {
  const errors: Problems = {};
  for (const key of ["organization", "administrator"] as const)
    if (!token.test(v[key]))
      errors[key] =
        "От 2 до 40 знаков. Строчная латиница, цифры, дефис или подчёркивание.";
  const addresses = new Set<string>();
  for (const key of ["service", "alpha", "beta"] as const) {
    const name = normalize(v[key]);
    if (!host(name))
      errors[key] = "Домен без пути и порта, например care.example.org.";
    else if (addresses.has(name))
      errors[key] = "У каждого из трёх сайтов должен быть свой домен.";
    addresses.add(name);
  }
  if (!host(v.host)) errors.host = "Укажите домен базы без протокола и порта.";
  if (!positive(v.port, 65535)) errors.port = "Порт от 1 до 65535.";
  if (
    !account.test(v.name) ||
    ["template0", "template1", "postgres"].includes(v.name)
  )
    errors.name =
      "Выберите отдельную базу. От 2 до 40 знаков, первая буква латинская.";
  const roles = new Set([
    "postgres",
    "public",
    "nd_review",
    "nd_api",
    "nd_delivery",
  ]);
  for (const key of ["owner", "api", "worker"] as const) {
    if (!account.test(v[key]))
      errors[key] =
        "От 2 до 40 знаков, первая буква латинская. Далее допустимы цифры и подчёркивание.";
    else if (v[key].startsWith("pg_") || roles.has(v[key]))
      errors[key] = "Роль занята или зарезервирована.";
    roles.add(v[key]);
  }
  for (const key of ["east", "west"] as const)
    if (!observer(v[key]))
      errors[key] = "Введите выходной адрес IPv4 или IPv6 без маски и порта.";
  if (!errors.east && observer(v.east) === observer(v.west))
    errors.west = "Для двух наблюдателей нужны разные адреса.";
  for (const key of ["uid", "gid"] as const)
    if (!positive(v[key], 2147483647))
      errors[key] = "Целое число от 1 до 2147483647.";
  if (offline) {
    if (!kit) errors.bundle = "Откройте servers.json из проверенной поставки.";
  } else {
    for (const key of ["application", "point"] as const)
      if (!registry(v[key]))
        errors[key] =
          "Укажите адрес реестра, путь к образу и @sha256 с 64 знаками.";
    if (!errors.application && v.application.slice(-64) === v.point.slice(-64))
      errors.point = "Для точек нужен другой образ.";
  }
  return errors;
}
export function plan(config: Config) {
  if (Object.keys(problems(config)).length) throw Error();
  const { form: v, mode, offline, kit } = config;
  return {
    format: offline ? "deployment.offline.v1" : "deployment.v1",
    environment: mode,
    site: {
      format: "site.v1",
      organization: v.organization,
      service: "https://" + normalize(v.service),
      alpha: "https://" + normalize(v.alpha),
      beta: "https://" + normalize(v.beta),
    },
    database: {
      host: v.host,
      port: Number(v.port),
      name: v.name,
      owner: v.owner,
      api: v.api,
      worker: v.worker,
    },
    administrator: v.administrator,
    east: observer(v.east),
    west: observer(v.west),
    uid: Number(v.uid),
    gid: Number(v.gid),
    application: offline ? kit?.application : v.application,
    point: offline ? kit?.point : v.point,
    ...(offline ? { edge: kit?.edge } : {}),
  };
}

export type Previous = { config: Config; references: string[] };
export function changed(previous: Previous | undefined, config: Config) {
  if (!previous) return false;
  const { mode, form } = previous.config;
  return (
    mode !== config.mode ||
    (
      [
        "organization",
        "administrator",
        "host",
        "port",
        "name",
        "owner",
        "api",
        "worker",
      ] as const
    ).some((key) => form[key] !== config.form[key])
  );
}
export function otherImages(previous: Previous | undefined, config: Config) {
  if (!previous || !config.kit || !previous.config.offline || !config.offline)
    return false;
  return (
    previous.references.join(" ") !==
    [config.kit.application, config.kit.point, config.kit.edge].join(" ")
  );
}

export async function readPlan(file: File): Promise<Previous> {
  const { data } = await raw(file, 16384);
  const keys = [
    "format",
    "environment",
    "site",
    "database",
    "administrator",
    "east",
    "west",
    "uid",
    "gid",
    "application",
    "point",
  ];
  const offline = exact(data, [...keys, "edge"]);
  if (
    !exact(data, offline ? [...keys, "edge"] : keys) ||
    data.format !== (offline ? "deployment.offline.v1" : "deployment.v1") ||
    (data.environment !== "staging" && data.environment !== "production") ||
    !exact(data.site, ["format", "organization", "service", "alpha", "beta"]) ||
    data.site.format !== "site.v1" ||
    !exact(data.database, ["host", "port", "name", "owner", "api", "worker"])
  )
    throw Error();
  const v = { ...defaults };
  function field(obj: Record<string, unknown>, name: Field) {
    const value = obj[name];
    if (typeof value !== "string") throw Error();
    return value;
  }
  for (const key of ["service", "alpha", "beta"] as const) {
    const value = field(data.site, key);
    const domain = normalize(value);
    if ("https://" + domain !== value) throw Error();
    v[key] = domain;
  }
  v.organization = field(data.site, "organization");
  for (const key of ["host", "owner", "api", "worker", "name"] as const)
    v[key] = field(data.database, key);
  for (const key of ["east", "west", "administrator"] as const)
    v[key] = field(data, key);
  for (const key of ["port", "uid", "gid"] as const) {
    const value = key === "port" ? data.database.port : data[key];
    if (typeof value !== "number" || !Number.isSafeInteger(value))
      throw Error();
    v[key] = String(value);
  }
  const references: string[] = [];
  if (!offline) {
    v.application = field(data, "application");
    v.point = field(data, "point");
  } else {
    const digests = new Set<string>();
    const arches = new Set<string>();
    for (const role of ["application", "point", "edge"]) {
      const ref = data[role];
      if (typeof ref !== "string") throw Error();
      const match =
        /^netdoctor-enterprise:(amd64|arm64)-(application|point|edge)-([a-f0-9]{64})$/.exec(
          ref,
        );
      if (!match || match[2] !== role || new Set(match[3]).size <= 1)
        throw Error();
      arches.add(match[1]);
      digests.add(match[3]);
      references.push(ref);
    }
    if (arches.size !== 1 || digests.size !== 3) throw Error();
  }
  const config: Config = { form: v, offline, mode: data.environment };
  if (Object.keys(problems(config)).some((key) => key !== "bundle"))
    throw Error();
  return { config, references };
}
