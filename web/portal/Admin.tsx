import { useState } from "react";
import {
  ChevronDown,
  LockKeyhole,
  Building2,
  SlidersHorizontal,
  Users,
} from "lucide-react";
import { Company } from "./Company";
import {
  useResource,
  useTask,
  roles,
  time,
  nodes,
  type API,
  type PageProps,
  type NodeId,
  type Role,
} from "./api";
import { Heading, Note, Problem, Reload, Wait } from "./common";

interface Policy {
  revision: number;
  grant_seconds: number;
  report_days: number;
  monthly_cap: number;
  line_minor: number;
  setup_minor: number;
  minute_minor: number;
  visit_minor: number;
  pilot: boolean;
  integration: boolean;
  nodes: NodeId[];
  allowed_clients: string[];
}
interface Employee {
  login: string;
  id: string;
  enabled: boolean;
  nodes: NodeId[];
  role: Role;
  revision: number;
}
interface Config {
  policy: Policy;
  configured: boolean;
  staff: Employee[];
}
interface Queue {
  enabled: boolean;
  pending: number;
  failed: number;
  oldest: string | null;
  latest: string | null;
  failures: { id: string; kind: string; failure: string; attempts: number }[];
}
const numeric = [
  ["grant_seconds", "Код действует, с", 30, 600],
  ["report_days", "Хранение отчёта, дней", 1, 14],
  ["monthly_cap", "Лимит линий за месяц", 0, 10000000],
  ["line_minor", "Тариф за линию", 0, 1000000000],
  ["setup_minor", "Подключение", 0, 1000000000],
  ["minute_minor", "Минута оператора", 0, 1000000000],
  ["visit_minor", "Стоимость выезда", 0, 1000000000],
] as const;
function NodeList({ selected }: { selected: NodeId[] }) {
  return (
    <fieldset className="wide">
      <legend>Доступные узлы для анализа</legend>
      <div className="buttons">
        {Object.entries(nodes).map(([v, name]) => (
          <label key={v} className="check">
            <input
              type="checkbox"
              value={v}
              name="nodes"
              defaultChecked={selected.includes(v as NodeId)}
            />
            {name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
function Settings({
  api,
  data,
  reload,
}: {
  api: API;
  data: Config;
  reload: (msg: string) => Promise<void>;
}) {
  const task = useTask();
  const value = data.policy;
  const [confirm, setConfirm] = useState(false);
  return (
    <form
      className="panel"
      onChange={() => setConfirm(false)}
      onSubmit={(event) => {
        event.preventDefault();
        if (!confirm) {
          setConfirm(true);
          return;
        }
        const form = new FormData(event.currentTarget);
        const amounts = Object.fromEntries(
          numeric.map(([k]) => [k, Number(form.get(k))]),
        );
        const policy = {
          ...amounts,
          revision: value.revision,
          nodes: form.getAll("nodes"),
          integration: form.has("integration"),
          pilot: form.has("pilot"),
          allowed_clients: String(form.get("versions"))
            .split(/[,\s]+/)
            .filter(Boolean),
        };
        void task.run(async () => {
          await api.put("settings", policy);
          await reload("Настройки организации сохранены.");
        });
      }}
    >
      <h2>Параметры организации</h2>
      <p>
        Все ставки указаны в минимальных денежных единицах договора. Тарифы и
        лимит фиксируются при первом обслуживании в месяце.
      </p>
      <div className="grid-form">
        {numeric.map(([key, label, min, max]) => (
          <label key={key}>
            {label}
            <input
              type="number"
              required
              name={key}
              min={min}
              max={max}
              defaultValue={value[key]}
            />
          </label>
        ))}
        <label>
          Версии клиента через запятую
          <input
            required
            name="versions"
            defaultValue={value.allowed_clients.join(", ")}
            maxLength={240}
          />
        </label>
        <NodeList selected={value.nodes} />
        <small className="wide">
          Список ограничивает видимость узлов инженерам. Сетевые адреса задаёт
          владелец сайта в конфигурации сервера.
        </small>
        <label className="check wide">
          <input name="pilot" type="checkbox" defaultChecked={value.pilot} />{" "}
          Закреплять вариант пилота за линией
        </label>
        <label className="check wide">
          <input
            name="integration"
            type="checkbox"
            disabled={!data.configured}
            defaultChecked={value.integration && data.configured}
          />{" "}
          Обмениваться событиями с системой заявок
        </label>
        {!data.configured && (
          <small className="wide">
            Сначала владелец сервера должен подключить разрешённый адрес системы
            заявок.
          </small>
        )}
        <div className="wide">
          <Problem text={task.error} />
          {confirm && (
            <p className="notice" role="alert">
              Сокращение срока хранения затронет и ранее принятые сводки.
              Проверьте перечень разрешённых версий.
            </p>
          )}
          <div className="buttons">
            <button disabled={task.busy} className="primary">
              {task.busy
                ? "Сохраняем…"
                : confirm
                  ? "Применить изменения"
                  : "Сохранить параметры"}
            </button>
            {confirm && (
              <button
                type="button"
                className="secondary"
                onClick={() => setConfirm(false)}
              >
                Вернуться
              </button>
            )}
          </div>
        </div>
      </div>
    </form>
  );
}

function StaffRow({
  record,
  people,
  api,
  reload,
}: {
  record: Employee;
  people: Employee[];
  api: API;
  reload: (msg: string) => Promise<void>;
}) {
  const task = useTask();
  return (
    <details className="staff-row">
      <summary>
        <b>{record.login}</b>
        <span>{record.enabled ? roles[record.role] : "Отключён"}</span>
        <ChevronDown />
      </summary>
      <form
        className="grid-form"
        onSubmit={(event) => {
          event.preventDefault();
          const f = new FormData(event.currentTarget);
          void task.run(async () => {
            const result = await api.put<{ reassigned: number }>(
              "staff/" + record.id,
              {
                role: f.get("role"),
                nodes: f.getAll("nodes"),
                enabled: f.has("enabled"),
                revision: record.revision,
                reassign_to: f.get("replacement") || null,
              },
            );
            await reload(
              "Сеансы сотрудника отозваны. Передано обращений · " +
                result.reassigned,
            );
          });
        }}
      >
        <label className="wide">
          Роль
          <select name="role" defaultValue={record.role}>
            {Object.entries(roles).map(([v, label]) => (
              <option key={v} value={v}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="check wide">
          <input
            type="checkbox"
            name="enabled"
            defaultChecked={record.enabled}
          />
          Вход разрешён
        </label>
        <NodeList selected={record.nodes} />
        <label className="wide">
          Передать открытые заявки
          <select name="replacement">
            <option value="">Не передавать</option>
            {people
              .filter(
                (x) => x.id !== record.id && x.role === "agent" && x.enabled,
              )
              .map((x) => (
                <option value={x.id} key={x.id}>
                  {x.login}
                </option>
              ))}
          </select>
        </label>
        <div className="wide">
          <Problem text={task.error} />
          <button className="secondary" disabled={task.busy}>
            Сохранить и отозвать сеансы
          </button>
        </div>
      </form>
    </details>
  );
}
function Integration({ api, revision }: { api: API; revision: number }) {
  const task = useResource<Queue>(api, "integration", 30000);
  const retry = useTask();
  if (!task.data) return <Wait task={task} />;
  const value = task.data;
  return (
    <section className="panel sync" key={revision}>
      <h2>Система заявок</h2>
      <p>
        {value.enabled ? "Обмен включён" : "Обмен отключён"} · Ожидают{" "}
        {value.pending} · Ошибок {value.failed}
      </p>
      {value.oldest && <small>Старейшее задание · {time(value.oldest)}</small>}
      {value.latest && (
        <small>Последнее подтверждение · {time(value.latest)}</small>
      )}
      {value.failures.map((x) => (
        <div key={x.id} className="recovery">
          <b>
            {x.id.slice(0, 8)} · {x.kind}
          </b>
          <small>
            {x.failure} · Попыток {x.attempts}
          </small>
          <button
            className="secondary"
            disabled={!value.enabled || retry.busy}
            onClick={() =>
              retry.run(async () => {
                await api.post("integration/" + x.id + "/retry");
                await task.load();
              })
            }
          >
            Повторить после исправления
          </button>
        </div>
      ))}
      <Problem text={retry.error} />
      <Reload task={task} label="Обновить очередь" />
    </section>
  );
}

export function Admin({ api, session }: PageProps) {
  const task = useResource<Config>(api, "settings");
  const [section, setSection] = useState<"company" | "people" | "settings">(
    "company",
  );
  const [notice, setNotice] = useState("");
  const data = task.data;
  const reload = async (msg: string) => {
    await task.load();
    setNotice(msg);
    window.scrollTo(0, 0);
  };
  return (
    <>
      <Heading
        name="Настройки компании"
        subtitle={"Организация " + session.organization}
      >
        {section !== "company" && (
          <Reload task={task} label="Обновить настройки" />
        )}
      </Heading>
      <div className="company-nav" role="group" aria-label="Раздел настроек">
        {(
          [
            ["company", "Профиль", Building2],
            ["people", "Команда", Users],
            ["settings", "Правила и тарифы", SlidersHorizontal],
          ] as const
        ).map(([id, title, Icon]) => (
          <button
            key={id}
            type="button"
            aria-pressed={section === id}
            onClick={() => {
              setNotice("");
              setSection(id);
            }}
          >
            <Icon />
            {title}
          </button>
        ))}
      </div>
      <div className="scope-row">
        <LockKeyhole /> Изменения разрешены до{" "}
        {session.stepped_until
          ? time(session.stepped_until)
          : "повторного входа"}
        . Затем войдите с новым кодом.
      </div>
      {notice && <Note>{notice}</Note>}
      <div hidden={section !== "company"}>
        <Company api={api} />
      </div>
      {data ? (
        <>
          <div hidden={section !== "settings"}>
            <div className="admin-grid">
              <Settings
                key={data.policy.revision}
                api={api}
                data={data}
                reload={reload}
              />
              <Integration
                key={data.policy.revision}
                api={api}
                revision={data.policy.revision}
              />
            </div>
          </div>
          <div hidden={section !== "people"}>
            <section className="panel">
              <h2>Сотрудники</h2>
              <p>После изменения прав потребуется новый вход.</p>
              {data.staff.map((x) =>
                x.id === session.user ? (
                  <p className="self" key={x.id}>
                    {x.login} · Ваша учётная запись
                  </p>
                ) : (
                  <StaffRow
                    key={x.id + x.revision}
                    record={x}
                    people={data.staff}
                    api={api}
                    reload={reload}
                  />
                ),
              )}
            </section>
          </div>
        </>
      ) : (
        <Wait task={task} />
      )}
    </>
  );
}
