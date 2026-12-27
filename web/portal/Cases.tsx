import { useState } from "react";
import {
  ArrowRight,
  ClipboardList,
  KeyRound,
  Plus,
  Search,
  ShieldCheck,
} from "lucide-react";
import { Details } from "../desktop/Result";
import {
  actions,
  message,
  symptoms,
  type Report,
  type Symptom,
} from "../desktop/types";
import {
  useResource,
  useTask,
  nodes,
  hour,
  time,
  type API,
  type PageProps,
  type NodeId,
} from "./api";
import { Heading, Problem, Note, Wait, Reload } from "./common";
import {
  Outcome,
  decisions,
  evidence,
  lineResults,
  solutions,
  type CaseEvent,
} from "./CaseOutcome";

const statuses = {
  open: "Открыта",
  escalated: "У инженера",
  closed: "Закрыта",
  cancelled: "Отменена",
};
const arms = {
  standard: "Основной процесс",
  assisted: "Пилот с приложением",
  usual: "Обычная помощь",
};
export interface Ticket {
  id: string;
  reference: string;
  line: string;
  version: number;
  status: keyof typeof statuses;
  arm: keyof typeof arms;
  opened_at: string;
}
export interface Received {
  id: string;
  received: string;
  expires: string;
  summary: Report["summary"] & { symptom: Symptom };
}
interface Link {
  id: string;
  expires: string;
  code?: string;
}
interface Detail {
  case: Ticket;
  reports: Received[];
  events: CaseEvent[];
  grants: Link[];
  incidents: {
    id: string;
    node: NodeId;
    hour_utc: number;
    restored_at: string | null;
  }[];
}
function NewCase({
  api,
  connected,
  onCreate,
  cancel,
}: {
  api: API;
  connected: boolean;
  onCreate: (value: Ticket) => Promise<void>;
  cancel: () => void;
}) {
  const task = useTask();
  const [partner, setPartner] = useState(connected);
  return (
    <section className="panel new-case">
      <h2>Новое обращение</h2>
      <p>
        Используйте идентификаторы вашей организации. Не вводите имя, телефон
        или адрес абонента.
      </p>
      <form
        className="grid-form"
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          void task.run(async () => {
            const result = await api.post<Ticket>(
              partner ? "integration/import" : "cases",
              Object.fromEntries(form),
            );
            await onCreate(result);
          });
        }}
      >
        {connected && (
          <label className="check wide">
            <input
              type="checkbox"
              checked={partner}
              onChange={(event) => setPartner(event.target.checked)}
            />{" "}
            Получить данные из системы заявок
          </label>
        )}
        <label>
          Номер заявки
          <input
            autoFocus
            autoComplete="off"
            name="reference"
            required
            pattern={"[A-Za-z0-9_\\-]+"}
            maxLength={60}
            placeholder="Например, LAB-42"
          />
        </label>
        {!partner && (
          <label>
            Псевдоним линии
            <input
              name="line"
              required
              autoComplete="off"
              pattern={"[A-Za-z0-9_\\-]+"}
              maxLength={64}
              placeholder="Выдан провайдером"
            />
          </label>
        )}
        <div className="wide">
          <small>
            Допустимы латинские буквы, цифры, дефис и нижнее подчёркивание.
          </small>
          <Problem text={task.error} />
        </div>
        <div className="buttons wide">
          <button className="primary" disabled={task.busy}>
            {task.busy
              ? "Открываем…"
              : partner
                ? "Импортировать"
                : "Создать заявку"}
          </button>
          <button type="button" className="secondary" onClick={cancel}>
            Отмена
          </button>
        </div>
      </form>
    </section>
  );
}

function LinkBox({
  api,
  item,
  reload,
}: {
  api: API;
  item: Detail;
  reload: () => Promise<void>;
}) {
  const [value, setValue] = useState<Link>();
  const task = useTask();
  const [note, setNote] = useState("");
  if (item.case.arm === "usual")
    return (
      <Note>
        За линией закреплён обычный процесс помощи. Передача сводки в этой
        группе отключена.
      </Note>
    );
  return (
    <section className="panel issue">
      <div className="withbutton">
        <div>
          <h2>Привязка отчёта</h2>
          <p>Передайте абоненту одноразовый код в защищённом канале.</p>
        </div>
        <button
          className="primary"
          disabled={task.busy}
          onClick={() =>
            task.run(async () => {
              setNote("");
              setValue(
                await api.post<Link>("report-links", { case_id: item.case.id }),
              );
              await reload();
            })
          }
        >
          <KeyRound />
          Выдать код
        </button>
      </div>
      {item.grants.map((g) => (
        <div key={g.id} className="withbutton grant">
          <div>
            {value?.id === g.id ? (
              <>
                <output aria-label="Одноразовый код">{value.code}</output>
                <small>
                  Показывается один раз. Действует до {time(g.expires)}.
                </small>
              </>
            ) : (
              <small>Выдан ранее · действует до {time(g.expires)}</small>
            )}
          </div>
          <button
            className="secondary"
            disabled={task.busy}
            onClick={() =>
              task.run(async () => {
                await api.remove("report-links/" + g.id);
                setNote("Код отозван.");
                await reload();
              })
            }
          >
            Отозвать код
          </button>
        </div>
      ))}
      <Problem text={task.error} />
      {note && <Note>{note}</Note>}
    </section>
  );
}
function Findings({ reports }: { reports: Received[] }) {
  const [selected, setSelected] = useState("");
  const r = reports.find((x) => x.id === selected) ?? reports[0];
  if (!r)
    return (
      <section className="panel empty small">
        <ClipboardList />
        <h2>Доступных отчётов нет</h2>
        <p>
          Сводка появится после согласия абонента. Проверяем обновления каждые
          12 секунд.
        </p>
      </section>
    );
  const s = r.summary;
  const advice = s.refined ?? s.first;
  return (
    <>
      <section className="panel findings">
        <div className="withbutton">
          <h2>Наблюдения абонента</h2>
          <label>
            Отчёт
            <select
              value={r.id}
              onChange={(event) => setSelected(event.target.value)}
            >
              {reports.map((x) => (
                <option key={x.id} value={x.id}>
                  {time(x.received)} · {x.id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
        </div>
        <h3>
          {symptoms[s.symptom]} · {hour(s.hour_utc)}
        </h3>
        <small>
          Доступ до {time(r.expires)} · Интервалов {s.intervals.length} ·
          Отметок {s.intervals.reduce((sum, w) => sum + w.marks_ms.length, 0)}
        </small>
        <div className="hypothesis">
          <b>
            {advice.cause
              ? "Рабочая гипотеза"
              : "Недостаточно данных о причине"}
          </b>
          <p>{message[advice.evidence]}</p>
          <p className="next">
            <ArrowRight />
            {actions[advice.action]}
          </p>
          {s.refined && <p>Первая оценка · {message[s.first.evidence]}</p>}
          {s.rules && <small>Правила · {s.rules}</small>}
        </div>
      </section>
      <Details stats={s.intervals} />
    </>
  );
}

function Card({
  api,
  id,
  refresh,
}: {
  api: API;
  id: string;
  refresh: () => Promise<void>;
}) {
  const task = useResource<Detail>(api, "cases/" + id, 12000);
  const [notice, setNotice] = useState("");
  if (!task.data) return <Wait task={task} />;
  const item = task.data;
  const c = item.case;
  const open = c.status === "open" || c.status === "escalated";
  return (
    <article>
      <div className="withbutton card-header">
        <div>
          <div className="buttons">
            <h2>Заявка {c.reference}</h2>
            <span className="status">{statuses[c.status]}</span>
          </div>
          <small>
            Линия {c.line} · {arms[c.arm]} · Версия {c.version}
          </small>
        </div>
        <Reload task={task} label="Обновить заявку" />
      </div>
      {notice && <Note>{notice}</Note>}
      {item.incidents.map((i) => (
        <Note key={i.id}>
          {nodes[i.node]} · {hour(i.hour_utc)} ·{" "}
          {i.restored_at
            ? "Восстановление проверено"
            : "Зарегистрирован групповой инцидент"}
        </Note>
      ))}
      {open && <LinkBox api={api} item={item} reload={task.load} />}
      <Findings reports={item.reports} />
      {!!item.events.length && (
        <section className="panel chronology">
          <h2>Ход обращения</h2>
          {item.events.map((e) => (
            <div key={e.version} className="event">
              <time>{time(e.occurred_at)}</time>
              <div>
                <b>{decisions[e.decision]}</b>
                <p>
                  Линия · {lineResults[e.line_result]}. {evidence[e.evidence]}.
                </p>
                {e.decision === "close" && (
                  <p>
                    {solutions[e.resolution]}.{" "}
                    {e.customer_confirmed
                      ? "Абонент подтвердил улучшение."
                      : "Без подтверждения абонента."}{" "}
                    {e.verified
                      ? "Есть подтверждённый повтор."
                      : "Результат не подтверждён замерами."}
                  </p>
                )}
                {e.before_id && e.after_id && (
                  <small>
                    Квитанции {e.before_id.slice(0, 8)} →{" "}
                    {e.after_id.slice(0, 8)}
                  </small>
                )}
                <small>
                  {e.minutes} мин {e.visit ? "· Выезд" : ""}
                </small>
              </div>
            </div>
          ))}
        </section>
      )}
      {open && (
        <Outcome
          key={c.version}
          ticket={c}
          reports={item.reports}
          api={api}
          saved={async (message) => {
            setNotice(message);
            await Promise.all([refresh(), task.load()]);
            window.scrollTo(0, 0);
          }}
        />
      )}
    </article>
  );
}

export function Cases({ api, session }: PageProps) {
  const task = useResource<Ticket[]>(api, "cases");
  const [choice, choose] = useState("");
  const [filter, setFilter] = useState("");
  const [creating, setCreating] = useState(false);
  const rows = task.data ?? [];
  const active = choice || rows[0]?.id;
  const visible = rows.filter((x) =>
    [x.reference, x.line].some((s) =>
      s.toLowerCase().includes(filter.toLowerCase()),
    ),
  );
  return (
    <>
      <Heading
        name="Мои обращения"
        subtitle="Заявки и измерения, доступные вам в этой организации"
      >
        <Reload task={task} label="Обновить список" />
        <button className="primary" onClick={() => setCreating(true)}>
          <Plus />
          Новое обращение
        </button>
      </Heading>
      {!task.data ? (
        <Wait task={task} />
      ) : (
        <div className="cases">
          <aside className="panel case-list">
            <label className="search">
              <Search />
              <input
                type="search"
                aria-label="Поиск по заявкам"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="Номер или линия"
              />
            </label>
            <small>Последние заявки · {rows.length}</small>
            {visible.map((x) => (
              <button
                key={x.id}
                aria-current={x.id === active && !creating ? "page" : undefined}
                onClick={() => {
                  choose(x.id);
                  setCreating(false);
                }}
              >
                <b>{x.reference}</b>
                <small>{x.line}</small>
                <span>
                  {statuses[x.status]} · {time(x.opened_at)}
                </span>
              </button>
            ))}
            {!visible.length && (
              <p>{filter ? "Нет совпадений" : "Список пока пуст"}</p>
            )}
          </aside>
          {creating ? (
            <NewCase
              api={api}
              connected={session.integration}
              onCreate={async (record) => {
                setFilter("");
                choose(record.id);
                setCreating(false);
                await task.load();
              }}
              cancel={() => setCreating(false)}
            />
          ) : active ? (
            <Card key={active} id={active} refresh={task.load} api={api} />
          ) : (
            <section className="panel empty">
              <ShieldCheck className="hero-icon" />
              <h2>Создайте первое обращение</h2>
              <p>Понадобятся номер заявки и псевдоним линии.</p>
              <button className="secondary" onClick={() => setCreating(true)}>
                Начать
              </button>
            </section>
          )}
        </div>
      )}
    </>
  );
}
