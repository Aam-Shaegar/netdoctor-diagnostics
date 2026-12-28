import { useState, useRef } from "react";
import { Calculator, FileUp } from "lucide-react";
import { previewTotal, readTemplate, sameUnit, unitLabel } from "../template";
import { display, type Unit } from "../portal/money";
import type { Values } from "../portal/policy";

type Offer = { terms: Values; unit: Unit | null };

export function Fee({
  unit,
  apply,
}: {
  unit: Unit | null;
  apply: (value: bigint) => void;
}) {
  const [offer, select] = useState<Offer>();
  const [count, change] = useState("");
  const [first, toggle] = useState(false);
  const [busy, read] = useState(false);
  const [error, warn] = useState("");
  const file = useRef<HTMLInputElement>(null);
  const n = /^[0-9]{1,15}$/.test(count) ? BigInt(count) : null;
  const price = offer && n !== null ? previewTotal(offer.terms, n) : null;
  const fee = price ? (first ? price.total : price.monthly) : null;
  const compatible = offer && sameUnit(offer.unit, unit);
  async function load(source?: File) {
    if (!source || busy) return;
    warn("");
    select(undefined);
    read(true);
    try {
      const t = await readTemplate(source);
      select({ unit: t.unit, terms: t.terms });
    } catch {
      warn("Нужен шаблон setup.v1 из конструктора компании.");
    } finally {
      read(false);
    }
  }
  return (
    <details className="pc-fee">
      <summary>
        <Calculator />
        Посчитать по тарифу компании
      </summary>
      <p>
        Откройте настройки компании. Калькулятор возьмёт только тарифы и единицу
        расчёта. Выберите линии, относящиеся к группе с приложением.
      </p>
      <input
        type="file"
        id="open-fee"
        ref={file}
        hidden
        accept=".json,application/json"
        onChange={(e) => {
          void load(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <button
        className="secondary"
        disabled={busy}
        onClick={() => file.current?.click()}
      >
        <FileUp />
        Открыть тариф
      </button>
      {error && <p role="alert">{error}</p>}
      {offer && (
        <div className="pc-fee-grid">
          <small>
            {unitLabel(offer.unit)} ·{" "}
            {display(offer.terms.line_minor, offer.unit)} за линию · лимит{" "}
            {offer.terms.monthly_cap.toLocaleString("ru-RU")}
          </small>
          <label>
            Уникальные активные линии
            <input
              type="text"
              inputMode="numeric"
              name="lines"
              maxLength={16}
              placeholder="0"
              value={count}
              onChange={(e) => change(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={first}
              onChange={(e) => toggle(e.target.checked)}
            />{" "}
            Учесть первое подключение при наличии линий
          </label>
          {count && n === null && (
            <p role="alert">Укажите целое число до 15 цифр.</p>
          )}
          {price && fee !== null && (
            <strong>
              Оплачиваемые линии — {price.used.toLocaleString("ru-RU")}. Сумма —{" "}
              {display(fee, offer.unit)} {offer.unit?.code ?? "мин. ден. ед."}
            </strong>
          )}
          {!compatible && (
            <p role="alert">
              У шаблона и сценария разные единицы. Проверьте код и число знаков.
              Пересчёт валют не выполняется.
            </p>
          )}
          <button
            className="secondary"
            disabled={!compatible || fee === null}
            onClick={() => fee !== null && compatible && apply(fee)}
          >
            Подставить вместо доплаты
          </button>
        </div>
      )}
    </details>
  );
}
