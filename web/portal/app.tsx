import { useCallback, useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowRight, LockKeyhole, LogOut, ShieldCheck } from "lucide-react";
import { connect, roles, useTask, type Session } from "./api";
import { Enrollment, Organization, Passcode } from "./Enrollment";
import { Problem } from "./common";
import { Cases } from "./Cases";
import { Admin } from "./Admin";
import { Network } from "./Network";
import { Quality } from "./Quality";
import "../shared.css";
import { CompanyProvider, useCompany, Wordmark } from "../company";
import "./style.css";
import "./launch.css";
import "./rules.css";
import "./monthly.css";
import "./activity.css";
import "./money.css";

function Brand() {
  const { current } = useCompany();
  return (
    <div className="brand">
      <Wordmark profile={current?.profile} />
    </div>
  );
}

function Login({
  onLogin,
  notice,
}: {
  onLogin: (value: Session) => void;
  notice: string;
}) {
  const task = useTask();
  const { error, refresh } = useCompany();
  const [signup, setSignup] = useState(false);
  return (
    <main className="login">
      <section className="login-art">
        <Brand />
        <div>
          <div className="role-pill">
            <ShieldCheck />
            Кабинет поддержки
          </div>
          <h1>
            Что произошло
            <br />
            со связью?
          </h1>
          <p>
            Найдите момент сбоя в отчёте абонента. Проверьте возможные причины и
            сравните связь до и после исправления.
          </p>
          <svg className="waveform" viewBox="0 0 520 126" aria-hidden="true">
            {[18, 54, 90].map((y) => (
              <path
                key={y}
                d={"M0 " + y + " h520"}
                stroke="#315158"
                strokeDasharray="4 7"
              />
            ))}
            <path
              d="M1 88 L34 88 47 82 66 86 90 84 105 60 118 92 134 82 174 86 199 84 226 12 249 108 272 72 301 88 322 82 345 86 374 63 393 86 420 83 464 86 482 83 519 83"
              fill="none"
              stroke="var(--shine)"
              strokeWidth="3"
              strokeLinejoin="round"
            />
            <circle cx="226" cy="12" r="10" fill="#ffb267" opacity=".24" />
            <circle cx="226" cy="12" r="5" fill="#ffb267" />
          </svg>
        </div>
        <small>
          <LockKeyhole /> Доступ по роли в вашей организации
        </small>
      </section>
      <section className="login-panel">
        {signup ? (
          <Enrollment onLogin={onLogin} back={() => setSignup(false)} />
        ) : (
          <form
            className="login-form"
            onSubmit={(event) => {
              event.preventDefault();
              const data = new FormData(event.currentTarget);
              const login = String(data.get("login")).trim();
              const organization = String(data.get("organization")).trim();
              void task.run(async () => {
                const answer = await connect(undefined, () => {}).post<Session>(
                  "sessions",
                  {
                    organization,
                    login,
                    credential: String(data.get("credential")).trim(),
                    otp: data.get("otp") || null,
                  },
                );
                onLogin({ ...answer, login, organization });
              });
            }}
          >
            <h2>Вход в кабинет</h2>
            <p>Используйте данные, которые выдал администратор.</p>
            <Problem text={task.error || notice} />
            {error && (
              <Problem
                text="Профиль компании временно недоступен."
                retry={refresh}
              />
            )}
            <Organization />
            <label>
              Имя сотрудника
              <input
                name="login"
                autoComplete="username"
                required
                maxLength={40}
              />
            </label>
            <label>
              Ключ доступа
              <input
                name="credential"
                type="password"
                autoComplete="current-password"
                required
                maxLength={64}
              />
            </label>
            <Passcode required={false} />
            <button className="primary full" disabled={task.busy}>
              {task.busy ? "Проверяем…" : "Войти"}
              <ArrowRight />
            </button>
            <button
              type="button"
              className="back"
              onClick={() => setSignup(true)}
              disabled={task.busy}
            >
              Принять приглашение
            </button>
          </form>
        )}
      </section>
    </main>
  );
}

function App() {
  const { current } = useCompany();
  const demo =
    current?.site.organization === "lab" &&
    current.site.service.startsWith("http://");
  const [session, setSession] = useState<Session>();
  const [notice, setNotice] = useState("");
  const [exiting, setExiting] = useState(false);
  const expired = useCallback(() => {
    setSession(undefined);
    setNotice("Время сеанса истекло или доступ отозван. Войдите заново.");
  }, []);
  const api = useMemo(() => connect(session, expired), [session, expired]);
  useEffect(() => {
    if (!session) return;
    const timer = setTimeout(
      expired,
      Math.max(0, Date.parse(session.expires) - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [session, expired]);
  if (!session)
    return (
      <Login
        notice={notice}
        onLogin={(s) => {
          setNotice("");
          setSession(s);
        }}
      />
    );
  async function logout() {
    setExiting(true);
    try {
      await api.remove("sessions");
      setNotice("");
    } catch {
      setNotice(
        "Локальная сессия закрыта. Сервер не подтвердил выход. Попросите администратора отозвать сеансы.",
      );
    } finally {
      setSession(undefined);
      setExiting(false);
    }
  }
  const View = {
    agent: Cases,
    engineer: Network,
    supervisor: Quality,
    admin: Admin,
  }[session.role];
  return (
    <>
      <header className="portal-head">
        <div className="frame">
          <Brand />
          <span className="role-pill">
            {roles[session.role]}
            {demo && " · Учебный стенд"}
          </span>
          <div className="identity">
            <b>{session.login}</b>
            <small>{session.organization}</small>
          </div>
          <button onClick={logout} disabled={exiting}>
            <LogOut />
            Выйти
          </button>
        </div>
      </header>
      <main className="frame work">
        <View api={api} session={session} />
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <CompanyProvider title="Кабинет поддержки">
    <App />
  </CompanyProvider>,
);
