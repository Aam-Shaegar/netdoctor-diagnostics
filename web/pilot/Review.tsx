import {
  ChartNoAxesColumn,
  Check,
  Minus,
  ArrowUpRight,
  CalendarCheck2,
  Coins,
} from "lucide-react";
import { display } from "../portal/money";
import { ratio, results, type Snapshot } from "./math";
import "./review.css";

const count = (n: number) => n.toLocaleString("ru-RU");
function marker(value: boolean | null) {
  return value === null ? <Minus /> : value ? <Check /> : <ArrowUpRight />;
}
function mean(value: bigint, count: number, digits: number) {
  if (!count) return "Нет решений";
  const n = BigInt(count);
  const x = (value * 100n + n / 2n) / n;
  const fraction = (x % 100n).toString().padStart(2, "0").replace(/0+$/, "");
  const amount = display(
    (x / 100n).toString() + (fraction ? "," + fraction : ""),
    { code: "", digits },
  );
  return amount;
}
export function Review({ report }: { report: Snapshot }) {
  const r = results(report);
  const { usual: u, assisted: a } = report.groups;
  const digits = report.unit?.digits ?? 0;
  const unit = report.unit?.code ?? "мин. ден. ед.";
  const assisted = BigInt(a.cost) + BigInt(report.extra);
  const usual = BigInt(u.cost);
  const x = usual * BigInt(a.solved);
  const y = assisted * BigInt(u.solved);
  const max = x > y ? x : y;
  const reserve = r.reserve;
  const fmt = (n: bigint) => display(n, report.unit) + " " + unit;
  const seen = (n: number, total: number) =>
    total ? ratio(BigInt(n), BigInt(total)) + "%" : "—";
  const rows = [
    ["Обычная помощь", usual, u.solved, x],
    ["С приложением", assisted, a.solved, y],
  ] as const;
  return (
    <section className="pilot-review" aria-label="Расчёт целей">
      <div className="pilot-average">
        <h2>
          <ChartNoAxesColumn /> Стоимость решения <span>{unit}</span>
        </h2>
        {rows.map(([name, total, solved, width]) => (
          <div className="pilot-bar" key={name}>
            <div>
              {name}
              <strong>{mean(total, solved, digits)}</strong>
            </div>
            <progress
              aria-label={name + " · доля от большей стоимости"}
              max={10000}
              value={max ? Number((width * 10000n) / max) : 0}
            />
          </div>
        ))}
        <small>
          Затраты всей группы делятся на число решений. Дополнительные расходы
          входят только во вторую группу.
        </small>
      </div>
      <div className="pilot-tests">
        <article data-met={String(r.costMet)}>
          <div className="pilot-kicker">
            <Coins />
            Снижение стоимости
          </div>
          <strong data-metric="saving">
            {r.saving === null ? "Нет данных" : r.saving + "%"}
          </strong>
          <span>
            {marker(r.costMet)}
            {r.costMet === null
              ? "Нужна база"
              : r.costMet
                ? "От 10%"
                : "Ниже 10%"}
          </span>
        </article>
        <article data-met={String(r.repeatsMet)}>
          <div className="pilot-kicker">
            <CalendarCheck2 />
            Повторы за 7 дней
          </div>
          <strong data-metric="delta">
            {r.delta === null ? "Нет данных" : r.delta + " п. п."}
          </strong>
          <span>
            {marker(r.repeatsMet)}
            {r.repeatsMet === null
              ? "Ждём наблюдений"
              : r.repeatsMet
                ? "Без роста"
                : "Есть рост"}
          </span>
        </article>
      </div>
      <div className="pilot-readout">
        <div>
          <b>
            {reserve === null
              ? "Предел расходов не определён"
              : reserve < 0n
                ? "Нужно сократить расходы"
                : reserve === 0n
                  ? "Резерва на доплату нет"
                  : "Запас до порога 10%"}
          </b>
          {reserve !== null && (
            <strong data-metric="room">
              {fmt(reserve < 0n ? -reserve : reserve)}
            </strong>
          )}
          <small>
            {reserve === null
              ? "Для сравнения нужны решения в обеих группах и ненулевая стоимость обычной помощи."
              : "Сумма по всей группе с приложением при текущем количестве решений. Расчёт порога идёт без округления средних."}
          </small>
        </div>
        <div>
          <b>Доля повторных обращений</b>
          <div className="pilot-repeat">
            <span>Обычная помощь</span>
            <strong>{seen(u.repeats, u.mature)}</strong>
          </div>
          <div className="pilot-repeat">
            <span>С приложением</span>
            <strong>{seen(a.repeats, a.mature)}</strong>
          </div>
          <small>
            Учитываются только решения после полных семи дней наблюдения.
            Изменение указано в процентных пунктах.
          </small>
        </div>
      </div>
      {(r.open > 0 || r.pending > 0 || r.zero > 0 || r.repeatsMet === null) && (
        <div className="pilot-attention">
          <b>Проверьте полноту данных</b>
          {r.open > 0 && (
            <p>
              Остались открытыми {count(r.open)}. Расходы по ним уже включены в
              итог.
            </p>
          )}
          {r.pending > 0 && (
            <p>
              Ещё не закончилась неделя наблюдений для {count(r.pending)}{" "}
              решений.
            </p>
          )}
          {r.zero > 0 && (
            <p>
              Число обращений без затрат — {count(r.zero)}. Уточните, все ли
              действия учтены.
            </p>
          )}
          {r.repeatsMet === null && (
            <p>
              Для оценки повторов нужны завершённые наблюдения в обеих группах.
            </p>
          )}
        </div>
      )}
    </section>
  );
}
