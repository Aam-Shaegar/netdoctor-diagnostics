import { useCallback, useEffect, useState } from "react";
import {
  History,
  Monitor,
  Users,
  ShieldCheck,
  Settings2,
  Server,
  LogOut,
  Search,
} from "lucide-react";
import { type API, type Role, roles, time, useTask } from "./api";
import { Problem, Note } from "./common";

const kinds: Record<string, string> = {
  "session.created": "Вход в кабинет",
  "session.confirmed": "Дополнительное подтверждение входа",
  "session.revoked": "Выход из кабинета",
  "staff.disconnected": "Сеансы завершены администратором",
  "staff.created": "Создана учётная запись",
  "staff.rotated": "Заменены данные входа",
  "staff.changed": "Обновлены права сотрудника",
  "staff.activated": "Завершена регистрация",
  "cases.reassigned": "Обращения переданы сотруднику",
  "invitation.created": "Создано приглашение",
  "invitation.withdrawn": "Приглашение отозвано",
  "invitation.claimed": "Начата регистрация по приглашению",
  "accounting.unit": "Указана единица расчёта",
  "company.updated": "Сохранён профиль компании",
  "policy.updated": "Обновлены правила и тарифы",
  "team.mfa_required": "Второй фактор включён для всей команды",
  "team.mfa_optional": "Снято общее требование второго фактора",
  "organization.created": "Создана организация",
  "organization.bootstrap": "Подготовлен первый вход",
  "organization.upgraded": "Обновлена установка",
  "organization.resume": "Обслуживание возобновлено",
  "organization.suspend": "Обслуживание приостановлено",
  "organization.fence": "Сброшены выданные доступы",
  "organization.exported": "Выполнена выгрузка данных",
  "organization.retired": "Обслуживание прекращено",
};
const groups = {
  all: "Все действия",
  sessions: "Сеансы",
  people: "Команда",
  settings: "Настройки",
  operation: "Установка",
};
const icons = {
  sessions: ShieldCheck,
  people: Users,
  settings: Settings2,
  operation: Server,
};
const periods = { day: "24 часа", week: "7 дней", month: "30 дней" };
interface Filters {
  interval: keyof typeof periods;
  category: keyof typeof groups;
  login: string;
}
const initial: Filters = { interval: "week", category: "all", login: "" };
interface Account {
  id: string;
  login: string;
  role: Role;
  total: number;
  others: number;
  latest: string;
}
interface Entry {
  at: string;
  author: string | null;
  subject: string | null;
  kind: string;
  category: keyof typeof icons;
}
interface Result {
  since: string;
  next: string | null;
  events: Entry[];
  accounts: Account[];
  truncated: boolean;
}

function EventRow({ row }: { row: Entry }) {
  const Icon = icons[row.category];
  const name =
    row.author ??
    (row.kind === "invitation.claimed" ? "По приглашению" : "Система");
  return (
    <li>
      <span className="activity-icon" aria-hidden="true">
        <Icon />
      </span>
      <div>
        <strong>{kinds[row.kind] ?? groups[row.category]}</strong>
        <small>
          {name}
          {row.subject && row.subject !== row.author && <> → {row.subject}</>}
        </small>
      </div>
      <time dateTime={row.at} title={new Date(row.at).toLocaleString("ru-RU")}>
        {time(row.at)}
      </time>
    </li>
  );
}

function AccountRow({
  entry,
  busy,
  chosen,
  select,
  disconnect,
}: {
  entry: Account;
  busy: boolean;
  chosen: boolean;
  select: (id: string) => void;
  disconnect: () => void;
}) {
  const current = entry.others < entry.total;
  return (
    <li>
      <div>
        <strong>{entry.login}</strong> {current && <b>Вы</b>}
      </div>
      <small>
        {roles[entry.role]} · Сеансов {entry.total}
      </small>
      <small>Доступ до {time(entry.latest)}</small>
      {chosen ? (
        <div className="disconnect">
          <strong>Завершить {current ? "другие " : ""}сеансы?</strong>
          <p>
            {current && "Текущий вход сохранится. "}Сотрудник сможет войти
            заново. Для запрета входа отключите доступ в разделе «Команда».
          </p>
          <div className="buttons">
            <button className="danger" disabled={busy} onClick={disconnect}>
              Подтвердить выход
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => select("")}
            >
              Отмена
            </button>
          </div>
        </div>
      ) : (
        entry.others > 0 && (
          <button
            className="end-access"
            disabled={busy}
            onClick={() => select(entry.id)}
          >
            <LogOut />
            {current ? "Завершить другие сеансы" : "Завершить сеансы"}
          </button>
        )
      )}
    </li>
  );
}

export function Activity({
  api,
  people,
}: {
  api: API;
  people: { login: string }[];
}) {
  const [data, setData] = useState<Result>();
  const [filter, setFilter] = useState(initial);
  const [selected, setSelected] = useState(initial);
  const [chosen, setChosen] = useState("");
  const [notice, setNotice] = useState("");
  const { error, busy, run } = useTask();
  const fetchPage = useCallback(
    async (f: Filters, cursor: string | null = null) => {
      const response = await api.post<Result>("team/activity", {
        ...f,
        login: f.login || null,
        cursor,
      });
      setData((prev) =>
        cursor && prev
          ? {
              ...prev,
              events: [...prev.events, ...response.events],
              next: response.next,
            }
          : response,
      );
      setFilter(f);
      setChosen("");
    },
    [api],
  );
  useEffect(() => {
    void run(() => fetchPage(initial));
  }, [fetchPage, run]);
  const dirty =
    filter.login !== selected.login ||
    filter.category !== selected.category ||
    filter.interval !== selected.interval;
  const search = (f: Filters) => {
    setNotice("");
    setSelected(f);
    setChosen("");
    void run(() => fetchPage(f));
  };
  const disconnect = (account: Account) =>
    void run(async () => {
      setNotice("");
      const result = await api.remove<{ revoked: number }>(
        "team/" + account.id + "/sessions",
      );
      setChosen("");
      setData(undefined);
      setNotice(account.login + " · Завершено сеансов " + result.revoked + ".");
      await fetchPage(filter);
    });
  return (
    <>
      <form
        className="panel activity-filters"
        onSubmit={(e) => {
          e.preventDefault();
          search(selected);
        }}
      >
        <label>
          Период
          <select
            value={selected.interval}
            name="activity-interval"
            onChange={(e) =>
              setSelected({
                ...selected,
                interval: e.target.value as Filters["interval"],
              })
            }
            disabled={busy}
          >
            {Object.entries(periods).map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          События
          <select
            value={selected.category}
            name="activity-category"
            onChange={(e) =>
              setSelected({
                ...selected,
                category: e.target.value as Filters["category"],
              })
            }
            disabled={busy}
          >
            {Object.entries(groups).map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Сотрудник
          <select
            name="activity-login"
            value={selected.login}
            onChange={(e) =>
              setSelected({ ...selected, login: e.target.value })
            }
            disabled={busy}
          >
            <option value="">Вся команда</option>
            {people.map((p) => (
              <option key={p.login} value={p.login}>
                {p.login}
              </option>
            ))}
          </select>
        </label>
        <button className="primary" disabled={busy}>
          <Search />
          Показать
        </button>
        <button
          type="button"
          className="secondary"
          disabled={busy}
          onClick={() => search(initial)}
        >
          Сбросить
        </button>
      </form>
      {dirty && (
        <p className="activity-help" role="status">
          Нажмите «Показать», чтобы применить фильтры.
        </p>
      )}
      {notice && <Note>{notice}</Note>}
      <Problem text={error} retry={() => search(selected)} />
      {busy && !data && (
        <div role="status" className="empty small">
          Загружаем журнал…
        </div>
      )}
      {data && (
        <div className="activity-layout" aria-busy={busy}>
          <section className="panel activity-history">
            <h2>
              <History />
              Журнал действий
            </h2>
            <p>
              {groups[filter.category]} · {filter.login || "Вся команда"} · с{" "}
              {time(data.since)}
            </p>
            {!data.events.length ? (
              <div className="empty small">Подходящих событий нет.</div>
            ) : (
              <ol>
                {data.events.map((row, i) => (
                  <EventRow key={i} row={row} />
                ))}
              </ol>
            )}
            {data.next && (
              <button
                className="secondary full"
                disabled={busy || dirty}
                onClick={() => void run(() => fetchPage(filter, data.next))}
              >
                Показать более ранние
              </button>
            )}
            <small>
              Время на этом устройстве. В журнале нет содержания обращений и
              отчётов.
            </small>
          </section>
          <section className="panel activity-access">
            <h2>
              <Monitor />
              Активные сеансы
            </h2>
            <p>{filter.login || "Вся команда"} · Текущее состояние</p>
            {!data.accounts.length && (
              <div className="empty small">Активных сеансов нет.</div>
            )}
            <ul>
              {data.accounts.map((account) => (
                <AccountRow
                  key={account.id}
                  entry={account}
                  busy={busy || dirty}
                  chosen={chosen === account.id}
                  select={setChosen}
                  disconnect={() => disconnect(account)}
                />
              ))}
            </ul>
            {data.truncated && (
              <p>
                Показаны первые 100 сотрудников. Выберите нужный логин выше.
              </p>
            )}
            <small>
              Обновите данные перед завершением сеансов. Действие
              распространяется на все активные входы выбранного сотрудника,
              кроме вашего текущего входа.
            </small>
          </section>
        </div>
      )}
    </>
  );
}
