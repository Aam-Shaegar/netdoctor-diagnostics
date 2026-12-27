import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { useTask, time, type API } from "./api";
import { Problem } from "./common";
import { useUnit, amountWithUnit } from "./money";
import type { Ticket, Received } from "./Cases";

export const decisions = {
  note: "Запись в карточке",
  escalate: "Передача инженеру",
  close: "Закрытие заявки",
  cancel: "Отмена заявки",
};
export const solutions = {
  unknown: "Причина не подтверждена",
  device_updated: "Исправлена настройка устройства",
  router_moved: "Изменено положение роутера",
  load_stopped: "Снята нагрузка",
  line_repaired: "Отремонтирована линия",
  dns_restored: "Восстановлено разрешение имён",
  service_restored: "Восстановлен внешний сервис",
};
export const evidence = {
  unknown: "Нет подтверждения",
  reported: "Со слов абонента",
  engineer: "Проверено инженером",
};
export const lineResults = {
  unknown: "Не проверяли",
  normal: "Без отклонений",
  fault: "Найдено отклонение",
  unavailable: "Проверка недоступна",
};
export interface CaseEvent {
  version: number;
  decision: keyof typeof decisions;
  line_result: keyof typeof lineResults;
  resolution: keyof typeof solutions;
  evidence: keyof typeof evidence;
  occurred_at: string;
  verified: boolean;
  customer_confirmed: boolean;
  minutes: number;
  visit: boolean;
  before_id: string | null;
  after_id: string | null;
}
interface Props {
  ticket: Ticket;
  reports: Received[];
  api: API;
  saved: (message: string) => Promise<void>;
}
export function Outcome({ ticket, reports, api, saved }: Props) {
  const task = useTask();
  const money = useUnit(api);
  const unit = money.data?.unit;
  const [values, setValues] = useState({ infra: "", install: "" });
  const [decision, setDecision] = useState<keyof typeof decisions>("note");
  const [confirm, setConfirm] = useState(false);
  const closed = decision === "close";
  return (
    <section className="panel outcome" id="outcome">
      <h2>Действие оператора</h2>
      <p>Учитывайте только время и расходы текущего действия.</p>
      <form
        className="grid-form"
        onChange={() => setConfirm(false)}
        onSubmit={(event) => {
          event.preventDefault();
          if ((closed || decision === "cancel") && !confirm) {
            setConfirm(true);
            return;
          }
          const form = new FormData(event.currentTarget);
          const input = {
            version: ticket.version,
            decision,
            line_result: form.get("line_result"),
            minutes: Number(form.get("minutes")),
            evidence: form.get("evidence"),
            visit: form.has("visit"),
            infrastructure_minor: Number(form.get("infra") || 0),
            install_minor: Number(form.get("install") || 0),
            ...(closed
              ? {
                  before_id: form.get("before") || null,
                  after_id: form.get("after") || null,
                  resolution: form.get("resolution"),
                  customer_confirmed: form.has("customer"),
                }
              : {}),
          };
          void task.run(async () => {
            const event = await api.post<{
              verified: boolean;
              label_allowed: boolean;
              version: number;
            }>("cases/" + ticket.id + "/outcomes", input);
            const description = event.verified
              ? "Подтверждённое улучшение. " +
                (event.label_allowed
                  ? "Есть допуск к разметке на момент закрытия."
                  : "Допуска к разметке нет.")
              : closed
                ? "Улучшение не подтверждено повторной проверкой."
                : "Изменение сохранено.";
            await saved("Версия " + event.version + ". " + description);
          });
        }}
      >
        <label>
          Действие
          <select
            value={decision}
            onChange={(event) =>
              setDecision(event.target.value as keyof typeof decisions)
            }
          >
            {Object.entries(decisions).map(([v, name]) => (
              <option
                disabled={v === "escalate" && ticket.status === "escalated"}
                key={v}
                value={v}
              >
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Проверка линии
          <select name="line_result">
            {Object.entries(lineResults).map(([v, name]) => (
              <option key={v} value={v}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Уровень подтверждения
          <select name="evidence">
            {Object.entries(evidence).map(([v, name]) => (
              <option key={v} value={v}>
                {name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Работа оператора, мин
          <input
            name="minutes"
            required
            type="number"
            min="0"
            max="1440"
            placeholder="0"
          />
        </label>
        {closed && (
          <>
            <label className="wide">
              Фактическое исправление
              <select name="resolution">
                {Object.entries(solutions).map(([v, name]) => (
                  <option key={v} value={v}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
            {(["before", "after"] as const).map((field) => (
              <label key={field}>
                {field === "before" ? "До исправления" : "Повторный замер"}
                <select name={field}>
                  <option value="">Не указан</option>
                  {reports.map((r) => (
                    <option key={r.id} value={r.id}>
                      {time(r.received)} · {r.id.slice(0, 8)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <label className="check wide">
              <input type="checkbox" name="customer" /> Абонент подтвердил, что
              проблема устранена
            </label>
          </>
        )}
        <label className="check wide">
          <input type="checkbox" name="visit" /> Был выезд специалиста
        </label>
        <details className="wide">
          <summary>
            Дополнительные расходы <ChevronDown />
          </summary>
          {unit && (
            <p>
              Введите целые минимальные единицы. Например, 100 →{" "}
              {amountWithUnit(100, unit)}.
            </p>
          )}
          {money.error && (
            <Problem
              text="Не удалось уточнить единицу. Укажите целые суммы в минимальных единицах."
              retry={money.load}
            />
          )}
          <div className="grid-form">
            <label>
              Инфраструктура, мин. ден. ед.
              <input
                name="infra"
                type="number"
                min="0"
                max="1000000000"
                onChange={(event) =>
                  setValues({ ...values, infra: event.target.value })
                }
              />
              {unit && /^[0-9]{1,10}$/.test(values.infra) && (
                <b className="sub-money">
                  {amountWithUnit(Number(values.infra), unit)}
                </b>
              )}
            </label>
            <label>
              Установка, мин. ден. ед.
              <input
                name="install"
                type="number"
                min="0"
                max="1000000000"
                onChange={(event) =>
                  setValues({ ...values, install: event.target.value })
                }
              />
              {unit && /^[0-9]{1,10}$/.test(values.install) && (
                <b className="sub-money">
                  {amountWithUnit(Number(values.install), unit)}
                </b>
              )}
            </label>
          </div>
        </details>
        <div className="wide">
          <Problem text={task.error} />
          {confirm && (
            <p className="notice" role="alert">
              После завершения нельзя будет принимать новые отчёты.{" "}
              {decision === "cancel"
                ? "События этой заявки будут исключены из расчёта."
                : ""}
            </p>
          )}
          <div className="buttons">
            <button
              disabled={task.busy}
              className={decision === "cancel" ? "danger" : "primary"}
            >
              {task.busy
                ? "Сохраняем…"
                : confirm
                  ? "Подтвердить завершение"
                  : "Сохранить действие"}
            </button>
            {confirm && (
              <button
                type="button"
                className="secondary"
                onClick={() => setConfirm(false)}
              >
                Вернуться
              </button>
            )}
          </div>
        </div>
      </form>
    </section>
  );
}
