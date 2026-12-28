import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  ChevronRight,
  Clock3,
  Gauge,
  Globe2,
  History,
  Laptop,
  LockKeyhole,
  PhoneCall,
  Play,
  Radio,
  Router,
  Settings2,
  WifiOff,
} from "lucide-react";
import {
  symptoms,
  when,
  type HistoryItem,
  type Settings,
  type Symptom,
} from "./types";

export function Start({
  greeting,
  lab,
  begin,
  replay,
  history,
  open,
  busy,
}: {
  greeting?: string;
  lab: boolean;
  begin: (s: Settings) => void;
  replay: () => void;
  history: HistoryItem[];
  open: (id: string) => void;
  busy: boolean;
}) {
  const [symptom, setSymptom] = useState<Symptom>("call");
  const [past, setPast] = useState(false);
  const [date, setDate] = useState("");
  const [background, setBackground] = useState(false);
  const [duration, setDuration] = useState(3600);
  const [limit, setLimit] = useState(5000);
  const [radio, setRadio] = useState(false);
  const [gateway, setGateway] = useState(true);
  const episodes = history.filter(
    (h) =>
      !h.synthetic &&
      date &&
      h.utc_ms <= Date.parse(date) + 59999 &&
      h.utc_ms + h.duration_ms >= Date.parse(date),
  );
  const choices = { call: PhoneCall, slow: Gauge, disconnect: WifiOff };
  return (
    <>
      <div className="intro">
        <h1>Проверка связи</h1>
        <p>
          {greeting ||
            "Сравните замеры до и после сбоя, чтобы выбрать следующий шаг."}
        </p>
      </div>
      <div className="homegrid">
        <form
          className="panel options"
          onSubmit={(e) => {
            e.preventDefault();
            begin({
              symptom,
              background,
              duration_secs: background ? duration : 180,
              budget_kb: background ? limit : 5000,
              radio,
              gateway,
            });
          }}
        >
          <fieldset>
            <legend>Что происходит?</legend>
            <div className="symptoms">
              {(Object.keys(choices) as Symptom[]).map((id) => {
                const Icon = choices[id];
                return (
                  <label key={id} className={id === symptom ? "chosen" : ""}>
                    <input
                      type="radio"
                      name="symptom"
                      checked={id === symptom}
                      onChange={() => setSymptom(id)}
                    />
                    <Icon size={24} />
                    <span>{symptoms[id]}</span>
                  </label>
                );
              })}
            </div>
          </fieldset>
          <fieldset>
            <legend>Когда это случилось?</legend>
            <div className="seg">
              <button
                type="button"
                aria-pressed={!past}
                onClick={() => setPast(false)}
              >
                <Clock3 />
                Сейчас
              </button>
              <button
                type="button"
                aria-pressed={past}
                onClick={() => setPast(true)}
              >
                <History />
                Раньше
              </button>
            </div>
          </fieldset>
          {past ? (
            <div className="past">
              <label>
                Местное время эпизода
                <input
                  type="datetime-local"
                  value={date}
                  onChange={(e) => setDate(e.target.value)}
                />
              </label>
              {episodes.length ? (
                episodes.map((x) => (
                  <button type="button" key={x.id} onClick={() => open(x.id)}>
                    {when(x.utc_ms)} · {symptoms[x.symptom]}
                    <ChevronRight />
                  </button>
                ))
              ) : (
                <p>
                  {date ? "За это время записей нет. " : ""}Прошлый сбой можно
                  проверить только при наличии записи. Включите наблюдение,
                  чтобы поймать следующий эпизод.
                </p>
              )}
              <button
                type="button"
                className="secondary"
                onClick={() => {
                  setPast(false);
                  setBackground(true);
                }}
              >
                Настроить наблюдение
              </button>
            </div>
          ) : (
            <>
              <label className="switchline">
                <span>
                  <Radio />
                  <span>
                    Фоновое наблюдение<small>Пока приложение открыто</small>
                  </span>
                </span>
                <input
                  type="checkbox"
                  role="switch"
                  checked={background}
                  onChange={(e) => setBackground(e.target.checked)}
                />
              </label>
              {background && (
                <div className="pair">
                  <label>
                    Срок
                    <select
                      value={duration}
                      onChange={(e) => setDuration(+e.target.value)}
                    >
                      <option value={900}>15 минут</option>
                      <option value={3600}>1 час</option>
                      <option value={21600}>6 часов</option>
                      <option value={86400}>24 часа</option>
                    </select>
                  </label>
                  <label>
                    Лимит за сеанс
                    <select
                      value={limit}
                      onChange={(e) => setLimit(+e.target.value)}
                    >
                      {[5, 25, 100, 120].map((m) => (
                        <option key={m} value={m * 1000}>
                          {m} МБ
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
              )}
              <details>
                <summary>
                  <Settings2 />
                  Разрешения и трафик
                  <ChevronDown />
                </summary>
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={gateway}
                    onChange={(e) => setGateway(e.target.checked)}
                  />
                  Проверять текущий шлюз методом ICMP
                </label>
                <label className="toggle">
                  <input
                    type="checkbox"
                    checked={radio}
                    onChange={(e) => setRadio(e.target.checked)}
                  />
                  Читать уровень сигнала Wi-Fi, если разрешено ОС
                </label>
                <p>
                  Остановимся при достижении лимита. Нагрузочный тест
                  запускается отдельно и недоступен во время звонка и в фоне.
                </p>
              </details>
              <button disabled={busy} className="primary full" type="submit">
                {busy
                  ? "Запускаем…"
                  : background
                    ? "Включить наблюдение"
                    : "Начать проверку"}
                <ArrowRight />
              </button>
              <small className="center">
                {background
                  ? "Каждые 30 секунд · до " + limit / 1000 + " МБ"
                  : "3 минуты · лёгкие замеры · до 5 МБ"}
              </small>
            </>
          )}
        </form>
        <aside className="rightcol">
          <section className="panel how">
            <h2>Что проверим</h2>
            <ol className="route">
              {(
                [
                  [Laptop, "Устройство", "Подключение и смену сети"],
                  [
                    Router,
                    "Домашний шлюз",
                    gateway
                      ? "Задержку и пропуски ответов"
                      : "Проверка отключена",
                  ],
                  [
                    Globe2,
                    lab ? "Локальный стенд" : "Контрольные узлы",
                    lab
                      ? "Без проверки интернета"
                      : "Время DNS и TCP, ответы двух узлов",
                  ],
                ] as const
              ).map(([Component, title, note], i) => {
                return (
                  <li key={i}>
                    <span>
                      <Component />
                    </span>
                    <div>
                      <b>{title}</b>
                      <small>{note}</small>
                    </div>
                  </li>
                );
              })}
            </ol>
            <p className="privacyline">
              <LockKeyhole />
              Без содержимого пакетов и истории посещений
            </p>
          </section>
          <button
            disabled={busy}
            className="replay"
            type="button"
            onClick={replay}
          >
            <svg
              viewBox="0 0 310 105"
              aria-hidden="true"
              preserveAspectRatio="none"
            >
              <defs>
                <pattern
                  id="grid"
                  width="15"
                  height="15"
                  patternUnits="userSpaceOnUse"
                >
                  <circle cx="4" cy="4" r="1" fill="#32625d" />
                </pattern>
              </defs>
              <rect width="310" height="105" fill="url(#grid)" />
              <path
                d="M0 66L18 60L36 68L54 56L72 71L90 55L108 65L126 47L144 70L162 20L180 83L198 29L216 59L234 45L252 55L270 42L288 50L310 44"
                fill="none"
                stroke="var(--shine, #62e8c1)"
                strokeWidth="2.5"
              />
              <path
                d="M0 82Q40 70 80 78T160 76T240 74T320 72"
                fill="none"
                stroke="#94b7fc"
                strokeWidth="2"
                strokeDasharray="4 4"
              />
              <circle cx="162" cy="20" r="5" fill="#ffd987" />
            </svg>
            <span className="demo-label">
              <Play size={13} fill="currentColor" />
              Пример E8
            </span>
            <b>
              Wi-Fi и кабель <ArrowRight />
            </b>
            <small>Разобрать запись без интернета</small>
          </button>
        </aside>
      </div>
    </>
  );
}
