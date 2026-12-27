import {
  ChevronDown,
  CirclePause,
  CirclePlay,
  Flag,
  Square,
  Zap,
} from "lucide-react";
import {
  channels,
  elapsed,
  reading,
  signals,
  reasons,
  signalNames,
  type Active,
  type Command,
} from "./types";
import { Timeline } from "./Timeline";

export function Live({
  active,
  act,
  busy,
}: {
  active: Active;
  act: (c: Command) => void;
  busy: boolean;
}) {
  const { session, settings, paused, elapsed_ms, spent, load } = active;
  const span = session.intervals.at(-1)!;
  const last = span.samples.at(-1);
  const available =
    last &&
    [last.alpha, last.beta].some((p) => typeof p === "object" && "hit" in p);
  return (
    <>
      <div className="intro withbutton">
        <div>
          <h1>
            {paused
              ? "Пауза"
              : settings.background
                ? "Фоновое наблюдение"
                : "Проверяем связь"}
          </h1>
          <p>
            {channels[span.link.medium]} ·{" "}
            {session.controls === "local"
              ? "Стенд на этом устройстве"
              : available
                ? "Контрольный сервис отвечает"
                : "Доступ в интернет пока не подтверждён"}
          </p>
        </div>
        <div className="duration">
          <b>{elapsed(elapsed_ms)}</b> /{" "}
          {elapsed(settings.duration_secs * 1000)}
        </div>
      </div>
      <section className="panel live">
        <progress
          value={elapsed_ms}
          max={settings.duration_secs * 1000}
          aria-label="Время сеанса"
        />
        <div className="live-stats">
          {signalNames.map((key) => (
            <div key={key}>
              <small>{signals[key]}</small>
              <b>{reading(last?.[key])}</b>
            </div>
          ))}
        </div>
        {session.controls === "local" && last && !available && (
          <p role="status">
            Узлы стенда не ответили. Запустите локальные службы, чтобы проверить
            обмен данными.
          </p>
        )}
        <div className="buttons">
          <button
            disabled={busy || paused}
            className="primary"
            onClick={() => act({ op: "mark" })}
          >
            <Flag />
            Сейчас зависло
          </button>
          <button
            disabled={busy}
            className="secondary"
            onClick={() => act({ op: paused ? "resume" : "pause" })}
          >
            {paused ? <CirclePlay /> : <CirclePause />}
            {paused ? "Продолжить" : "Пауза"}
          </button>
          <button
            disabled={busy}
            className="secondary"
            onClick={() => act({ op: "stop" })}
          >
            <Square />
            Завершить
          </button>
        </div>
        {last?.load_missing && (
          <p role="status">
            Нагрузочная проверка не завершена. {reasons[last.load_missing]}.
            Остальные измерения продолжаются.
          </p>
        )}
        <small role="status">
          {span.marks_ms.length
            ? "Отметка сохранена в " + elapsed(span.marks_ms.at(-1)!) + " · "
            : ""}
          Зарезервировано {(spent / 1000000).toFixed(2)} из{" "}
          {settings.budget_kb / 1000} МБ
        </small>
      </section>
      <Timeline spans={session.intervals} live />
      {!paused && (
        <section className="panel comparisons">
          <h2>Сравнить условия</h2>
          <p>
            Сначала измените условия, затем отметьте это. Новый интервал
            сохранится отдельно.
          </p>
          <div className="buttons">
            <button
              className="secondary"
              disabled={busy}
              onClick={() => act({ op: "compare", change: "near" })}
            >
              Я у роутера
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => act({ op: "compare", change: "cable" })}
            >
              Подключил кабель
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => act({ op: "compare", change: "retest" })}
            >
              Повтор без кабеля
            </button>
            <button
              className="secondary"
              disabled={busy}
              onClick={() => act({ op: "compare", change: "after_fix" })}
            >
              После исправления
            </button>
          </div>
          {!settings.background && settings.symptom !== "call" && (
            <details>
              <summary>
                <Zap />
                Проверка под нагрузкой
                <ChevronDown />
              </summary>
              <p>
                Один дополнительный запрос на 256 КиБ. При смене сети
                потребуется повторное подтверждение.
              </p>
              <button
                className="secondary"
                disabled={busy || load}
                onClick={() => act({ op: "authorize_load" })}
              >
                {load ? "Запланировано" : "Разрешить один запрос"}
              </button>
            </details>
          )}
        </section>
      )}
    </>
  );
}
