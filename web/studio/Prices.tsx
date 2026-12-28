import { useState } from "react";
import { Calculator, Check, ShieldCheck } from "lucide-react";
import {
  numeric,
  type Inputs,
  type Values,
  numberFormat,
} from "../portal/policy";
import { type Unit, display, amountWithUnit } from "../portal/money";
import { previewTotal, unitLabel } from "../template";
import { fields, blank } from "./terms";

export function Prices({
  form,
  unit,
  edit,
  denominate,
}: {
  form: Inputs;
  unit: Unit | null;
  edit: (fields: Inputs) => void;
  denominate: (unit: Unit | null, form: Inputs) => void;
}) {
  const [reset, setReset] = useState(false);
  const locked = numeric.some(
    ([k]) => k.endsWith("_minor") && !/^0+([,.]0+)?$/.test(form[k]),
  );
  const unitChange = (next: Unit | null) => {
    const data = fields(blank, next);
    denominate(next, {
      ...form,
      setup_minor: data.setup_minor,
      line_minor: data.line_minor,
      minute_minor: data.minute_minor,
      visit_minor: data.visit_minor,
    });
  };
  return (
    <fieldset className="studio-fields">
      <legend>Условия обслуживания</legend>
      <div className="studio-pair">
        {numeric.slice(0, 2).map(([key, title, min, max]) => (
          <label key={key}>
            {title}
            <input
              name={key}
              value={form[key]}
              maxLength={3}
              inputMode="numeric"
              onChange={(event) => edit({ ...form, [key]: event.target.value })}
            />
            <small>
              От {min} до {max}
            </small>
          </label>
        ))}
      </div>
      <h3>В чём вести расчёт</h3>
      <label className="check-line">
        <input
          type="checkbox"
          name="use_currency"
          disabled={locked}
          checked={unit !== null}
          onChange={(e) =>
            unitChange(e.target.checked ? { code: "", digits: 2 } : null)
          }
        />{" "}
        Указать код денежной единицы
      </label>
      {unit && (
        <div className="studio-pair">
          <label>
            Три латинские буквы
            <input
              name="code"
              autoComplete="off"
              disabled={locked}
              maxLength={3}
              placeholder="Например, RUB"
              value={unit.code}
              onChange={(e) =>
                unitChange({
                  ...unit,
                  code: e.target.value.toUpperCase().slice(0, 3),
                })
              }
            />
          </label>
          <label>
            Знаков после запятой
            <select
              name="digits"
              disabled={locked}
              value={unit.digits}
              onChange={(e) =>
                unitChange({ ...unit, digits: Number(e.target.value) })
              }
            >
              {[0, 1, 2, 3, 4].map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </label>
        </div>
      )}
      <p className="hint">
        В кабинете код и шаг должны совпасть. Единицу для всех периодов
        администратор закрепляет отдельно.
      </p>
      {locked &&
        (reset ? (
          <div className="price-reset">
            <p>
              Смена единицы очистит четыре ставки в этом черновике. Сроки и
              лимит сохранятся.
            </p>
            <div>
              <button
                type="button"
                className="danger"
                onClick={() => {
                  unitChange(unit);
                  setReset(false);
                }}
              >
                Очистить ставки
              </button>
              <button
                type="button"
                className="secondary"
                onClick={() => setReset(false)}
              >
                Отмена
              </button>
            </div>
          </div>
        ) : (
          <button
            type="button"
            className="text-button"
            onClick={() => setReset(true)}
          >
            Сменить единицу
          </button>
        ))}
      <h3>Лимит и ставки</h3>
      <p className="hint">
        {unit
          ? "Вводите суммы в выбранной единице. Шаг " + display(1, unit) + "."
          : "Используйте целые числа в минимальных денежных единицах."}
      </p>
      <fieldset
        className="studio-pair"
        disabled={Boolean(unit && !/^[A-Z]{3}$/.test(unit.code))}
      >
        {numeric.slice(2).map(([key, title]) => (
          <label key={key}>
            {title}
            <input
              name={key}
              inputMode={
                key.endsWith("_minor") && unit?.digits ? "decimal" : "numeric"
              }
              maxLength={15}
              value={form[key]}
              onChange={(event) => edit({ ...form, [key]: event.target.value })}
            />
          </label>
        ))}
      </fieldset>
    </fieldset>
  );
}

export function Bill({ terms, unit }: { terms?: Values; unit: Unit | null }) {
  const [active, setActive] = useState("100");
  const valid = /^[0-9]{1,10}$/.test(active);
  const count = BigInt(valid ? active : 0);
  const bill = terms && valid ? previewTotal(terms, count) : null;
  return (
    <section className="studio-bill">
      <h3>
        <Calculator /> Пример первого месяца
      </h3>
      <label>
        Уникальных активных линий
        <input
          name="lines"
          maxLength={10}
          value={active}
          inputMode="numeric"
          onChange={(e) => setActive(e.target.value)}
        />
      </label>
      {terms && bill ? (
        <>
          <dl>
            <div>
              <dt>Линий к оплате с учётом лимита</dt>
              <dd>{numberFormat.format(bill.used)}</dd>
            </div>
            <div>
              <dt>Обслуживание</dt>
              <dd>{amountWithUnit(bill.monthly, unit)}</dd>
            </div>
            <div>
              <dt>Разовое подключение</dt>
              <dd>{amountWithUnit(bill.total - bill.monthly, unit)}</dd>
            </div>
          </dl>
          <div className="grand">
            <span>Итого</span>
            <strong aria-live="polite">
              {amountWithUnit(bill.total, unit)}
            </strong>
          </div>
          <small>
            {unitLabel(unit)}. Подключение включено при наличии активных линий.
            Затраты операторов и выездов учитываются отдельно.
          </small>
        </>
      ) : (
        <p role="status">Проверьте количество линий и условия.</p>
      )}
    </section>
  );
}

export function Review({ terms, unit }: { terms: Values; unit: Unit | null }) {
  return (
    <section className="studio-fields">
      <h2>Проверьте настройки</h2>
      <dl className="review-list">
        <div>
          <dt>Расчёты</dt>
          <dd>{unitLabel(unit)}</dd>
        </div>
        {numeric.map(([key, title]) => (
          <div key={key}>
            <dt>{title}</dt>
            <dd>
              {key.endsWith("_minor")
                ? amountWithUnit(terms[key], unit)
                : numberFormat.format(terms[key])}
            </dd>
          </div>
        ))}
      </dl>
      <h3>
        <Check /> Как применить файл
      </h3>
      <ol>
        <li>
          Сохраните шаблон и передайте его администратору компании по
          согласованному каналу.
        </li>
        <li>
          В кабинете откройте «Запуск», затем «Настроить из файла». Сравните
          прежние и новые значения.
        </li>
        <li>
          Проверьте адрес и код компании. Подтвердите публикацию в кабинете.
        </li>
      </ol>
      <p className="studio-notice">
        <ShieldCheck />В файл попадут оформление, контакты, сроки и тарифы.
        Серверы, права доступа и подключённые системы задаются отдельно.
      </p>
    </section>
  );
}
