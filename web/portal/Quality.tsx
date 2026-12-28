import { useState } from "react";
import { Pilot } from "./Pilot";
import { useCompany } from "../company";
import { Download, Printer, ReceiptText, ChartColumn } from "lucide-react";
import { type PageProps, useResource, number, percent } from "./api";
import { Heading, Metric, Reload, Wait, Problem } from "./common";
import { display, type Unit, useUnit } from "./money";
import {
  variants,
  meanCost,
  costs,
  exportMonth,
  type Statement,
} from "./month";

function Finance({ data, unit }: { data: Statement; unit?: Unit | null }) {
  const bill = data.invoice;
  const total = costs(data);
  const pilot = data.groups.filter((g) => g.arm !== "standard");
  const pending = pilot.reduce((n, g) => n + g.solved - g.mature, 0);
  return (
    <div className="monthly-grid">
      <section className="panel">
        <h2>
          <ReceiptText />
          Расчёт обслуживания
        </h2>
        <div className="monthly-total">
          <strong>{display(bill.total_minor_exact, unit)}</strong>
          <small>{unit?.code ?? "мин. ден. ед."}</small>
        </div>
        <div className="monthly-label">
          <b>
            {number(bill.billable)} × {display(bill.line_minor, unit)} за линию
          </b>
          <span>+ {display(bill.setup_minor, unit)} за подключение</span>
        </div>
        <progress
          aria-label="Использован лимит по линиям"
          value={bill.billable}
          max={bill.cap || 1}
        />
        <small>
          {bill.cap === 0
            ? "Лимит оплаты по линиям равен нулю."
            : bill.active > bill.cap
              ? "Сверх лимита без доплаты · " + number(bill.active - bill.cap)
              : "До лимита · " + number(bill.cap - bill.billable)}
        </small>
        <p>
          {bill.frozen
            ? "Тариф на этот месяц зафиксирован."
            : "Первой привязки ещё нет. Показаны текущие ставки."}{" "}
          Отменено привязок · {number(bill.cancellations)}. Повторные отчёты по
          линии не увеличивают её стоимость. Платёж не выполняется.
        </p>
      </section>
      <section className="panel">
        <h2>
          <ChartColumn />
          Затраты на поддержку
        </h2>
        <div className="monthly-total">
          <strong>{display(total.amount, unit)}</strong>
          <small>{unit?.code ?? "мин. ден. ед."}</small>
        </div>
        <dl>
          <div>
            <dt>Операторы и выезды</dt>
            <dd>{display(total.staff, unit)}</dd>
          </div>
          <div>
            <dt>Инфраструктура</dt>
            <dd>{display(total.infrastructure, unit)}</dd>
          </div>
          <div>
            <dt>Установка клиента</dt>
            <dd>{display(total.install, unit)}</dd>
          </div>
        </dl>
        <small>
          {number(total.minutes)} мин. работы · выездов {number(total.visits)}
        </small>
        {total.zero > 0 && (
          <p>
            Проверьте полноту затрат. С нулевыми расходами ·{" "}
            {number(total.zero)} из {number(total.cases)}.
          </p>
        )}
      </section>
      <section className="panel">
        <h2>Как читать итоги пилота</h2>
        <p>
          {pilot.length === 0
            ? "В этом месяце нет обращений пилота."
            : pilot.length < 2
              ? "Доступна одна группа. Для сравнения нужны обе."
              : data.savings === null
                ? "Для сравнения нужны решения в обеих группах и расходы в группе обычной помощи."
                : "Сравниваем затраты на одно решение с обычной помощью."}
        </p>
        <p>
          {pending > 0
            ? "Окно наблюдения ещё открыто у " +
              number(pending) +
              " решённых заявок. "
            : ""}
          Повторы считаются за семь дней после закрытия.
        </p>
        <p>
          Перед выводами о выгоде проверьте сопоставимость групп, долю
          нерешённых обращений и полноту затрат.
        </p>
      </section>
    </div>
  );
}

export function Quality({ api }: PageProps) {
  const { current } = useCompany();
  const money = useUnit(api);
  const unit = money.data?.unit;
  const lab =
    current?.site.organization === "lab" &&
    current.site.service.startsWith("http://");
  const [month, select] = useState(() => new Date().toISOString().slice(0, 7));
  const task = useResource<Statement>(
    api,
    "quality/monthly?period=" + month + "-01",
  );
  const data = task.data?.period === month + "-01" ? task.data : undefined;
  const bill = data?.invoice;
  return (
    <div className="monthly">
      {lab && (
        <p className="notice">
          Учебные данные. Показатели этого стенда нельзя использовать для оценки
          реальной экономии.
        </p>
      )}
      <Heading
        name="Качество поддержки"
        subtitle={
          data
            ? "Месяц " +
              month +
              " · данные на " +
              new Date(data.as_of).toLocaleString("ru-RU", {
                timeZone: "UTC",
                dateStyle: "medium",
                timeStyle: "short",
              }) +
              " UTC"
            : "Обращения и обслуживание за календарный месяц UTC"
        }
      >
        <label className="period">
          Месяц
          <input
            type="month"
            min="2020-01"
            max="2099-12"
            required
            value={month}
            onChange={(e) => {
              if (e.target.validity.valid) select(e.target.value);
            }}
          />
        </label>
        <Reload
          task={{
            busy: task.busy || money.busy,
            load: () => {
              void task.load();
              void money.load();
            },
          }}
        />
        <button
          className="primary"
          disabled={!data || task.busy || money.busy}
          onClick={() => data && exportMonth(data, unit)}
        >
          <Download />
          Скачать CSV
        </button>
        <button
          className="secondary"
          disabled={!data || task.busy || money.busy}
          onClick={() => window.print()}
        >
          <Printer />
          Печать
        </button>
      </Heading>
      {money.error && (
        <Problem
          text="Единица расчёта недоступна. Показываем суммы в минимальных единицах."
          retry={money.load}
        />
      )}
      {!data || !bill ? (
        <Wait task={task} />
      ) : (
        <>
          <section className="metrics">
            <Metric
              name="Активные линии"
              value={number(bill.active)}
              detail={"Успешных привязок · " + number(bill.services)}
            />
            <Metric
              name="Линий к оплате"
              value={number(bill.billable)}
              detail={"Лимит линий · " + number(bill.cap)}
            />
            <Metric
              name="Снижение стоимости"
              value={percent(data.savings)}
              detail="Цель пилота · от 10%"
            />
            <Metric
              name="Изменение повторов"
              value={
                data.repeat_delta === null
                  ? "Нет данных"
                  : number(data.repeat_delta * 100) + " п. п."
              }
              detail="За 7 дней · цель без роста"
            />
          </section>
          <Finance data={data} unit={unit} />
          <section className="panel">
            <h2>Результаты по типу помощи</h2>
            <p>
              В расчёте повторов участвуют только заявки с полным семидневным
              окном. Неопределённость считаем по доступным первым отчётам.
            </p>
            {!data.groups.length ? (
              <div className="empty small">За этот месяц обращений нет.</div>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      {[
                        "Группа",
                        "Решено",
                        "С выездом",
                        "Повторы за 7 дней",
                        "Неопределённость",
                        "Проверено замером",
                        "Расходы на решение",
                      ].map((x) => (
                        <th key={x}>{x}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.groups.map((g) => (
                      <tr key={g.arm}>
                        <th scope="row">{variants[g.arm]}</th>
                        <td>
                          {g.solved} из {g.cases}
                        </td>
                        <td>{g.visits}</td>
                        <td>
                          {percent(g.repeat_rate)}
                          <small>
                            {g.repeats} из {g.mature}
                          </small>
                        </td>
                        <td>
                          {percent(g.unknown_rate)}
                          <small>
                            {g.uncertain} из {g.measured}
                          </small>
                        </td>
                        <td>
                          {percent(g.confirmed_rate)}
                          <small>
                            {g.confirmed} из {g.solved}
                          </small>
                        </td>
                        <td>{meanCost(g, unit)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <small>
              Затраты включают работу оператора, выезды, инфраструктуру и
              установку клиента. В столбце «С выездом» указано число заявок.
              {unit
                ? "Суммы в " +
                  unit.code +
                  ". Среднее включает дробные части минимальной единицы."
                : "Суммы в минимальных денежных единицах."}
            </small>
          </section>
          <Pilot
            key={data.period}
            data={data}
            unit={unit ?? null}
            lab={lab}
            busy={task.busy || money.busy || !!money.error}
          />
        </>
      )}
    </div>
  );
}
