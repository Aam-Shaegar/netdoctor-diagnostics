import { invoke } from "@tauri-apps/api/core";
export const symptoms = {
  call: "Прерывается звонок",
  slow: "Медленная загрузка",
  disconnect: "Пропадает связь",
};
export const channels = {
  wifi: "Wi-Fi",
  ethernet: "Кабель",
  mobile: "Мобильная сеть",
  offline: "Нет маршрута",
  other: "Тип не определён",
};
export const changes = {
  start: "Начало",
  wake: "После паузы системы",
  route: "Смена сети",
  resume: "Продолжение",
  cable: "По кабелю",
  near: "У роутера",
  retest: "Повтор",
  after_fix: "После исправления",
};
export const reasons = {
  denied: "Нет разрешения",
  unsupported: "Недоступно на устройстве",
  no_route: "Нет маршрута",
  instrument: "Нет данных от измерителя",
  skipped: "Нет замера",
  budget: "Лимит трафика",
};
export type Medium = keyof typeof channels;
export type Symptom = keyof typeof symptoms;
export type Probe =
  { hit: number } | { absent: keyof typeof reasons } | "timeout";
export interface Sample {
  at_ms: number;
  gateway: Probe;
  alpha: Probe;
  beta: Probe;
  dns: Probe;
  tcp: Probe;
  load_missing?: keyof typeof reasons;
  health: string[];
  load_bytes: number;
}
export interface Span {
  start_ms: number;
  end_ms: number | null;
  link: {
    medium: Medium;
    vpn: boolean | null;
    radio_dbm: { Ok: number } | { Err: keyof typeof reasons };
  };
  change: keyof typeof changes;
  samples: Sample[];
  marks_ms: number[];
}
export interface Session {
  id: string;
  utc_ms: number;
  symptom: Symptom;
  synthetic: boolean;
  controls: "local" | "external" | "unknown";
  intervals: Span[];
}
export interface Settings {
  symptom: Symptom;
  background: boolean;
  duration_secs: number;
  budget_kb: number;
  radio: boolean;
  gateway: boolean;
}
export interface Active {
  session: Session;
  settings: Settings;
  elapsed_ms: number;
  spent: number;
  paused: boolean;
  load: boolean;
}
export interface Company {
  installation: string;
  site: import("../company").Site;
  profile: import("../company").Profile;
  revision: number;
  report_days: number;
  grant_seconds: number;
  allowed_clients: string[];
}
export type Directory = {
  selected: string | null;
  entries: Record<string, Company>;
};
export type Proposal = {
  proposal: string;
  company: Company;
  compatible: boolean;
};
export interface Progress {
  revision: number;
  elapsed_ms: number;
}
export interface State {
  revision: number;
  company: {
    installation: string;
    revision: number;
    name: string;
    initials: string;
    palette: string;
    service: string;
  } | null;
  fixed: boolean;
  version: string;
  directory_error: boolean;
  lab: boolean;
  active: Active | null;
  last: string | null;
  problem: string | null;
}
export interface HistoryItem extends Omit<Session, "intervals"> {
  duration_ms: number;
  marks: number;
  medium: Medium[];
}
export interface Advice {
  cause: string | null;
  action: string;
  evidence: string;
  model: string | null;
  confidence: number | null;
}
export interface Series {
  attempts: number;
  missed: number;
  loss: number | null;
  median_ms: number | null;
  p95_ms: number | null;
  spread_ms: number | null;
  missing: Partial<Record<keyof typeof reasons, number>>;
}
export interface Stats {
  start_ms: number;
  duration_ms: number;
  marks_ms: number[];
  gateway: Series;
  alpha: Series;
  beta: Series;
  dns: Series;
  tcp?: Series | null;
  load_failures?: number;
  medium: Medium;
  health: string[];
  change: keyof typeof changes;
  load_bytes: number;
  radio_dbm: number | null;
  radio_missing: keyof typeof reasons | null;
  vpn: boolean | null;
  deviation_ms: number | null;
  simultaneous: number | null;
}
export interface Report {
  session: Session;
  summary: {
    schema: string;
    rules?: string | null;
    first: Advice;
    refined: Advice | null;
    intervals: Stats[];
    hour_utc: number;
  };
  predictions: { status: string; version?: string }[];
}
export interface Transfer {
  id: string;
  state:
    "queued" | "linked" | "unconfirmed" | "rejected" | "revoked" | "erased";
  created_ms: number;
  expires_ms: number;
  deadline_ms: number;
  training: boolean;
  receipt: { id: string } | null;
}
export interface Preview {
  preview: string;
  summary: Report["summary"];
  recipient: string;
  company: string | null;
  report_days: number;
  grant_seconds: number;
}
export type Command =
  | { op: "watch"; revision: number; session: string }
  | { op: "companies" | "company_profile" }
  | { op: "inspect_company"; address: string }
  | { op: "connect_company"; proposal: string }
  | { op: "select_company"; id: string | null }
  | { op: "forget_company"; id: string }
  | { op: "transfers" }
  | { op: "preview" | "locate"; id: string }
  | {
      op: "share";
      preview: string;
      code: string;
      support: boolean;
      training: boolean;
    }
  | { op: "withdraw"; id: string; erase: boolean }
  | {
      op:
        | "state"
        | "history"
        | "replay"
        | "mark"
        | "pause"
        | "resume"
        | "stop"
        | "authorize_load";
    }
  | { op: "begin"; settings: Settings }
  | { op: "compare"; change: keyof typeof changes }
  | { op: "open" | "delete"; id: string };
export type Execute = <T>(input: Command) => Promise<T>;
export const execute: Execute = (input) => invoke("execute", { input });
export const elapsed = (ms: number) => {
  const s = Math.floor(ms / 1000);
  return [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60]
    .slice(s >= 3600 ? 0 : 1)
    .map((x) => String(x).padStart(2, "0"))
    .join(":");
};
export const when = (ms: number) =>
  new Date(ms).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
export const signals = {
  gateway: "Шлюз",
  alpha: "Узел A",
  beta: "Узел B",
  dns: "Имя DNS",
  tcp: "TCP к узлу A",
};
export const signalNames = Object.keys(signals) as (keyof typeof signals)[];
export function reading(p: Probe | undefined) {
  if (!p) return "Ожидание";
  if (p === "timeout") return "Нет ответа";
  return "hit" in p ? p.hit + " мс" : reasons[p.absent];
}
export const message: Record<string, string> = {
  disabled: "Рекомендации приостановлены. Все наблюдения сохранены.",
  offline: "Устройство не видит маршрут в сеть.",
  instrument_down:
    "Подтверждён сбой контрольного узла. Его данные нельзя использовать для оценки линии.",
  gateway_silent:
    "Шлюз не ответил на этот тип проверки. Внешний узел при этом доступен.",
  cable_stable:
    "По кабелю связь стабильна. Вероятнее всего, проблема на беспроводном участке.",
  local_loss:
    "На Wi-Fi ухудшились ответы шлюза и внешнего узла. Возможна проблема на беспроводном участке.",
  name_slow:
    "Разрешение контрольного имени замедлилось, хотя другие проверки проходят.",
  multiple_slow:
    "Оба исправных узла замедлились при стабильном ответе шлюза. Возможна проблема за пределами домашней сети.",
  one_slow:
    "Отклонение видно на пути к одному контрольному узлу. Этого недостаточно для вывода о состоянии всей линии.",
  vpn: "Маршрут проходит через туннель. Отделить его влияние пока нельзя.",
  insufficient: "Данных для вывода о причине пока недостаточно.",
  no_deviation: "В этом интервале устойчивого ухудшения связи не видно.",
  load: "Шлюз и оба узла отвечают с задержкой. Причина пока неясна.",
};
export function explain(advice: Advice) {
  if (
    advice.cause === "load" &&
    advice.evidence === "load" &&
    advice.action === "pause_load"
  ) {
    return "Возможна высокая нагрузка на домашнюю сеть. Время ответа шлюза и двух точек сильно менялось. DNS отвечал стабильно.";
  }
  return message[advice.evidence] ?? message.insufficient;
}
export const actions: Record<string, string> = {
  connect: "Проверьте подключение устройства к сети.",
  compare:
    "Сравните с кабелем. Если его нет, повторите замер рядом с роутером.",
  move_near: "Повторите проверку рядом с роутером.",
  repeat: "Повторите замер в тех же условиях.",
  check_line: "Попросите поддержку проверить линию в это время.",
  check_name: "Повторите проверку разрешения имени.",
  pause_load: "Если идут загрузки, поставьте их на паузу и повторите замер.",
  observe: "Отметьте следующий сбой во время измерения.",
};
