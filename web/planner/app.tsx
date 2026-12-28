import { useLayoutEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Check,
  CircleCheck,
  Download,
  FileUp,
  FileCheck2,
  LockKeyhole,
  Printer,
  RotateCcw,
  Server,
  Sparkles,
} from "lucide-react";
import "../shared.css";
import "./style.css";
import {
  defaults,
  normalize,
  plan,
  problems,
  readKit,
  readPlan,
  type Config,
  type Field,
  type Previous,
  type Values,
} from "./spec";
import { Diagram, Summary } from "./Summary";

const start: Config = { form: defaults, offline: true, mode: "staging" };
const example: Values = {
  ...defaults,
  organization: "north",
  service: "care.example.org",
  alpha: "a.example.org",
  beta: "b.example.org",
  host: "db.example.org",
  east: "2001:db8::1",
  west: "2001:db8::2",
};
const labels = ["Установка", "Адреса", "База данных", "Проверка"];
const fields: (Field | "bundle")[][] = [
  ["organization", "administrator", "application", "point", "bundle"],
  ["service", "alpha", "beta", "east", "west"],
  ["host", "port", "name", "owner", "api", "worker", "uid", "gid"],
  [],
];
function download(config: Config) {
  const file = new Blob([JSON.stringify(plan(config), null, 2) + "\n"], {
    type: "application/json",
  });
  const url = URL.createObjectURL(file);
  const a = document.createElement("a");
  a.download = "plan.json";
  a.href = url;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function Planner() {
  const [step, setStep] = useState(0);
  const [config, update] = useState<Config>(start);
  const [previous, setPrevious] = useState<Previous>();
  const [attempted, attempt] = useState(false);
  const [message, setMessage] = useState("");
  const [fault, setFault] = useState("");
  const [reading, read] = useState(false);
  const [saved, save] = useState(false);
  const [verified, approve] = useState(false);
  const upload = useRef<HTMLInputElement>(null);
  const spec = useRef<HTMLInputElement>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const [focus, requestFocus] = useState<{ id?: string }>();
  useLayoutEffect(() => {
    if (!focus) return;
    if (focus.id) {
      document.getElementById(focus.id)?.focus();
    } else {
      title.current?.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }, [focus]);
  const { form, kit, mode, offline } = config;
  const issues = problems(config);
  const invalid = fields.map((group) => group.some((key) => !!issues[key]));
  const first = invalid.findIndex(Boolean);
  const isProduction = mode === "production";

  function change(next: Partial<Config>) {
    update({ ...config, ...next });
    setMessage("");
    setFault("");
    save(false);
    approve(false);
  }
  function move(next: number) {
    setStep(next);
    attempt(false);
    setMessage("");
    setFault("");
    save(false);
    requestFocus({});
  }
  function jump(index: number) {
    if (index > step && first >= 0 && first < index) {
      const bad = fields[first].find((key) => issues[key]);
      if (step !== first) move(first);
      attempt(true);
      requestFocus({ id: "p-" + bad });
      return;
    }
    move(index);
  }
  function reset() {
    if (
      !window.confirm(
        "Очистить поля и выбранную опись? Скачанные файлы останутся на компьютере.",
      )
    )
      return;
    setPrevious(undefined);
    update(start);
    approve(false);
    move(0);
  }
  async function take(file: File | undefined, kind: "kit" | "plan") {
    if (!file || reading) return;
    read(true);
    setFault("");
    setMessage("");
    approve(false);
    save(false);
    try {
      if (kind === "kit") {
        const value = await readKit(file);
        update({ ...config, kit: value, offline: true });
      } else {
        const opened = await readPlan(file);
        if (
          (config !== start || previous) &&
          !window.confirm(
            "Заменить текущий черновик параметрами из выбранного файла?",
          )
        )
          return;
        update(opened.config);
        setPrevious(opened);
        move(0);
        setMessage(
          opened.config.offline
            ? "План открыт. Выберите опись серверов, чтобы сверить версию поставки."
            : "План открыт. Проверьте адреса и версии образов.",
        );
      }
    } catch {
      if (kind === "kit") update({ ...config, kit: undefined });
      setFault(
        kind === "kit"
          ? "Не удалось прочитать опись. Выберите настоящий servers.json из серверного комплекта и проверьте его целостность."
          : "Не удалось открыть план. Нужен plan.json из мастера, без лишних полей и ключей.",
      );
    } finally {
      read(false);
    }
  }
  function field(key: Field, label: string, exampleText = "", numeric = false) {
    const reason = attempted ? issues[key] : undefined;
    const id = "p-" + key;
    return (
      <label className="p-field" key={key}>
        {label}
        <input
          id={id}
          name={key}
          value={form[key]}
          placeholder={exampleText}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          inputMode={numeric ? "numeric" : undefined}
          spellCheck={false}
          aria-invalid={!!reason}
          aria-describedby={reason ? id + "-error" : undefined}
          onChange={(event) =>
            change({ form: { ...form, [key]: event.target.value } })
          }
          onBlur={() => {
            if (
              ["service", "alpha", "beta"].includes(key) &&
              form[key] !== normalize(form[key])
            )
              change({ form: { ...form, [key]: normalize(form[key]) } });
          }}
        />
        {reason && <small id={id + "-error"}>{reason}</small>}
      </label>
    );
  }
  return (
    <>
      <header className="plan-head">
        <div className="frame">
          <div className="product">
            <Activity />
            NetDoctor<span>Инструменты установки</span>
          </div>
          <div className="air">
            <LockKeyhole />
            Без сети
          </div>
        </div>
      </header>
      <main className="frame">
        <div className="title">
          <div>
            <h1 ref={title} tabIndex={-1}>
              План установки
            </h1>
            <p>
              Подготовьте файл для инженера компании. Пароли и ключи остаются в
              вашем хранилище.
            </p>
          </div>
          <div className="buttons">
            <input
              type="file"
              hidden
              ref={upload}
              id="upload-plan"
              accept=".json,application/json"
              onChange={(event) => {
                void take(event.target.files?.[0], "plan");
                event.target.value = "";
              }}
            />
            <button
              className="secondary"
              disabled={reading}
              onClick={() => upload.current?.click()}
            >
              <FileUp />
              Открыть план
            </button>
            <button
              className="secondary clear"
              title="Очистить форму"
              aria-label="Очистить форму"
              disabled={reading}
              onClick={reset}
            >
              <RotateCcw />
            </button>
          </div>
        </div>
        <div className="workbench">
          <section className="plan-panel">
            <nav aria-label="Этапы установки">
              {labels.map((label, i) => (
                <button
                  key={label}
                  aria-label={label}
                  aria-current={step === i ? "step" : undefined}
                  disabled={reading}
                  onClick={() => jump(i)}
                >
                  <span>{i < step && !invalid[i] ? <Check /> : i + 1}</span>
                  {label}
                </button>
              ))}
            </nav>
            <fieldset disabled={reading}>
              {fault && (
                <div role="alert" className="alert-plan">
                  {fault}
                </div>
              )}
              {message && (
                <div role="status" className="plan-hint">
                  <FileCheck2 />
                  {message}
                </div>
              )}
              {step === 0 && (
                <>
                  <div className="section-title">
                    <h2>Компания и среда</h2>
                    {!previous && (
                      <button
                        className="example"
                        onClick={() => {
                          if (
                            config.form === defaults ||
                            window.confirm(
                              "Заменить поля тестовыми адресами и переключить среду на стенд?",
                            )
                          ) {
                            change({
                              form: example,
                              mode: "staging",
                              offline: true,
                            });
                            attempt(false);
                          }
                        }}
                      >
                        <Sparkles />
                        Заполнить пример
                      </button>
                    )}
                  </div>
                  <p>
                    Код компании отделяет её данные в кабинете. При первом входе
                    администратор настроит оформление и команду.
                  </p>
                  <div className="columns">
                    {field("organization", "Код компании", "north")}
                    {field("administrator", "Логин администратора", "owner")}
                  </div>
                  <h3>Среда</h3>
                  <div className="choices" role="group" aria-label="Среда">
                    <button
                      aria-pressed={!isProduction}
                      onClick={() => change({ mode: "staging" })}
                    >
                      Тестовый стенд
                    </button>
                    <button
                      aria-pressed={isProduction}
                      onClick={() => change({ mode: "production" })}
                    >
                      Рабочая среда
                    </button>
                  </div>
                  {isProduction && (
                    <div className="alert-plan">
                      Используйте выделенную рабочую базу и сертификаты
                      компании. Не переносите в неё данные стенда.
                    </div>
                  )}
                  <h3>Источник образов</h3>
                  <div
                    className="choices"
                    role="group"
                    aria-label="Источник образов"
                  >
                    <button
                      aria-pressed={offline}
                      onClick={() => change({ offline: true })}
                    >
                      Из комплекта
                    </button>
                    <button
                      aria-pressed={!offline}
                      onClick={() => change({ offline: false })}
                    >
                      Реестр компании
                    </button>
                  </div>
                  {offline ? (
                    <>
                      <input
                        type="file"
                        id="upload-kit"
                        ref={spec}
                        hidden
                        accept=".json,application/json"
                        onChange={(event) => {
                          void take(event.target.files?.[0], "kit");
                          event.target.value = "";
                        }}
                      />
                      <div className="pick-kit">
                        {kit ? <FileCheck2 /> : <Server />}
                        <div>
                          <b>
                            {kit
                              ? "Linux · " + kit.architecture.toUpperCase()
                              : "Серверный комплект"}
                          </b>
                          <small>
                            {kit
                              ? "Проверена структура описи"
                              : "Откройте опись из папки с образами."}
                          </small>
                        </div>
                        <button
                          id="p-bundle"
                          className="secondary"
                          onClick={() => spec.current?.click()}
                        >
                          {kit ? "Сменить опись" : "Открыть servers.json"}
                        </button>
                      </div>
                      {kit && (
                        <p className="checksum">
                          Сверьте SHA-256 описи с данными поставщика.
                          <code>{kit.fingerprint}</code>
                        </p>
                      )}
                      {attempted && issues.bundle && (
                        <small className="bundle-fault" role="alert">
                          {issues.bundle}
                        </small>
                      )}
                    </>
                  ) : (
                    <div className="columns full-width">
                      {field(
                        "application",
                        "Образ кабинета с SHA-256",
                        "registry.example.org/cabinet@sha256:…",
                      )}
                      {field(
                        "point",
                        "Образ контрольной точки с SHA-256",
                        "registry.example.org/point@sha256:…",
                      )}
                    </div>
                  )}
                </>
              )}
              {step === 1 && (
                <>
                  <h2>Сайты и наблюдатели</h2>
                  <p>
                    На трёх отдельных серверах установите HTTPS на порту 443.
                    Введите полные домены. Поддомены одной зоны допустимы.
                  </p>
                  <div className="columns">
                    <div className="spread">
                      {field("service", "Кабинет и API", "care.example.org")}
                    </div>
                    {field("alpha", "Контрольная точка A", "a.example.org")}
                    {field("beta", "Контрольная точка B", "b.example.org")}
                  </div>
                  <h3>Выходные адреса</h3>
                  <p>
                    Два независимых наблюдателя проверяют точки с разных
                    площадок. Укажите адреса после сетевого преобразования.
                  </p>
                  <div className="columns">
                    {field("east", "Восток · IP наблюдателя", "IPv4 или IPv6")}
                    {field("west", "Запад · IP наблюдателя", "IPv4 или IPv6")}
                  </div>
                  <div className="plan-hint">
                    <LockKeyhole />
                    Форма проверяет формат адресов без обращения к этим узлам.
                  </div>
                </>
              )}
              {step === 2 && (
                <>
                  <h2>База данных и роли</h2>
                  <p>
                    Для новой установки нужна пустая выделенная база PostgreSQL
                    и три разные роли. Владелец базы управляет схемой и создаёт
                    служебные роли.
                  </p>
                  <div className="columns">
                    <div className="spread">
                      {field("host", "Домен PostgreSQL", "db.example.org")}
                    </div>
                    {field("port", "Порт", "5432", true)}
                    {field("name", "Имя базы")}
                    {field("owner", "Владелец базы")}
                    {field("api", "Роль API")}
                    {field("worker", "Роль обработчика")}
                  </div>
                  <h3>Пользователь процессов Linux</h3>
                  <div className="columns">
                    {field("uid", "UID", "10001", true)}
                    {field("gid", "GID", "10001", true)}
                  </div>
                </>
              )}
              {step === 3 && (
                <>
                  <Summary config={config} previous={previous} />
                  {isProduction && (
                    <label className="p-approve">
                      <input
                        type="checkbox"
                        checked={verified}
                        onChange={(e) => approve(e.target.checked)}
                      />
                      Я проверил компанию, площадки и рабочую базу данных.
                    </label>
                  )}
                  {saved && (
                    <div className="plan-hint" role="status">
                      <CircleCheck />
                      План подготовлен. Уберите лишнюю копию из папки загрузок
                      после переноса.
                    </div>
                  )}
                </>
              )}
            </fieldset>
            <footer>
              <button
                className="p-back"
                disabled={reading || step === 0}
                onClick={() => move(step - 1)}
              >
                <ArrowLeft />
                Назад
              </button>
              {step < 3 ? (
                <button
                  className="primary"
                  disabled={reading}
                  onClick={() => jump(step + 1)}
                >
                  Далее
                  <ArrowRight />
                </button>
              ) : (
                <div className="buttons">
                  <button
                    className="secondary"
                    disabled={reading}
                    onClick={() => window.print()}
                  >
                    <Printer />
                    Печать
                  </button>
                  <button
                    className="primary"
                    disabled={reading || (isProduction && !verified)}
                    onClick={() => {
                      download(config);
                      save(true);
                    }}
                  >
                    <Download />
                    Сохранить план
                  </button>
                </div>
              )}
            </footer>
          </section>
          <div className="side">
            <Diagram config={config} issues={issues} />
            <div className="privacy">
              <LockKeyhole />
              <p>
                Форма работает на этом устройстве. После закрытия вкладки
                остаются только сохранённые вами файлы. План содержит внутренние
                адреса компании.
              </p>
            </div>
          </div>
        </div>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<Planner />);
