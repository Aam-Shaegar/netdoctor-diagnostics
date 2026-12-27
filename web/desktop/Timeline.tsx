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
const hues = ["#078566", "#526bb9", "#8e5caf", "#b45d0d", "#b6487b"];
const dashes = ["", "8 3", "2 3", "10 3 2 3", "5 2 2 2"];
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
    segment.marks_ms.at(-1) ?? start,
  );
  const divisions = Math.min(4, Math.floor((end - start) / 1000));
  const ticks = Array.from(
    { length: divisions + 1 },
    (_, idx) => idx / divisions,
  );
  const ms = Math.max(
    50,
    ...samples.flatMap((s) => signalNames.map((n) => latency(s[n]) ?? 0)),
  );
  const max = Math.ceil(ms / 10) * 10;
  const x = (t: number) => 30 + ((t - start) / (end - start)) * 720;
  const y = (v: number) => 145 - (v / max) * 120;
  const focused = samples.findIndex((sample) => sample.at_ms === focus);
  const position = focused < 0 ? samples.length - 1 : focused;
  const item = samples[position];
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
        <div className="empty small">
          В этом интервале пока нет попыток
          {segment.marks_ms.length > 0 && (
            <p>Сейчас зависло · {segment.marks_ms.map(elapsed).join(", ")}</p>
          )}
        </div>
      ) : (
        <>
          <div className="legend">
            {signalNames.map((name, n) => (
              <span key={name}>
                <svg width="20" height="10" aria-hidden="true">
                  <line
                    x1="0"
                    x2="20"
                    y1="6"
                    y2="6"
                    stroke={hues[n]}
                    strokeWidth={3}
                    strokeDasharray={dashes[n]}
                  />
                </svg>{" "}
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
            {ticks.map((t) => (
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
              let previous: number | null = null;
              for (const s of samples) {
                const ms = latency(s[key]);
                if (ms === null) {
                  previous = null;
                  continue;
                }
                const joined =
                  previous !== null && s.at_ms - previous <= 65_000;
                d += (joined ? "L" : "M") + x(s.at_ms) + "," + y(ms) + " ";
                previous = s.at_ms;
              }
              return (
                <path
                  key={key}
                  d={d}
                  stroke={hues[n]}
                  strokeWidth={2}
                  fill="none"
                  strokeDasharray={dashes[n]}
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
            {item &&
              signalNames.map((name, n) => {
                const ms = latency(item[name]);
                return ms === null ? null : (
                  <circle
                    key={name}
                    cx={x(item.at_ms)}
                    cy={y(ms)}
                    r={3.5}
                    fill={hues[n]}
                    stroke="white"
                  />
                );
              })}
          </svg>
          <input
            aria-label="Время попытки"
            type="range"
            min={0}
            max={samples.length - 1}
            value={position}
            aria-valuetext={item && elapsed(item.at_ms)}
            onChange={(e) => setFocus(samples[+e.target.value]?.at_ms ?? null)}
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
