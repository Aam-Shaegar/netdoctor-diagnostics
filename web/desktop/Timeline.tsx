import { useState } from "react";
import {
  channels,
  changes,
  elapsed,
  reading,
  signals,
  signalNames,
  type Span,
  type Probe,
} from "./types";
const hues = ["#078566", "#526bb9", "#8e5caf", "#b45d0d"];
const latency = (p: Probe) =>
  typeof p === "object" && "hit" in p ? p.hit : null;

export function Timeline({
  spans,
  live = false,
}: {
  spans: Span[];
  live?: boolean;
}) {
  const [selected, setSelected] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const i = selected ?? (live ? spans.length - 1 : 0);
  const segment = spans[i] ?? spans[0];
  const samples = segment.samples;
  const start = segment.start_ms;
  const end = Math.max(
    start + 1000,
    segment.end_ms ?? samples.at(-1)?.at_ms ?? start,
  );
  const ms = Math.max(
    50,
    ...samples.flatMap((s) => signalNames.map((n) => latency(s[n]) ?? 0)),
  );
  const max = Math.ceil(ms / 10) * 10;
  const x = (t: number) => 30 + ((t - start) / (end - start)) * 720;
  const y = (v: number) => 145 - (v / max) * 120;
  const item = samples[focus ?? samples.length - 1] ?? samples.at(-1);
  return (
    <section className="panel timeline">
      <header>
        <h2>Хронология</h2>
        {spans.length > 1 && (
          <select
            aria-label="Интервал"
            value={i}
            onChange={(e) => {
              setSelected(+e.target.value);
              setFocus(null);
            }}
          >
            {spans.map((s, n) => (
              <option key={n} value={n}>
                {n + 1}. {channels[s.link.medium]} · {changes[s.change]}
              </option>
            ))}
          </select>
        )}
      </header>
      {!samples.length ? (
        <div className="empty small">В этом интервале пока нет попыток</div>
      ) : (
        <>
          <div className="legend">
            {signalNames.map((name, n) => (
              <span key={name}>
                <i style={{ background: hues[n] }} />
                {signals[name]}
              </span>
            ))}
            <span>
              <i className="outage" />
              Пропуск
            </span>
          </div>
          <svg
            role="img"
            aria-label="Задержка в миллисекундах по времени. Данные также доступны в таблице попыток"
            viewBox="0 0 775 178"
          >
            {[0, 0.5, 1].map((t) => (
              <g key={t}>
                <line
                  x1="30"
                  x2="750"
                  y1={y(t * max)}
                  y2={y(t * max)}
                  stroke="#e5eceb"
                />
                <text x="0" y={y(t * max) + 4}>
                  {Math.round(max * t)}
                </text>
              </g>
            ))}
            {[0, 0.25, 0.5, 0.75, 1].map((t) => (
              <text
                key={t}
                x={x(start + (end - start) * t)}
                y={167}
                textAnchor="middle"
              >
                {elapsed(start + (end - start) * t)}
              </text>
            ))}
            {samples.map(
              (s, n) =>
                signalNames.some((k) => s[k] === "timeout") && (
                  <rect
                    key={n}
                    x={x(s.at_ms)}
                    y={24}
                    width={Math.min(
                      750 - x(s.at_ms) + 1,
                      Math.max(3, 720 / samples.length),
                    )}
                    height={121}
                    fill="#fee2cd"
                  />
                ),
            )}
            {signalNames.map((key, n) => {
              let d = "";
              let on = false;
              for (const s of samples) {
                const ms = latency(s[key]);
                if (ms === null) {
                  on = false;
                  continue;
                }
                d += (on ? "L" : "M") + x(s.at_ms) + "," + y(ms) + " ";
                on = true;
              }
              return (
                <path
                  key={key}
                  d={d}
                  stroke={hues[n]}
                  strokeWidth={2}
                  fill="none"
                  strokeLinejoin="round"
                />
              );
            })}
            {segment.marks_ms.map((t) => (
              <g key={t}>
                <line
                  x1={x(t)}
                  x2={x(t)}
                  y1={15}
                  y2={145}
                  stroke="#b65624"
                  strokeDasharray="4 3"
                />
                <circle cx={x(t)} cy={14} r={5} fill="#c45022" />
              </g>
            ))}
            {item && (
              <line
                x1={x(item.at_ms)}
                x2={x(item.at_ms)}
                y1="24"
                y2="145"
                stroke="#697f81"
                strokeDasharray="3 4"
              />
            )}
          </svg>
          <input
            aria-label="Время попытки"
            type="range"
            min={0}
            max={samples.length - 1}
            value={focus ?? samples.length - 1}
            onChange={(e) => setFocus(+e.target.value)}
          />
          {item && (
            <div className="readings">
              <b>{elapsed(item.at_ms)}</b>
              {signalNames.map((k) => (
                <span key={k}>
                  {signals[k]} · {reading(item[k])}
                </span>
              ))}
            </div>
          )}
          <details>
            <summary>
              Все попытки ({samples.length}) · отметки (
              {segment.marks_ms.length})
            </summary>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Время</th>
                    {signalNames.map((k) => (
                      <th key={k}>{signals[k]}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {samples.map((s) => (
                    <tr key={s.at_ms}>
                      <td>{elapsed(s.at_ms)}</td>
                      {signalNames.map((k) => (
                        <td key={k}>{reading(s[k])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {segment.marks_ms.length > 0 && (
              <p>Сейчас зависло · {segment.marks_ms.map(elapsed).join(", ")}</p>
            )}
          </details>
        </>
      )}
    </section>
  );
}
