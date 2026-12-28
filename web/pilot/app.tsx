import { useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  FileUp,
  FilePlus2,
  Pencil,
  Download,
  Printer,
  FlaskConical,
  BadgeInfo,
  LockKeyhole,
} from "lucide-react";
import { saveJSON } from "../portal/export";
import { decode, arms, type Arm, type Snapshot } from "./math";
import {
  asForm,
  parse,
  rows,
  major,
  blank,
  example,
  type Fields,
} from "./inputs";
import { Review } from "./Review";
import { Fee } from "./Fee";
import "../shared.css";
import "./style.css";

const caption = { usual: "Обычная помощь", assisted: "С приложением" };
type Origin = "example" | "scenario" | "lab" | "monthly";

function Calculator() {
  const [values, set] = useState<Fields>(() => asForm(example));
  const [origin, source] = useState<Origin>("example");
  const [frozen, lock] = useState<Snapshot>();
  const [failure, warn] = useState("");
  const [notice, inform] = useState("");
  const [reading, read] = useState(false);
  const [changed, touch] = useState(false);
  const [session, start] = useState(0);
  const opener = useRef<HTMLInputElement>(null);
  const parsed = parse(values);
  const error = "field" in parsed ? parsed : undefined;
  const report = frozen ?? ("field" in parsed ? null : parsed);
  const editable = !frozen;
  const unit = values.code
    ? { code: values.code, digits: values.digits }
    : null;
  const money = values.code || "мин. ден. ед.";
  const title = {
    example: "Учебный пример",
    scenario: "Свой сценарий",
    lab: "Учебный срез",
    monthly: "Срез из файла",
  }[origin];
  const replace = (next: Snapshot, kind: Origin) => {
    if (
      changed &&
      !window.confirm(
        "Заменить введённые значения? Сохранённые файлы останутся на компьютере.",
      )
    )
      return;
    set(asForm(next));
    source(kind);
    warn("");
    touch(false);
    inform("");
    lock(kind === "monthly" || kind === "lab" ? next : undefined);
    start((n) => n + 1);
  };
  function edit(changes: Partial<Fields>) {
    if (frozen || reading) return;
    warn("");
    inform("");
    touch(true);
    source("scenario");
    set({ ...values, ...changes });
  }
  async function load(file?: File) {
    if (!file || reading) return;
    read(true);
    warn("");
    inform("");
    try {
      if (!file.size || file.size > 8192) throw Error();
      const next = decode(
        new TextDecoder("utf-8", { fatal: true }).decode(
          await file.arrayBuffer(),
        ),
      );
      replace(next, next.source);
    } catch {
      warn(
        "Не удалось открыть срез или сценарий. Выберите неизменённый файл pilot.v1 размером до 8 КБ. Текущие числа сохранены на экране.",
      );
    } finally {
      read(false);
    }
  }
  function save() {
    if (!report || !editable || reading) return;
    saveJSON("netdoctor-scenario.json", report);
    inform(
      "Расчёт передан браузеру для сохранения. Файл содержит коммерческие показатели.",
    );
    touch(false);
  }
  function field(arm: Arm, key: keyof Fields[Arm], label: string) {
    const name = arm + "-" + key;
    return (
      <div key={arm} className="pc-data">
        <input
          type="text"
          name={name}
          aria-label={caption[arm] + " · " + label}
          aria-invalid={error?.field === name}
          inputMode={key === "cost" ? "decimal" : "numeric"}
          autoComplete="off"
          maxLength={36}
          readOnly={!editable}
          value={values[arm][key]}
          onChange={(e) =>
            edit({ [arm]: { ...values[arm], [key]: e.target.value } })
          }
        />
        <span className="pc-only-print">{values[arm][key]}</span>
      </div>
    );
  }
  const status = frozen
    ? frozen.month +
      " · " +
      frozen.instant!.slice(0, 16).replace("T", " ") +
      " UTC"
    : "";
  return (
    <>
      <header className="pc-header">
        <div className="frame">
          <div className="pc-ident">
            <Activity />
            NetDoctor
          </div>
          <span className="pc-local">
            <LockKeyhole />
            Без подключения
          </span>
          <div className="buttons">
            <input
              type="file"
              id="open-report"
              ref={opener}
              hidden
              accept=".json,application/json"
              onChange={(e) => {
                void load(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
            <button
              className="secondary"
              disabled={reading}
              onClick={() => opener.current?.click()}
            >
              <FileUp />
              Открыть файл
            </button>
            <button
              className="secondary"
              disabled={!report || reading}
              onClick={() => window.print()}
            >
              <Printer />
              Печать
            </button>
            {editable ? (
              <button
                className="primary"
                disabled={!report || reading}
                onClick={save}
              >
                <Download />
                Сохранить
              </button>
            ) : (
              <button
                className="primary"
                disabled={reading}
                onClick={() =>
                  replace(
                    {
                      ...frozen,
                      source: "scenario",
                      instant: null,
                      month: null,
                    },
                    "scenario",
                  )
                }
              >
                <Pencil />
                Изменить копию
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="frame pc-body">
        <div className="pc-intro">
          <div>
            <h1>Экономика пилота</h1>
            <p>
              Сравните затраты на решение и повторные обращения за семь дней.
            </p>
          </div>
          <div className="buttons">
            <button
              disabled={reading}
              onClick={() => replace(example, "example")}
            >
              <FlaskConical />
              Пример
            </button>
            <button
              disabled={reading}
              onClick={() => replace(blank, "scenario")}
            >
              <FilePlus2 />С нуля
            </button>
          </div>
        </div>
        {failure && <p role="alert">{failure}</p>}
        {notice && <p role="status">{notice}</p>}
        <div className="pc-layout">
          <fieldset
            className="pc-sheet"
            disabled={reading}
            aria-label="Исходные данные"
          >
            <div className="pc-heading">
              <h2>Две группы</h2>
              <span>{title}</span>
            </div>
            {frozen ? (
              <p className="pc-message">
                <LockKeyhole />
                {status}. Показатели из файла открыты для чтения. Происхождение
                файла проверьте отдельно.
              </p>
            ) : (
              <p className="pc-message">
                <BadgeInfo />
                {origin === "example"
                  ? "Все цифры вымышлены. Меняйте их или откройте срез из кабинета руководителя."
                  : "Это оценка по вашим допущениям. Возьмите сопоставимые обращения за один период."}
              </p>
            )}
            <div className="pc-currency">
              {editable ? (
                <>
                  <label>
                    Код единицы
                    <input
                      name="currency"
                      value={values.code}
                      maxLength={3}
                      placeholder="Нет"
                      autoComplete="off"
                      aria-invalid={error?.field === "code"}
                      onChange={(e) =>
                        edit({ code: e.target.value.toUpperCase() })
                      }
                    />
                  </label>
                  <label>
                    После запятой
                    <select
                      name="digits"
                      value={values.digits}
                      onChange={(e) => edit({ digits: Number(e.target.value) })}
                    >
                      {[0, 1, 2, 3, 4].map((n) => (
                        <option key={n}>{n}</option>
                      ))}
                    </select>
                  </label>
                  <small>Без пересчёта валют</small>
                </>
              ) : (
                <span>Суммы в {money}</span>
              )}
            </div>
            <div className="pc-only-print">
              Суммы в {money} · знаков после запятой {values.digits}
            </div>
            <div className="pc-row pc-row-head">
              <b>Показатель</b>
              <b>{caption.usual}</b>
              <b>{caption.assisted}</b>
            </div>
            {rows.map(([key, label, description]) => (
              <div className="pc-row" key={key}>
                <div>
                  <b>
                    {label}
                    {key === "cost" ? " · " + money : ""}
                  </b>
                  <small>{description}</small>
                </div>
                {arms.map((a) => field(a, key, label))}
              </div>
            ))}
            <div className="pc-extra">
              <label htmlFor="extra">Доплата за приложение · {money}</label>
              <input
                id="extra"
                name="extra"
                type="text"
                inputMode="decimal"
                value={values.extra}
                maxLength={36}
                autoComplete="off"
                readOnly={!editable}
                aria-invalid={error?.field === "extra"}
                onChange={(e) => edit({ extra: e.target.value })}
              />
              <span className="pc-only-print">{values.extra}</span>
              <small>
                Только расходы, которые ещё не учтены в группе с приложением.
                Если всё включено, оставьте ноль.
              </small>
            </div>
            {editable && (
              <Fee
                key={session}
                unit={unit}
                apply={(fee) => {
                  if (
                    BigInt((values.extra || "0").replace(/\D/g, "") || "0") !==
                      0n &&
                    !window.confirm("Заменить доплату суммой по тарифу?")
                  )
                    return;
                  edit({ extra: major(fee.toString(), values.digits) });
                }}
              />
            )}
          </fieldset>
          {report ? (
            <Review report={report} />
          ) : (
            <div className="pc-fault" role="alert">
              <BadgeInfo />
              <h2>Проверьте ввод</h2>
              <p>
                {error?.field.startsWith("usual-")
                  ? "Обычная помощь. "
                  : error?.field.startsWith("assisted-")
                    ? "С приложением. "
                    : ""}
                {error?.message}
              </p>
              <button
                className="secondary"
                onClick={() =>
                  document.getElementsByName(error!.field)[0]?.focus()
                }
              >
                К полю
              </button>
            </div>
          )}
        </div>
        <p className="pc-limit">
          Пороги сравниваются по точным суммам и долям. Совпадение с целями в
          расчёте само по себе не подтверждает эффект. Для вывода проверьте
          объём выборки, сопоставимость групп и полноту затрат.
        </p>
      </main>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<Calculator />);
