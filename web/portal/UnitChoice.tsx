import { useState } from "react";
import { Coins } from "lucide-react";
import { type API, time, useTask } from "./api";
import { Note, Problem, Wait } from "./common";
import { amountWithUnit, type useUnit } from "./money";

export function UnitChoice({
  api,
  revision,
  info,
  disabled,
  changed,
}: {
  api: API;
  revision: number;
  info: ReturnType<typeof useUnit>;
  disabled: boolean;
  changed: () => void;
}) {
  const [code, setCode] = useState("");
  const [digits, setDigits] = useState(2);
  const [confirm, setConfirm] = useState(false);
  const [success, setSuccess] = useState(false);
  const task = useTask();
  const choice = { code, digits };
  const per = 10 ** digits;
  const supported = /^[A-Z]{3}$/.test(code);
  const current = info.data?.unit;
  return (
    <section className="panel money-choice">
      <h2>
        <Coins />
        Единица расчёта
      </h2>
      {!info.data ? (
        <Wait task={info} />
      ) : current ? (
        <>
          {success && <Note>Единица сохранена. Суммы не изменились.</Note>}
          <div className="money-current">
            <strong>{current.code}</strong>
            <span>1000 → {amountWithUnit(1000, current)}</span>
          </div>
          <p>
            Действует для всех периодов. Выбрана {time(current.registered_at)}.
            Денежные значения вводятся в целых минимальных единицах.
          </p>
        </>
      ) : (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (!supported || task.busy || disabled) return;
            if (!confirm) {
              setConfirm(true);
              return;
            }
            const input = new FormData(e.currentTarget);
            if (input.get("unit-repeat") !== code || !input.has("unit-history"))
              return;
            void task.run(async () => {
              await api.put("accounting/unit", {
                ...choice,
                revision,
                minor_per_unit: per,
                all_periods: true,
              });
              changed();
              setSuccess(true);
              await info.load();
            });
          }}
        >
          <p>
            Выберите код и число знаков после запятой. До выбора показываем
            минимальные единицы без названия валюты.
          </p>
          <fieldset disabled={disabled || task.busy} className="money-form">
            <div>
              <label>
                Код из трёх букв
                <input
                  name="unit-code"
                  type="text"
                  autoComplete="off"
                  placeholder="Например, RUB"
                  required
                  pattern="[A-Z]{3}"
                  maxLength={3}
                  value={code}
                  readOnly={confirm}
                  onChange={(event) =>
                    setCode(
                      event.target.value
                        .replace(/[^a-zA-Z]/g, "")
                        .toUpperCase(),
                    )
                  }
                />
              </label>
              <label>
                Знаков
                <select
                  name="unit-digits"
                  disabled={confirm}
                  value={digits}
                  onChange={(event) => setDigits(Number(event.target.value))}
                >
                  {[0, 1, 2, 3, 4].map((n) => (
                    <option key={n}>{n}</option>
                  ))}
                </select>
              </label>
            </div>
            {supported && (
              <div className="money-example" role="status">
                <strong>12 345 → {amountWithUnit(12345, choice)}</strong>
                <small>
                  В одной {code} минимальных единиц · {per}
                </small>
              </div>
            )}
            {confirm && (
              <div className="money-check">
                <p>
                  Закрепите единицу один раз для всей истории компании.
                  Пересчёта сумм и обмена валюты не будет. Изменить выбор в
                  кабинете нельзя.
                </p>
                <label>
                  Повторите код {code}
                  <input
                    autoComplete="off"
                    required
                    name="unit-repeat"
                    maxLength={3}
                    pattern={code}
                  />
                </label>
                <label className="check">
                  <input type="checkbox" required name="unit-history" />
                  Проверил старые суммы и все ставки
                </label>
              </div>
            )}
            <Problem text={task.error} />
            <div className="buttons">
              <button
                className={confirm ? "primary" : "secondary"}
                disabled={!supported}
                type="submit"
              >
                {confirm ? "Закрепить единицу" : "Проверить единицу"}
              </button>
              {confirm && (
                <button
                  className="secondary"
                  type="button"
                  onClick={() => setConfirm(false)}
                >
                  Исправить
                </button>
              )}
            </div>
          </fieldset>
        </form>
      )}
    </section>
  );
}
