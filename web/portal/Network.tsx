import { useState } from "react";
import { RadioTower, ShieldCheck } from "lucide-react";
import {
  type PageProps,
  type NodeId,
  hour,
  time,
  nodes,
  useResource,
  useTask,
} from "./api";
import { Heading, Note, Problem, Reload, Wait } from "./common";

interface Cluster {
  node: NodeId;
  hour_utc: number;
  lines: number;
  impaired: number;
  unknown: number;
  instrument: number;
}
interface Incident {
  id: string;
  node: NodeId;
  hour_utc: number;
  affected: number;
  recovered: number;
  version: number;
  restored_at: string | null;
  opened_at: string;
}
interface Scope {
  nodes: NodeId[];
  threshold: number;
  clusters: Cluster[];
  incidents: Incident[];
}
export function Network({ api }: PageProps) {
  const task = useResource<Scope>(api, "incidents", 30000);
  const action = useTask();
  const [notice, setNotice] = useState("");
  const data = task.data;
  if (!data) return <Wait task={task} />;
  function send(path: string, body: unknown, success: string) {
    setNotice("");
    void action.run(async () => {
      await api.post(path, body);
      setNotice(success);
      await task.load();
    });
  }
  return (
    <>
      <Heading
        name="Сетевые инциденты"
        subtitle="Сводки по разрешённым узлам вашей организации"
      >
        <Reload task={task} />
      </Heading>
      <div className="scope-row">
        <RadioTower />
        <b>
          {data.nodes.map((n) => nodes[n]).join(" и ") || "Нет доступных узлов"}
        </b>{" "}
        · От {data.threshold} разных линий за час UTC
      </div>
      <Problem text={action.error} />
      {notice && <Note>{notice}</Note>}
      <section className="panel">
        <h2>Совпадения по времени</h2>
        <p>
          Проверьте состояние оборудования у провайдера перед объединением
          заявок. Сбой измерителя учитывается отдельно.
        </p>
        {!data.clusters.length ? (
          <div className="empty small">
            Нет групп с достаточным числом наблюдений.
          </div>
        ) : (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  {[
                    "Час эпизода",
                    "Узел",
                    "Линии",
                    "Ухудшение",
                    "Сбой прибора",
                    "Неясно",
                    "Действие",
                  ].map((x) => (
                    <th key={x}>{x}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.clusters.map((r) => (
                  <tr key={r.hour_utc + r.node}>
                    <td>{hour(r.hour_utc)}</td>
                    <td>{nodes[r.node]}</td>
                    <td>{r.lines}</td>
                    <td>
                      <b>{r.impaired}</b>
                    </td>
                    <td>{r.instrument}</td>
                    <td>{r.unknown}</td>
                    <td>
                      {r.impaired >= data.threshold ? (
                        <button
                          className="secondary"
                          disabled={action.busy}
                          onClick={() =>
                            send(
                              "incidents",
                              { node: r.node, hour_utc: r.hour_utc },
                              "Инцидент связан с затронутыми обращениями.",
                            )
                          }
                        >
                          Связать обращения
                        </button>
                      ) : (
                        "Нужны данные"
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <section className="panel">
        <h2>Проверка восстановления</h2>
        <p>
          Проверяем последний замер на каждой затронутой линии после регистрации
          инцидента.
        </p>
        {!data.incidents.length ? (
          <div className="empty small">
            Зарегистрированных инцидентов пока нет.
          </div>
        ) : (
          data.incidents.map((i) => (
            <div key={i.id} className="withbutton recovery">
              <div>
                <h3>
                  {nodes[i.node]} · {hour(i.hour_utc)}
                </h3>
                <small>
                  Открыт {time(i.opened_at)} · Восстановление по замерам{" "}
                  {i.recovered} из {i.affected}
                </small>
              </div>
              {i.restored_at ? (
                <span className="status">
                  <ShieldCheck />
                  Восстановлено {time(i.restored_at)}
                </span>
              ) : i.recovered === i.affected &&
                i.recovered >= data.threshold ? (
                <button
                  disabled={action.busy}
                  className="primary"
                  onClick={() =>
                    send(
                      "incidents/" + i.id + "/restore",
                      { version: i.version },
                      "Восстановление подтверждено повторными измерениями.",
                    )
                  }
                >
                  Подтвердить восстановление
                </button>
              ) : (
                <b>Ждём повторных замеров</b>
              )}
            </div>
          ))
        )}
      </section>
    </>
  );
}
