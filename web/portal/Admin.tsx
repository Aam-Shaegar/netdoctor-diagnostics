import { useState } from "react";
import { Templates } from "./Templates";
import { Activity } from "./Activity";
import { Launch, type Section } from "./Launch";
import {
  ListChecks,
  History,
  ChevronDown,
  Building2,
  SlidersHorizontal,
  Users,
} from "lucide-react";
import { Reconfirm } from "./Enrollment";
import { NodeList, TeamAccess } from "./Team";
import { Company } from "./Company";
import { useCompany } from "../company";
import {
  useResource,
  useTask,
  roles,
  time,
  type API,
  type PageProps,
  type NodeId,
  type Role,
} from "./api";
import { Heading, Note, Problem, Reload, Wait } from "./common";

import { Settings } from "./Rules";
import type { Policy } from "./policy";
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
function Integration({ api }: { api: API }) {
  const task = useResource<Queue>(api, "integration", 30000);
  const retry = useTask();
  if (!task.data) return <Wait task={task} />;
  const value = task.data;
  return (
    <section className="panel sync">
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
  const company = useCompany();
  const [section, setSection] = useState<Section>("launch");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [applied, setApplied] = useState(0);
  const data = task.data;
  const reload = async (msg: string) => {
    await task.load();
    setRefresh((n) => n + 1);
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
          <Reload
            task={{
              busy: task.busy,
              load: () => {
                company.refresh();
                setRefresh((n) => n + 1);
                void task.load();
              },
            }}
            label="Обновить настройки"
          />
        )}
      </Heading>
      <div className="company-nav" role="group" aria-label="Раздел настроек">
        {(
          [
            ["launch", "Запуск", ListChecks],
            ["company", "Профиль", Building2],
            ["people", "Команда", Users],
            ["settings", "Правила и тарифы", SlidersHorizontal],
            ["activity", "Журнал", History],
          ] as const
        ).map(([id, title, Icon]) => (
          <button
            key={id}
            type="button"
            aria-pressed={
              section === id || (section === "template" && id === "launch")
            }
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
      <Reconfirm api={api} initial={session.stepped_until} />
      {notice && <Note>{notice}</Note>}
      {section === "launch" && (
        <Launch key={refresh} api={api} go={setSection} />
      )}
      {section === "template" && (
        <Templates
          key={refresh}
          api={api}
          back={() => setSection("launch")}
          done={async () => {
            company.refresh();
            setApplied((n) => n + 1);
            setSection("launch");
            await reload("Шаблон применён. Профиль и условия сохранены.");
          }}
        />
      )}
      <div hidden={section !== "company"}>
        <Company key={applied} api={api} />
      </div>
      {data ? (
        <>
          {section === "activity" && (
            <Activity key={refresh} api={api} people={data.staff} />
          )}
          <div hidden={section !== "settings"}>
            <Settings
              key={applied + "-" + data.policy.revision}
              api={api}
              value={data.policy}
              configured={data.configured}
              reload={reload}
            >
              <Integration key={"sync-" + data.policy.revision} api={api} />
            </Settings>
          </div>
          <div hidden={section !== "people"}>
            <div className="admin-grid team-grid">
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
              <TeamAccess
                api={api}
                organization={session.organization}
                visible={section === "people"}
                refresh={refresh}
              />
            </div>
          </div>
        </>
      ) : (
        <Wait task={task} />
      )}
    </>
  );
}
