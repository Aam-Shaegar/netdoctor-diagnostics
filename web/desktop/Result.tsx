import { useState } from "react";
import {
  ArrowRight,
  ChevronDown,
  FileText,
  Radio,
  RefreshCw,
} from "lucide-react";
import { Share } from "./Sharing";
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
          <small>
            {elapsed(s.start_ms)} — {elapsed(s.start_ms + s.duration_ms)} ·{" "}
            {s.marks_ms.length
              ? "Отметки " + s.marks_ms.map(elapsed).join(", ")
              : "Без отметок"}
          </small>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Проверка</th>
                  <th>Нет ответа</th>
                  <th>Медиана</th>
                  <th>p95</th>
                  <th>Разброс</th>
                  <th>Недоступно</th>
                </tr>
              </thead>
              <tbody>
                {signalNames.map((k) => {
                  const r = s[k];
                  if (!r) return null;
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
                        {r.spread_ms === null ? "—" : r.spread_ms + " мс"}
                      </td>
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
          <p>
            Совместные пропуски ответов шлюза и узла A ·{" "}
            {s.simultaneous === null
              ? "нет сопоставимых попыток"
              : (s.simultaneous * 100).toLocaleString("ru-RU", {
                  maximumFractionDigits: 1,
                }) + "%"}
          </p>
          {s.deviation_ms !== null && (
            <p>Начало отклонения · {elapsed(s.deviation_ms)}</p>
          )}
          {Boolean(s.load_failures) && (
            <p>
              Пропущено или не завершено нагрузочных запросов ·{" "}
              {s.load_failures}
            </p>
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
  const local = !session.synthetic && session.controls === "local";
  const legacy = !session.synthetic && session.controls === "unknown";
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
      {preview && <Share report={report} />}
      <section className="panel advice">
        <div className="kicker">
          <Radio /> {advice.cause ? "Рабочая гипотеза" : "Что известно"}
        </div>
        <h2>
          {local && advice.evidence === "insufficient"
            ? "Проверка на локальном стенде"
            : message[advice.evidence]}
        </h2>
        {local && (
          <small>Связь с интернетом в этом сеансе не проверялась.</small>
        )}
        {legacy && (
          <small>
            Старый формат записи. Состав контрольных узлов неизвестен. Сводка
            остаётся на устройстве.
          </small>
        )}
        <p>
          <ArrowRight />
          {local && advice.evidence === "insufficient"
            ? "Чтобы увидеть сравнение Wi-Fi и кабеля, откройте «Пример E8» на стартовом экране."
            : actions[advice.action]}
        </p>
        {refined && (
          <details>
            <summary>
              Первичная оценка <ChevronDown />
            </summary>
            <p>
              {message[first.evidence]} {actions[first.action]}
            </p>
          </details>
        )}
        {summary.rules && <small>Правила · {summary.rules}</small>}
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
