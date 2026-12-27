import { useState } from "react";
import { useCompany } from "../company";
import { Download, Printer, ReceiptText, ChartColumn } from "lucide-react";
import { type PageProps, useResource, number, percent } from "./api";
import { Heading, Metric, Reload, Wait } from "./common";
import {
  variants,
  meanCost,
  asMoney,
  costs,
  exportMonth,
  type Statement,
} from "./month";

function Finance({ data }: { data: Statement }) {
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
          <strong>{asMoney(bill.total_minor_exact)}</strong>
          <small>мин. ден. ед.</small>
        </div>
        <div className="monthly-label">
          <b>
            {number(bill.billable)} × {number(bill.line_minor)} за линию
          </b>
          <span>+ {number(bill.setup_minor)} за подключение</span>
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
          <strong>{asMoney(total.amount)}</strong>
          <small>мин. ден. ед.</small>
        </div>
        <dl>
          <div>
            <dt>Операторы и выезды</dt>
            <dd>{asMoney(total.staff)}</dd>
          </div>
          <div>
            <dt>Инфраструктура</dt>
            <dd>{asMoney(total.infrastructure)}</dd>
          </div>
          <div>
            <dt>Установка клиента</dt>
            <dd>{asMoney(total.install)}</dd>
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
        <Reload task={task} />
        <button
          className="primary"
          disabled={!data || task.busy}
          onClick={() => data && exportMonth(data)}
        >
          <Download />
          Скачать CSV
        </button>
        <button
          className="secondary"
          disabled={!data || task.busy}
          onClick={() => window.print()}
        >
          <Printer />
          Печать
        </button>
      </Heading>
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
          <Finance data={data} />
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
                        <td>{meanCost(g)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <small>
              Затраты включают работу оператора, выезды, инфраструктуру и
              установку клиента. В столбце «С выездом» указано число заявок.
              Суммы в минимальных денежных единицах.
            </small>
          </section>
        </>
      )}
    </div>
  );
}
