import { useState } from "react";
import { ChevronRight, History as HistoryIcon, Trash2 } from "lucide-react";
import { channels, elapsed, symptoms, when, type HistoryItem } from "./types";

export function History({
  rows,
  open,
  remove,
  back,
}: {
  rows: HistoryItem[];
  open: (id: string) => void;
  remove: (id: string) => void;
  back: () => void;
}) {
  const [pending, setPending] = useState("");
  return (
    <>
      <div className="intro">
        <h1>История</h1>
        <p>
          До 100 сеансов на этом устройстве. Срок хранения — 24 часа после
          завершения.
        </p>
      </div>
      <div className="panel history">
        {!rows.length && (
          <div className="empty">
            <HistoryIcon size={34} />
            <h2>Записей пока нет</h2>
            <p>Здесь появятся завершённые проверки.</p>
            <button className="primary" onClick={back}>
              К проверке
            </button>
          </div>
        )}
        {rows.map((x) => (
          <div className="history-item" key={x.id}>
            <button onClick={() => open(x.id)}>
              <div>
                <b>
                  {x.synthetic
                    ? "Пример E8 · "
                    : x.controls === "local"
                      ? "Стенд · "
                      : x.controls === "unknown"
                        ? "Прежняя запись · "
                        : ""}
                  {symptoms[x.symptom]}
                </b>
                <small>
                  {when(x.utc_ms)} · {elapsed(x.duration_ms)} ·{" "}
                  {Array.from(new Set(x.medium))
                    .map((m) => channels[m])
                    .join(" → ")}{" "}
                  · отметок {x.marks}
                </small>
              </div>
              <ChevronRight />
            </button>
            {pending === x.id ? (
              <div className="buttons">
                <button
                  className="danger"
                  onClick={() => {
                    remove(x.id);
                    setPending("");
                  }}
                >
                  Удалить запись
                </button>
                <button className="secondary" onClick={() => setPending("")}>
                  Отмена
                </button>
              </div>
            ) : (
              <button
                aria-label={"Удалить сеанс " + when(x.utc_ms)}
                className="icon-btn"
                onClick={() => setPending(x.id)}
              >
                <Trash2 />
              </button>
            )}
          </div>
        ))}
      </div>
    </>
  );
}
