import { useState } from "react";
import { type PageProps, useResource, number, percent } from "./api";
import { Heading, Metric, Reload, Wait } from "./common";

const variants = {
  assisted: "С приложением",
  usual: "Обычная помощь",
  standard: "Вне пилота",
};
interface Group {
  arm: keyof typeof variants;
  cases: number;
  solved: number;
  visits: number;
  mature: number;
  repeats: number;
  measured: number;
  uncertain: number;
  confirmed: number;
  cost_per_solved: number | null;
  repeat_rate: number | null;
  unknown_rate: number | null;
  confirmed_rate: number | null;
}
interface Data {
  invoice: {
    active: number;
    billable: number;
    line_minor: number;
    setup_minor: number;
    total_minor: number;
    services: number;
    cap: number;
    cancellations: number;
  };
  savings: number | null;
  repeat_delta: number | null;
  groups: Group[];
}
export function Quality({ api }: PageProps) {
  const [month, select] = useState(() => new Date().toISOString().slice(0, 7));
  const task = useResource<Data>(api, "quality?period=" + month + "-01");
  const data = task.data;
  const bill = data?.invoice;
  return (
    <>
      <Heading
        name="Качество поддержки"
        subtitle="Группы обращений и расчёт за календарный месяц UTC"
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
              name="К оплате"
              value={number(bill.billable)}
              detail={"Предел по договору · " + number(bill.cap)}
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
                        "Выезды",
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
                        <td>
                          {g.cost_per_solved === null
                            ? "Нет данных"
                            : number(g.cost_per_solved)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <small>
              Затраты включают работу оператора, выезды, инфраструктуру и
              установку клиента. Показаны минимальные денежные единицы договора.
            </small>
          </section>
          <section className="panel">
            <h2>Расчёт обслуживания</h2>
            <div className="withbutton total">
              <p>
                {number(bill.billable)} × {number(bill.line_minor)} за линию +{" "}
                {number(bill.setup_minor)} за подключение
              </p>
              <strong>{number(bill.total_minor)} мин. ден. ед.</strong>
            </div>
            <small>
              Отменено событий · {bill.cancellations}. Повторные привязки по
              линии не увеличивают её стоимость. Платёж не выполняется.
            </small>
          </section>
        </>
      )}
    </>
  );
}
