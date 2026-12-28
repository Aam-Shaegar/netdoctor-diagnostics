import { useCallback, useEffect, useRef, useState } from "react";

export const roles = {
  agent: "Первая линия",
  engineer: "Сетевой инженер",
  supervisor: "Руководитель",
  admin: "Администратор",
};
export type Role = keyof typeof roles;
export interface Session {
  token: string;
  integration: boolean;
  user: string;
  role: Role;
  login: string;
  organization: string;
  expires: string;
  stepped_until: string | null;
}
export interface API {
  get<T>(route: string): Promise<T>;
  post<T>(route: string, value?: unknown): Promise<T>;
  put<T>(route: string, value: unknown): Promise<T>;
  remove<T = void>(route: string): Promise<T>;
}
export type PageProps = { api: API; session: Session };

const messages: Record<string, string> = {
  wrong_company:
    "Выбрана другая компания. Повторно откройте шаблон в нужной организации.",
  unit_mismatch:
    "Тарифы и настройки компании используют разные единицы расчёта.",
  retention_confirmation:
    "Подтвердите сокращение срока хранения уже принятых отчётов.",
  accounting_unit_fixed: "Единица расчёта уже закреплена. Обновите настройки.",
  stale_activity_page:
    "Журнал изменился или время просмотра истекло. Запросите события заново.",
  login_reserved: "Логин занят сотрудником или действующим приглашением.",
  invitation_missing:
    "Приглашение уже использовано или отозвано. Обновите список.",
  invitation_expired:
    "Приглашение недействительно или уже использовано. Запросите новое у администратора.",
  invalid_credentials: "Проверьте организацию, имя и ключ доступа.",
  invalid_factor: "Нужен новый шестизначный код из приложения второго фактора.",
  session_required: "Сессия истекла или была отозвана. Войдите заново.",
  role_denied: "Для этого действия нет прав.",
  self_change_denied:
    "Нельзя менять собственную запись или передать заявки себе же.",
  second_factor_required:
    "Подтвердите изменения новым кодом вверху страницы. Затем повторите действие.",
  rate_limit: "Слишком много запросов. Повторите через минуту.",
  invalid_input: "Проверьте заполненные поля и диапазоны значений.",
  duplicate_reference: "Заявка с таким номером уже есть в организации.",
  grant_not_found: "Код уже использован или недоступен. Обновите заявку.",
  case_closed: "Заявка завершена. Обновите список.",
  case_not_found: "Карточка недоступна. Обновите список своих обращений.",
  stale_case: "Другой сотрудник изменил карточку. Обновите её перед повтором.",
  two_reports_required: "Выберите два разных отчёта, до и после исправления.",
  retest_order:
    "Повтор должен быть получен позже и относиться к другому сеансу.",
  evidence_unavailable: "Один из отчётов больше недоступен. Обновите заявку.",
  ticket_missing: "По этому номеру система заявок ничего не вернула.",
  integration_disabled: "Интеграция отключена. Используйте ручное создание.",
  integration_unavailable:
    "Система заявок недоступна. Проверьте номер и повторите позже.",
  partner_not_configured: "Сначала подключите систему заявок на сервере.",
  stale_policy: "Настройки уже изменились. Обновите страницу настроек.",
  stale_company:
    "Профиль уже изменили. Сохраните черновик в файл и обновите данные.",
  stale_staff: "Права уже изменились. Обновите список сотрудников.",
  invalid_replacement: "Выберите действующего сотрудника первой линии.",
  node_denied: "Нет доступа к этому узлу.",
  incident_exists: "Инцидент уже зарегистрирован. Обновите список.",
  recovery_unconfirmed:
    "Ждём успешных повторных проверок по затронутым линиям.",
  insufficient_lines: "Недостаточно разных линий с подтверждённым ухудшением.",
  stale_incident: "Инцидент уже изменён. Обновите очередь.",
  dependency_unavailable: "Сервер временно недоступен. Повторите позже.",
};

export function connect(
  session: Session | undefined,
  expired: () => void,
): API {
  async function send<T>(
    method: string,
    route: string,
    value?: unknown,
  ): Promise<T> {
    const headers: Record<string, string> = {};
    if (session) headers.Authorization = "Bearer " + session.token;
    if (value !== undefined) headers["Content-Type"] = "application/json";
    let response: Response;
    try {
      response = await fetch("/api/v1/" + route, {
        method,
        headers,
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        body: value === undefined ? undefined : JSON.stringify(value),
        signal: AbortSignal.timeout(8000),
      });
    } catch {
      throw Error(
        "Нет ответа сервера. Проверьте связь. Перед повтором обновите данные — действие могло выполниться.",
      );
    }
    if (response.status === 204) return undefined as T;
    const answer = await response
      .json()
      .catch(() => ({ error: "invalid_reply" }));
    if (!response.ok || answer?.error) {
      if (session && response.status === 401) expired();
      throw Error(
        messages[answer?.error] ??
          "Не удалось выполнить запрос. Обновите данные и повторите.",
      );
    }
    return answer as T;
  }
  return {
    get: (route) => send("GET", route),
    post: (route, value) => send("POST", route, value),
    put: (route, value) => send("PUT", route, value),
    remove: (route) => send("DELETE", route),
  };
}

export const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Не удалось завершить действие.";
export function useTask() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const running = useRef(false);
  const run = useCallback(async (job: () => Promise<void>) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    setError("");
    try {
      await job();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
      running.current = false;
    }
  }, []);
  return { busy, error, run };
}

export function useResource<T>(api: API, route: string, interval = 0) {
  const [data, setData] = useState<T>();
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const current = useRef(0);
  const load = useCallback(async () => {
    const generation = ++current.current;
    setBusy(true);
    try {
      const answer = await api.get<T>(route);
      if (generation === current.current) {
        setError("");
        setData(answer);
      }
    } catch (e) {
      if (generation === current.current) {
        setData(undefined);
        setError(errorText(e));
      }
    } finally {
      if (generation === current.current) setBusy(false);
    }
  }, [api, route]);
  useEffect(() => {
    setData(undefined);
    void load();
    const timer = interval ? setInterval(load, interval) : undefined;
    return () => {
      current.current++;
      clearInterval(timer);
    };
  }, [load, interval]);
  return { data, busy, error, load };
}
export function time(value: string | number) {
  return new Date(value).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}
export function hour(value: number) {
  return (
    new Date(value * 3600000).toLocaleString("ru-RU", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      timeZone: "UTC",
    }) + " UTC"
  );
}
export const number = (n: number) =>
  n.toLocaleString("ru-RU", { maximumFractionDigits: 2 });
export const percent = (n: number | null) =>
  n === null ? "Нет данных" : number(n * 100) + "%";
export const nodes = { alpha: "Узел A", beta: "Узел B" };
export type NodeId = keyof typeof nodes;
