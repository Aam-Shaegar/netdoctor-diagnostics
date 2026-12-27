import { useEffect, useState } from "react";
import { ShieldCheck, UserPlus } from "lucide-react";
import {
  nodes,
  roles,
  time,
  useResource,
  useTask,
  type API,
  type NodeId,
  type Role,
} from "./api";
import { SecureValue } from "./Enrollment";
import { Note, Problem, Wait } from "./common";

type Invitation = {
  id: string;
  login: string;
  role: Role;
  expires: string;
  claimed: boolean;
};
type Created = Omit<Invitation, "claimed"> & { code: string };
type Team = {
  policy: { revision: number; require_otp: boolean };
  invitations: Invitation[];
};

export function NodeList({ selected }: { selected: NodeId[] }) {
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

function InvitationForm({
  api,
  organization,
  reload,
  pending,
}: {
  api: API;
  organization: string;
  reload: () => Promise<void>;
  pending: Invitation[];
}) {
  const request = useTask();
  const [role, setRole] = useState<Role>("agent");
  const [created, setCreated] = useState<Created>();
  const [confirm, setConfirm] = useState(false);
  useEffect(() => {
    if (!created) return;
    if (!pending.some((item) => item.id === created.id && !item.claimed)) {
      setCreated(undefined);
      return;
    }
    const timer = setTimeout(
      () => setCreated(undefined),
      Math.min(180000, Math.max(0, Date.parse(created.expires) - Date.now())),
    );
    return () => clearTimeout(timer);
  }, [created, pending]);
  if (created)
    return (
      <div className="panel invite-created">
        <h2>Одноразовое приглашение</h2>
        <p>
          {organization} / {created.login} · {roles[created.role]}
        </p>
        <SecureValue title="код приглашения" value={created.code} />
        <p>
          Передайте код лично через защищённый канал. Он действует до{" "}
          {time(created.expires)}. После закрытия его нельзя посмотреть
          повторно.
        </p>
        <p>
          Сотрудник открывает {location.origin}/portal/, выбирает «Принять
          приглашение» и вводит код для организации {organization}.
        </p>
        <button
          className="secondary"
          type="button"
          onClick={() => setCreated(undefined)}
        >
          Скрыть код
        </button>
      </div>
    );
  return (
    <form
      className="panel"
      onChange={() => setConfirm(false)}
      onSubmit={(event) => {
        event.preventDefault();
        if (role === "admin" && !confirm) {
          setConfirm(true);
          return;
        }
        const data = new FormData(event.currentTarget);
        void request.run(async () => {
          const result = await api.post<Created>("invitations", {
            login: String(data.get("invite_login")).trim(),
            role,
            nodes: data.getAll("nodes"),
          });
          await reload();
          setCreated(result);
          setRole("agent");
          setConfirm(false);
        });
      }}
    >
      <h2>Пригласить сотрудника</h2>
      <p>Сотрудник сам получит ключ и настроит второй фактор.</p>
      <div className="grid-form">
        <label className="wide">
          Логин сотрудника
          <input
            name="invite_login"
            autoComplete="off"
            placeholder="operator_01"
            required
            pattern={"[a-z0-9_\\-]{2,40}"}
            minLength={2}
            maxLength={40}
          />
          <small>
            Строчные латинские буквы, цифры, дефис или подчёркивание.
          </small>
        </label>
        <label className="wide">
          Роль в команде
          <select
            name="invite_role"
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            {Object.entries(roles).map(([v, title]) => (
              <option key={v} value={v}>
                {title}
              </option>
            ))}
          </select>
        </label>
        {role === "engineer" && <NodeList selected={["alpha", "beta"]} />}
        <div className="wide">
          {confirm && (
            <p role="alert" className="notice">
              Администратор сможет менять доступ команды, тарифы и публичное
              оформление.
            </p>
          )}
          <Problem text={request.error} />
          <button className="primary full" disabled={request.busy}>
            <UserPlus />
            {confirm ? "Пригласить администратора" : "Создать приглашение"}
          </button>
        </div>
      </div>
    </form>
  );
}

export function TeamAccess({
  api,
  organization,
  visible,
  refresh,
}: {
  api: API;
  organization: string;
  visible: boolean;
  refresh: number;
}) {
  const task = useResource<Team>(api, "team");
  const [notice, setNotice] = useState("");
  const [confirm, setConfirm] = useState(false);
  const changes = useTask();
  const load = task.load;
  useEffect(() => {
    if (visible && refresh) {
      setConfirm(false);
      void load();
    }
  }, [visible, refresh, load]);
  if (!task.data) return <Wait task={task} />;
  const { policy, invitations } = task.data;
  return (
    <aside>
      {visible && (
        <InvitationForm
          api={api}
          organization={organization}
          reload={load}
          pending={invitations}
        />
      )}
      {notice && <Note>{notice}</Note>}
      <Problem text={changes.error} />
      {invitations.length > 0 && (
        <section className="panel pending-team">
          <h2>Ожидают входа</h2>
          {invitations.map((invite) => (
            <div key={invite.id}>
              <div>
                <b>{invite.login}</b> · {roles[invite.role]}
                <small>
                  {invite.claimed ? "Настраивает вход" : "Код выдан"} · до{" "}
                  {time(invite.expires)}
                </small>
              </div>
              <button
                className="danger"
                disabled={changes.busy}
                onClick={() =>
                  changes.run(async () => {
                    await api.remove("invitations/" + invite.id);
                    setNotice("Приглашение отозвано.");
                    await task.load();
                  })
                }
              >
                Отозвать
              </button>
            </div>
          ))}
        </section>
      )}
      <section className="panel team-security">
        <h2>
          <ShieldCheck /> Второй фактор
        </h2>
        <p>
          {policy.require_otp
            ? "Код обязателен для всей команды."
            : "Код обязателен для руководителей и администраторов."}
        </p>
        {confirm && (
          <p className="notice" role="alert">
            {policy.require_otp
              ? "Операторы и инженеры смогут входить только по ключу, без кода."
              : "При входе операторам и инженерам потребуется второй фактор. Их активные сеансы завершатся. Убедитесь, что все настроили приложение."}
          </p>
        )}
        <div className="buttons">
          <button
            className="secondary"
            disabled={changes.busy}
            onClick={() => {
              if (!confirm) {
                setConfirm(true);
                return;
              }
              void changes.run(async () => {
                await api.put("team", {
                  revision: policy.revision,
                  require_otp: !policy.require_otp,
                });
                setNotice("Требования ко входу изменены.");
                setConfirm(false);
                await task.load();
              });
            }}
          >
            {confirm
              ? "Применить правило"
              : policy.require_otp
                ? "Снять требование для операторов и инженеров"
                : "Обязать всех вводить код"}
          </button>
          {confirm && (
            <button type="button" onClick={() => setConfirm(false)}>
              Отмена
            </button>
          )}
        </div>
      </section>
    </aside>
  );
}
