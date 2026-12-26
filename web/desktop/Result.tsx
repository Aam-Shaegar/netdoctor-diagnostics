import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  FileText,
  Radio,
  RefreshCw,
} from "lucide-react";
import { Timeline } from "./Timeline";
import {
  actions,
  channels,
  changes,
  elapsed,
  message,
  reasons,
  signalNames,
  signals,
  symptoms,
  when,
  type Report,
  type Stats,
} from "./types";

export function Details({ stats }: { stats: Stats[] }) {
  return (
    <section className="panel stats">
      <h2>Результаты измерений</h2>
      {stats.map((s, i) => (
        <div key={i}>
          <h3>
            {i + 1}. {channels[s.medium]} · {changes[s.change]}
          </h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Проверка</th>
                  <th>Пропуски</th>
                  <th>Медиана</th>
                  <th>p95</th>
                  <th>Недоступно</th>
                </tr>
              </thead>
              <tbody>
                {signalNames.map((k) => {
                  const r = s[k];
                  return (
                    <tr key={k}>
                      <th scope="row">{signals[k]}</th>
                      <td>
                        {r.loss === null
                          ? "Нет попыток"
                          : r.missed +
                            " из " +
                            r.attempts +
                            " · " +
                            (r.loss * 100).toLocaleString("ru-RU", {
                              maximumFractionDigits: 1,
                            }) +
                            "%"}
                      </td>
                      <td>
                        {r.median_ms === null ? "—" : r.median_ms + " мс"}
                      </td>
                      <td>{r.p95_ms === null ? "—" : r.p95_ms + " мс"}</td>
                      <td>
                        {Object.entries(r.missing)
                          .map(
                            ([m, n]) =>
                              reasons[m as keyof typeof reasons] +
                              " (" +
                              n +
                              ")",
                          )
                          .join(", ") || "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p>
            Радиосигнал ·{" "}
            {s.radio_dbm === null
              ? s.radio_missing && reasons[s.radio_missing]
              : s.radio_dbm + " dBm"}{" "}
            &nbsp; VPN ·{" "}
            {s.vpn === null
              ? "не определён"
              : s.vpn
                ? "обнаружен"
                : "не обнаружен"}
          </p>
          <p>
            Статус узлов ·{" "}
            {s.health
              .map(
                (x, j) =>
                  String.fromCharCode(65 + j) +
                  " — " +
                  (x === "up"
                    ? "доступен"
                    : x === "down"
                      ? "сбой"
                      : "неизвестен"),
              )
              .join(", ")}
          </p>
          {s.deviation_ms !== null && (
            <p>Начало отклонения · {elapsed(s.deviation_ms)}</p>
          )}
          {s.load_bytes > 0 && (
            <p>
              Принято в нагрузочном тесте ·{" "}
              {s.load_bytes.toLocaleString("ru-RU")} байт
            </p>
          )}
        </div>
      ))}
    </section>
  );
}

export function Result({
  report,
  again,
}: {
  report: Report;
  again: () => void;
}) {
  const [preview, setPreview] = useState(false);
  const { session, summary, predictions } = report;
  const { first, refined, intervals } = summary;
  const advice = refined ?? first;
  const last = predictions.at(-1);
  return (
    <>
      <div className="intro withbutton">
        <div>
          <h1>{preview ? "Предпросмотр отчёта" : "Разбор эпизода"}</h1>
          <p>
            {session.synthetic ? "Учебная запись E8" : when(session.utc_ms)} ·{" "}
            {symptoms[session.symptom]} ·{" "}
            {elapsed(session.intervals.at(-1)?.end_ms ?? 0)}
          </p>
        </div>
        <button className="secondary" onClick={() => setPreview(!preview)}>
          <FileText />
          {preview ? "К разбору" : "Открыть отчёт"}
        </button>
      </div>
      {preview && (
        <section className="panel privacybox">
          <h2>Сводка для поддержки</h2>
          <p>
            В отчёт входят час начала UTC, симптом, случайный номер сеанса,
            интервалы, счётчики, отметки, результаты и основания гипотез. Сырые
            попытки и адреса не передаются.
          </p>
          <p>
            Ничего не отправлено.{" "}
            {session.synthetic
              ? "Эта учебная запись остаётся на устройстве."
              : ""}
          </p>
          <details>
            <summary>
              Посмотреть точный состав отчёта <ChevronDown />
            </summary>
            <pre>{JSON.stringify(summary, null, 2)}</pre>
          </details>
        </section>
      )}
      <section className="panel advice">
        <div className="kicker">
          <Radio /> {advice.cause ? "Рабочая гипотеза" : "Что известно"}
        </div>
        <h2>{message[advice.evidence]}</h2>
        <p>
          <ArrowRight />
          {actions[advice.action]}
        </p>
        {refined && (
          <details>
            <summary>Первичная оценка</summary>
            <p>
              {message[first.evidence]} {actions[first.action]}
            </p>
          </details>
        )}
        {last?.status === "expired" && (
          <small>Срок модели истёк. Показаны результаты правил.</small>
        )}
        {advice.model && (
          <small>
            Модель {advice.model} · уверенность{" "}
            {Math.round((advice.confidence ?? 0) * 100)}%
          </small>
        )}
      </section>
      {!preview && <Timeline spans={session.intervals} />}
      <Details stats={intervals} />
      <button className="secondary" onClick={again}>
        <RefreshCw />
        Новая проверка
      </button>
    </>
  );
}
