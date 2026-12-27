import { useEffect, useMemo, useRef, useState } from "react";
import qrcode from "qrcode-generator";
import {
  ArrowLeft,
  ArrowRight,
  Check,
  Copy,
  Eye,
  EyeOff,
  KeyRound,
  LockKeyhole,
} from "lucide-react";
import { useCompany } from "../company";
import {
  connect,
  roles,
  time,
  useTask,
  type API,
  type Session,
  type Role,
} from "./api";
import { Problem } from "./common";

type Entry = {
  organization: string;
  login: string;
  credential: string;
  factor: string;
  role: Role;
  expires: string;
};

export function SecureValue({
  value,
  title,
}: {
  value: string;
  title: string;
}) {
  const [shown, show] = useState(false);
  const [state, setState] = useState<"copied" | "manual">();
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const clear = () => {
      show(false);
      setState(undefined);
    };
    document.addEventListener("visibilitychange", clear);
    const timer = setTimeout(clear, 30000);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", clear);
    };
  }, [value, shown, state]);
  return (
    <div className="secure-value">
      <div>
        <input
          ref={field}
          aria-label={title}
          readOnly
          type={shown ? "text" : "password"}
          spellCheck={false}
          autoComplete="off"
          value={value}
        />
        <button
          type="button"
          aria-label={(shown ? "Скрыть" : "Показать") + " " + title}
          onClick={() => show(!shown)}
        >
          {shown ? <EyeOff /> : <Eye />}
        </button>
        <button
          type="button"
          aria-label={"Скопировать " + title}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(value);
              setState("copied");
            } catch {
              show(true);
              setState("manual");
              requestAnimationFrame(() => field.current?.select());
            }
          }}
        >
          {state === "copied" ? <Check /> : <Copy />}
        </button>
      </div>
      {state && (
        <small role="status">
          {state === "copied"
            ? "Скопировано. Очистите буфер обмена после вставки."
            : "Выделено для копирования вручную."}
        </small>
      )}
    </div>
  );
}

function Authenticator({ entry }: { entry: Entry }) {
  const [open, setOpen] = useState(false);
  const code = useMemo(() => {
    const issuer = encodeURIComponent("NetDoctor " + entry.organization);
    const account = encodeURIComponent(entry.login);
    const qr = qrcode(0, "M");
    qr.addData(
      "otpauth://totp/" +
        issuer +
        ":" +
        account +
        "?secret=" +
        entry.factor +
        "&issuer=" +
        issuer,
    );
    qr.make();
    const length = qr.getModuleCount();
    let path = "";
    for (let row = 0; row < length; row++)
      for (let col = 0; col < length; col++)
        if (qr.isDark(row, col)) path += "M" + col + " " + row + "h1v1h-1z";
    return { path, size: length + 8 };
  }, [entry]);
  return (
    <>
      <div className="pair-qr">
        <svg
          role="img"
          aria-label="QR-код для приложения-аутентификатора"
          viewBox={"-4 -4 " + code.size + " " + code.size}
          shapeRendering="crispEdges"
        >
          <rect
            x="-4"
            y="-4"
            width={code.size}
            height={code.size}
            fill="white"
          />
          <path d={code.path} fill="black" />
        </svg>
        <div>
          <b>2. Добавьте второй фактор</b>
          <small>
            Откройте приложение-аутентификатор на телефоне и отсканируйте
            QR-код.
          </small>
          <button
            type="button"
            aria-expanded={open}
            className="icon-action"
            onClick={() => setOpen(!open)}
          >
            {open ? "Скрыть секрет" : "Ввести секрет вручную"}
          </button>
        </div>
      </div>
      {open && (
        <div>
          <small>
            Выберите TOTP, 6 цифр, период 30 секунд. Имя записи —{" "}
            {entry.organization} / {entry.login}.
          </small>
          <SecureValue value={entry.factor} title="секрет второго фактора" />
        </div>
      )}
    </>
  );
}

export function Organization() {
  const { current } = useCompany();
  return (
    <label>
      Организация
      <input
        name="organization"
        key={current?.site.organization}
        defaultValue={current?.site.organization}
        readOnly={Boolean(current)}
        autoComplete="organization"
        pattern={"[a-z0-9_\\-]{2,40}"}
        required
        maxLength={40}
      />
    </label>
  );
}

export function Passcode({ required = true }: { required?: boolean }) {
  return (
    <label>
      Код второго фактора
      <input
        name="otp"
        type="password"
        pattern="[0-9]{6}"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        required={required}
      />
      {!required && (
        <small>
          Обязателен для руководителя и администратора. Компания может включить
          его для всех.
        </small>
      )}
    </label>
  );
}

export function Enrollment({
  onLogin,
  back,
}: {
  onLogin: (value: Session) => void;
  back: () => void;
}) {
  const task = useTask();
  const [entry, setEntry] = useState<Entry>();
  const [expired, setExpired] = useState(false);
  useEffect(() => {
    if (!entry) return;
    const timer = setTimeout(
      () => {
        setEntry(undefined);
        setExpired(true);
      },
      Math.max(0, Date.parse(entry.expires) - Date.now()),
    );
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("beforeunload", warn);
    };
  }, [entry]);
  return (
    <form
      className="login-form enrollment"
      key={entry ? "confirm" : "claim"}
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        void task.run(async () => {
          const api = connect(undefined, () => {});
          if (!entry) {
            const result = await api.post<Entry>("enrollments/begin", {
              organization: String(form.get("organization")).trim(),
              code: String(form.get("code")).trim(),
            });
            setExpired(false);
            setEntry(result);
            return;
          }
          const result = await api.post<Session>("enrollments/activate", {
            organization: entry.organization,
            credential: entry.credential,
            otp: form.get("otp"),
          });
          onLogin({
            ...result,
            login: entry.login,
            organization: entry.organization,
          });
        });
      }}
    >
      <h2>{entry ? "Настройка входа" : "Вход по приглашению"}</h2>
      <p>
        {entry
          ? roles[entry.role] + " · " + entry.organization + " / " + entry.login
          : "Используйте одноразовый код, полученный у администратора вашей компании."}
      </p>
      <Problem
        text={
          task.error ||
          (expired ? "Срок настройки истёк. Запросите новое приглашение." : "")
        }
      />
      {entry ? (
        <>
          <div>
            <b>1. Сохраните ключ доступа</b>
            <small>
              Поместите его в менеджер паролей. После входа ключ больше не
              показывается.
            </small>
            <SecureValue title="ключ доступа" value={entry.credential} />
          </div>
          <Authenticator entry={entry} />
          <Passcode />
          <label className="check">
            <input name="saved" type="checkbox" required />
            Ключ сохранён, второй фактор настроен
          </label>
          <small>
            Завершите вход до {time(entry.expires)}. При отмене потребуется
            новое приглашение.
          </small>
        </>
      ) : (
        <>
          <Organization />
          <label>
            Код приглашения
            <input
              type="password"
              name="code"
              autoComplete="off"
              minLength={43}
              maxLength={64}
              required
            />
          </label>
        </>
      )}
      <button className="primary full" disabled={task.busy}>
        {task.busy
          ? "Проверяем…"
          : entry
            ? "Активировать и войти"
            : "Получить ключ"}
        <ArrowRight />
      </button>
      <button
        type="button"
        disabled={task.busy}
        className="back"
        onClick={back}
      >
        <ArrowLeft />
        {entry ? "Отменить настройку" : "Вернуться ко входу"}
      </button>
    </form>
  );
}

export function Reconfirm({
  api,
  initial,
}: {
  api: API;
  initial: string | null;
}) {
  const [until, setUntil] = useState(initial || "");
  const [prompt, setPrompt] = useState(false);
  const [expired, setExpired] = useState(
    !initial || Date.parse(initial) <= Date.now(),
  );
  const task = useTask();
  useEffect(() => {
    if (!until) return;
    setExpired(Date.parse(until) <= Date.now());
    const timer = setTimeout(
      () => setExpired(true),
      Math.max(0, Date.parse(until) - Date.now()),
    );
    return () => clearTimeout(timer);
  }, [until]);
  if (!prompt && !expired)
    return (
      <div className="scope-row">
        <LockKeyhole />
        <span>Изменения разрешены до {time(until)}</span>
        <button type="button" onClick={() => setPrompt(true)}>
          Продлить доступ
        </button>
      </div>
    );
  return (
    <form
      className="scope-row step-confirm"
      onSubmit={(e) => {
        e.preventDefault();
        const values = new FormData(e.currentTarget);
        void task.run(async () => {
          const result = await api.post<{ stepped_until: string }>(
            "sessions/confirm",
            { otp: values.get("otp") },
          );
          setUntil(result.stepped_until);
          setExpired(false);
          setPrompt(false);
        });
      }}
    >
      <div>
        <b>
          <KeyRound />
          Подтвердите изменения
        </b>
        <small>
          Введите новый код из приложения. Черновики сохранятся на экране.
        </small>
      </div>
      <Passcode />
      <button className="primary" disabled={task.busy}>
        Подтвердить
      </button>
      {!expired && (
        <button
          type="button"
          disabled={task.busy}
          onClick={() => setPrompt(false)}
        >
          Отмена
        </button>
      )}
      <Problem text={task.error} />
    </form>
  );
}
