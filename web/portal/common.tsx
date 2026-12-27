import { RefreshCw, ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";

export function Problem({ text, retry }: { text: string; retry?: () => void }) {
  if (!text) return null;
  return (
    <div className="notice" role="alert">
      {text}
      {retry && (
        <button type="button" onClick={retry}>
          Повторить
        </button>
      )}
    </div>
  );
}
export function Wait({ task }: { task: { error: string; load: () => void } }) {
  return task.error ? (
    <Problem text={task.error} retry={task.load} />
  ) : (
    <div role="status" className="empty small">
      Загружаем данные…
    </div>
  );
}
export function Reload({
  task,
  label = "Обновить",
}: {
  task: { busy: boolean; load: () => void };
  label?: string;
}) {
  return (
    <button className="secondary" disabled={task.busy} onClick={task.load}>
      <RefreshCw />
      {task.busy ? "Обновляем…" : label}
    </button>
  );
}
export function Heading({
  name,
  subtitle,
  children,
}: {
  name: string;
  subtitle: string;
  children?: ReactNode;
}) {
  return (
    <div className="intro withbutton">
      <div>
        <h1>{name}</h1>
        <p>{subtitle}</p>
      </div>
      <div className="buttons">{children}</div>
    </div>
  );
}
export function Note({ children }: { children: ReactNode }) {
  return (
    <div className="confirmation" role="status">
      <ShieldCheck />
      <span>{children}</span>
    </div>
  );
}
export function Metric({
  name,
  value,
  detail,
}: {
  name: string;
  value: string | number;
  detail: string;
}) {
  return (
    <div className="metric">
      <small>{name}</small>
      <strong>{value}</strong>
      <small>{detail}</small>
    </div>
  );
}
