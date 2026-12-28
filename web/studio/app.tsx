import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  ArrowLeft,
  ArrowRight,
  Check,
  Download,
  FileUp,
  FileCheck2,
  Laptop,
  LockKeyhole,
  Printer,
  RotateCcw,
  Sparkles,
} from "lucide-react";
import "../shared.css";
import { Wordmark, Contacts, type Profile } from "../company";
import { initial } from "../profile";
import {
  profileFault,
  readTemplate,
  fileName,
  type Template,
} from "../template";
import { saveJSON } from "../portal/export";
import { type Unit } from "../portal/money";
import { Identity } from "./Identity";
import { Review, Prices, Bill } from "./Prices";
import { blank, fields, parse } from "./terms";
import "./style.css";

const empty: Template = {
  format: "setup.v1",
  profile: initial,
  unit: null,
  terms: blank,
};
const example: Template = {
  ...empty,
  profile: {
    ...initial,
    name: "Пробная сеть",
    initials: "ПС",
    palette: "blue",
    greeting: "Проверьте соединение и сравните два замера.",
    support_url: "https://support.example.org/help",
    hours: "По будням с 9 до 19",
  },
  terms: {
    ...blank,
    line_minor: 125,
    setup_minor: 1000,
    monthly_cap: 75,
    minute_minor: 350,
    visit_minor: 5000,
  },
};
const steps = ["Оформление", "Условия", "Проверка"];
function Screen({ profile }: { profile: Profile }) {
  return (
    <section className="studio-preview" data-view="profile">
      <h3>
        <Laptop /> Экран абонента
      </h3>
      <div className="screen" data-palette={profile.palette}>
        <div className="screen-top">
          <span />
          <span />
          <span />
        </div>
        <div className="cover">
          <Wordmark
            profile={{ ...profile, name: profile.name || "Ваша компания" }}
          />
          <div className="trace" aria-hidden="true">
            <svg viewBox="0 0 360 70" fill="none" preserveAspectRatio="none">
              <path
                d="M0 49 34 47 61 49 76 41 98 52 115 49 131 13 145 60 167 27 186 44 208 38 232 48 251 39 275 45 309 30 326 39 360 32"
                stroke="currentColor"
                strokeLinejoin="round"
                strokeWidth="2.4"
              />
              <circle cx="309" cy="30" r="5" fill="currentColor" />
            </svg>
          </div>
          <strong>Проверка связи</strong>
          <p>
            {profile.greeting ||
              "Проверьте соединение и сохраните результат на этом устройстве."}
          </p>
        </div>
        {profile.phone || profile.support_url || profile.hours ? (
          <Contacts profile={profile} preview />
        ) : (
          <p className="placeholder">
            Здесь появятся контакты службы поддержки.
          </p>
        )}
      </div>
      {!profile.support_url && !profile.phone && (
        <p className="warn">
          В профиле пока нет телефона или ссылки для обращения.
        </p>
      )}
    </section>
  );
}

function Studio() {
  const [profile, setProfile] = useState<Profile>(initial);
  const [form, setForm] = useState(fields(blank, null));
  const [unit, setUnit] = useState<Unit | null>(null);
  const [step, setStep] = useState(0);
  const [dirty, setDirty] = useState(false);
  const [replacement, setReplacement] = useState<Template>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const error = useRef<HTMLParagraphElement>(null);
  const checked = parse(form, unit);
  const correctUnit = !unit || /^[A-Z]{3}$/.test(unit.code);
  const terms = "key" in checked || !correctUnit ? undefined : checked;

  function touch() {
    setDirty(true);
    setSaved(false);
    setMessage("");
  }
  function go(next: number) {
    setMessage("");
    setStep(next);
    window.scrollTo(0, 0);
    panel.current?.focus({ preventScroll: true });
  }
  function move(next: number) {
    const fault = profileFault(profile);
    if (next > 0 && fault) {
      setStep(0);
      setMessage(fault);
      return;
    }
    if (next === 2 && !correctUnit) {
      setStep(1);
      setMessage("Для денежной единицы нужны три латинские буквы.");
      return;
    }
    if (next === 2 && "key" in checked) {
      setStep(1);
      setMessage(checked.message);
      return;
    }
    go(next);
  }
  useEffect(() => {
    if (message) error.current?.focus();
  }, [message]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  function replace(template: Template) {
    setProfile(template.profile);
    setForm(fields(template.terms, template.unit));
    setUnit(template.unit);
    setReplacement(undefined);
    setDirty(template === example);
    setSaved(false);
    go(0);
  }
  const offer = (target: Template) =>
    dirty ? setReplacement(target) : replace(target);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setMessage("");
    try {
      await action();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "Не удалось открыть файл.");
    } finally {
      setBusy(false);
    }
  }
  function save() {
    if (!terms || profileFault(profile)) {
      move(2);
      return;
    }
    const bundle: Template = { format: "setup.v1", profile, terms, unit };
    saveJSON(fileName, bundle);
    setDirty(false);
    setSaved(true);
  }

  return (
    <>
      <header className="studio-head">
        <div className="frame">
          <div className="studio-logo">
            <Activity />
            NetDoctor
          </div>
          <span>
            <LockKeyhole /> Работает без сети
          </span>
          <button
            className="secondary"
            disabled={busy || !!replacement}
            onClick={() => input.current?.click()}
          >
            <FileUp /> Открыть шаблон
          </button>
          <input
            ref={input}
            hidden
            name="template"
            type="file"
            accept=".json,application/json"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file)
                void perform(async () => offer(await readTemplate(file)));
            }}
          />
        </div>
      </header>
      <main className="frame studio-main">
        <div className="topline">
          <div>
            <h1>Настройка компании</h1>
            <p>
              Подготовьте шаблон для кабинета. Изменения останутся в этой
              вкладке до сохранения файла.
            </p>
          </div>
          <div className="draft-tools">
            <button
              type="button"
              disabled={busy || !!replacement}
              onClick={() => offer(example)}
            >
              <Sparkles />
              Заполнить пример
            </button>
            <button
              type="button"
              disabled={busy || !!replacement}
              onClick={() => offer(empty)}
            >
              <RotateCcw />
              Сбросить
            </button>
          </div>
        </div>
        {replacement && (
          <section className="replacement panel" role="alert">
            <div>
              <b>Заменить текущий черновик?</b>
              <p>Несохранённые изменения пропадут.</p>
            </div>
            <button
              className="secondary"
              autoFocus
              onClick={() => setReplacement(undefined)}
            >
              Отмена
            </button>
            <button className="danger" onClick={() => replace(replacement)}>
              Заменить
            </button>
          </section>
        )}
        <div className="studio-grid">
          <div className="studio-panel panel" ref={panel} tabIndex={-1}>
            <nav aria-label="Шаги настройки">
              {steps.map((label, i) => (
                <button
                  key={i}
                  type="button"
                  disabled={busy || !!replacement}
                  aria-current={step === i ? "step" : undefined}
                  onClick={() => move(i)}
                >
                  <span aria-hidden="true">{step > i ? <Check /> : i + 1}</span>{" "}
                  {label}
                </button>
              ))}
            </nav>
            <form
              autoComplete="off"
              noValidate
              onSubmit={(e) => {
                e.preventDefault();
                if (!busy && !replacement) {
                  if (step < 2) move(step + 1);
                  else save();
                }
              }}
            >
              <fieldset disabled={busy || !!replacement}>
                {step === 0 && (
                  <Identity
                    profile={profile}
                    busy={busy}
                    perform={perform}
                    edit={(patch) => {
                      touch();
                      setProfile((old) => ({ ...old, ...patch }));
                    }}
                  />
                )}
                {step === 1 && (
                  <Prices
                    form={form}
                    unit={unit}
                    edit={(values) => {
                      touch();
                      setForm(values);
                    }}
                    denominate={(next, values) => {
                      touch();
                      setUnit(next);
                      setForm(values);
                    }}
                  />
                )}
                {step === 2 && terms && <Review terms={terms} unit={unit} />}
                {message && (
                  <p
                    tabIndex={-1}
                    ref={error}
                    className="studio-alert"
                    role="alert"
                  >
                    {message}
                  </p>
                )}
                {saved && step === 2 && (
                  <p className="saved" role="status">
                    <FileCheck2 />
                    Файл {fileName} подготовлен. Проверьте папку загрузок.
                  </p>
                )}
                <footer>
                  {step > 0 ? (
                    <button
                      type="button"
                      className="text-button"
                      onClick={() => go(step - 1)}
                    >
                      <ArrowLeft />
                      Назад
                    </button>
                  ) : (
                    <span>Шаг 1 из 3</span>
                  )}
                  {step === 2 && (
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => window.print()}
                    >
                      <Printer />
                      Печать
                    </button>
                  )}
                  <button type="submit" className="primary">
                    {step < 2 ? (
                      <>
                        Далее
                        <ArrowRight />
                      </>
                    ) : (
                      <>
                        <Download />
                        Сохранить шаблон
                      </>
                    )}
                  </button>
                </footer>
              </fieldset>
            </form>
          </div>
          <aside>
            <Screen profile={profile} />
            {step > 0 ? (
              <Bill terms={terms} unit={unit} />
            ) : (
              <section className="side-note">
                <LockKeyhole />
                <div>
                  <b>Только настройки</b>
                  <p>
                    В этом файле нет подключения к серверу. Не вводите пароли,
                    данные абонентов или ключи доступа.
                  </p>
                </div>
              </section>
            )}
          </aside>
        </div>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<Studio />);
