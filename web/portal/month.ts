import { saveFile } from "./export";

export const variants = {
  assisted: "С приложением",
  usual: "Обычная помощь",
  standard: "Вне пилота",
};
export interface Group {
  arm: keyof typeof variants;
  cases: number;
  solved: number;
  visits: number;
  mature: number;
  repeats: number;
  measured: number;
  uncertain: number;
  confirmed: number;
  minutes: number;
  visit_count: number;
  zero_cost: number;
  cost_minor_exact: string;
  install_minor_exact: string;
  infrastructure_minor_exact: string;
  repeat_rate: number | null;
  unknown_rate: number | null;
  confirmed_rate: number | null;
}
export interface Statement {
  period: string;
  as_of: string;
  invoice: {
    active: number;
    billable: number;
    line_minor: number;
    setup_minor: number;
    total_minor_exact: string;
    frozen: boolean;
    services: number;
    cap: number;
    cancellations: number;
  };
  savings: number | null;
  repeat_delta: number | null;
  groups: Group[];
}

export function asMoney(amount: bigint | string) {
  return BigInt(amount).toLocaleString("ru-RU");
}

export function perSolved(group: Group) {
  if (!group.solved) return null;
  const n = BigInt(group.solved);
  const cents = (BigInt(group.cost_minor_exact) * 100n + n / 2n) / n;
  const fraction = (cents % 100n)
    .toString()
    .padStart(2, "0")
    .replace(/0+$/, "");
  return (cents / 100n).toString() + (fraction ? "," + fraction : "");
}

export function meanCost(group: Group) {
  const average = perSolved(group);
  if (average === null) return "Нет данных";
  const [major, fraction] = average.split(",");
  return asMoney(major) + (fraction ? "," + fraction : "");
}

export function costs(d: Statement) {
  const amount = d.groups.reduce((n, g) => n + BigInt(g.cost_minor_exact), 0n);
  const infrastructure = d.groups.reduce(
    (n, g) => n + BigInt(g.infrastructure_minor_exact),
    0n,
  );
  const install = d.groups.reduce(
    (n, g) => n + BigInt(g.install_minor_exact),
    0n,
  );
  return {
    amount,
    infrastructure,
    install,
    staff: amount - infrastructure - install,
    zero: d.groups.reduce((n, g) => n + g.zero_cost, 0),
    cases: d.groups.reduce((n, g) => n + g.cases, 0),
    minutes: d.groups.reduce((n, g) => n + g.minutes, 0),
    visits: d.groups.reduce((n, g) => n + g.visit_count, 0),
  };
}

export function exportMonth(data: Statement) {
  const bill = data.invoice;
  const total = costs(data);
  const period = data.period.slice(0, 7);
  if (!/^[0-9]{4}-[0-9]{2}$/.test(period)) throw Error();
  const generated = new Date(data.as_of).toISOString();
  const fields = [
    ["Месяц UTC", "Срез UTC", "Раздел", "Показатель", "Значение", "Единица"],
  ];
  function add(
    section: string,
    name: string,
    n: bigint | number | string | null,
    unit: string,
  ) {
    const v = n === null ? "" : String(n);
    if (!/^(?:-?[0-9]+(?:,[0-9]+)?)?$/.test(v)) throw Error();
    fields.push([period, generated, section, name, v, unit]);
  }
  const ratio = (n: number | null) =>
    n === null ? null : (n * 100).toFixed(4).replace(".", ",");
  const minor = "мин. ден. ед.";
  const service = "Обслуживание";
  add(service, "Успешные привязки", bill.services, "события");
  add(service, "Отменённые привязки", bill.cancellations, "события");
  add(service, "Активные линии", bill.active, "линии");
  add(service, "Лимит", bill.cap, "линии");
  add(service, "К оплате", bill.billable, "линии");
  add(service, "За линию", bill.line_minor, minor);
  add(service, "Подключение", bill.setup_minor, minor);
  add(service, "Итого", bill.total_minor_exact, minor);
  add(service, "Тариф зафиксирован", Number(bill.frozen), "1 да 0 нет");
  add("Затраты", "Всего", total.amount, minor);
  add("Затраты", "Операторы и выезды", total.staff, minor);
  add("Затраты", "Инфраструктура", total.infrastructure, minor);
  add("Затраты", "Установка", total.install, minor);
  add("Пилот", "Снижение стоимости", ratio(data.savings), "%");
  add("Пилот", "Изменение повторов", ratio(data.repeat_delta), "п. п.");
  for (const group of data.groups) {
    const v = variants[group.arm];
    add(v, "Обращения", group.cases, "шт.");
    add(v, "Решено", group.solved, "шт.");
    add(v, "С нулевыми расходами", group.zero_cost, "шт.");
    add(v, "Работа операторов", group.minutes, "минуты");
    add(v, "Заявки с выездом", group.visits, "шт.");
    add(v, "Все выезды", group.visit_count, "шт.");
    add(v, "Завершено окно наблюдения", group.mature, "шт.");
    add(v, "Повторы за семь дней", group.repeats, "шт.");
    add(v, "Повторы за семь дней", ratio(group.repeat_rate), "%");
    add(v, "Есть замеры", group.measured, "шт.");
    add(v, "Неопределённость", group.uncertain, "шт.");
    add(v, "Неопределённость", ratio(group.unknown_rate), "%");
    add(v, "Подтверждено замером", group.confirmed, "шт.");
    add(v, "Подтверждено замером", ratio(group.confirmed_rate), "%");
    add(v, "Инфраструктура", group.infrastructure_minor_exact, minor);
    add(v, "Установка", group.install_minor_exact, minor);
    add(v, "Всего затрат", group.cost_minor_exact, minor);
    add(v, "Расходы на решение", perSolved(group), minor);
  }
  const csv =
    fields
      .map((row) =>
        row.map((field) => '"' + field.replaceAll('"', '""') + '"').join(";"),
      )
      .join("\r\n") + "\r\n";
  saveFile(
    "netdoctor-" + period + ".csv",
    new Blob(["\uFEFF", csv], { type: "text/csv;charset=utf-8" }),
  );
}
