import { useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Download,
  FileUp,
  FileCheck2,
  ShieldCheck,
} from "lucide-react";
import { palettes, Wordmark, type Profile } from "../company";
import {
  readTemplate,
  fileName,
  type Template,
  sameUnit,
  unitLabel,
} from "../template";
import { amountWithUnit } from "./money";
import { numeric, numberFormat } from "./policy";
import { useResource, useTask, type API } from "./api";
import { Wait, Problem, Note } from "./common";
import { saveJSON } from "./export";
import "./templates.css";

type State = Pick<Template, "unit" | "terms"> & {
  organization: string;
  installation: string;
  profile_revision: number;
  policy_revision: number;
  profile: Profile | null;
};

function mark(profile: Profile | null) {
  return profile ? (
    <div data-palette={profile.palette} className="setup-sample">
      <Wordmark profile={profile} />
      <small>
        {profile.logo ? "Логотип" : "Сокращение"} · {palettes[profile.palette]}
      </small>
    </div>
  ) : null;
}

type Row = [string, ReactNode, ReactNode, boolean];

function differences(before: State, after: Template) {
  const { profile: a } = before;
  const { profile: b } = after;
  const rows: Row[] = [
    [
      "Вид на экране",
      mark(a),
      mark(b),
      a?.logo !== b.logo || a.palette !== b.palette,
    ],
  ];
  for (const [key, label] of [
    ["name", "Название"],
    ["initials", "Сокращение"],
    ["greeting", "Приветствие"],
    ["phone", "Телефон"],
    ["hours", "Часы работы"],
    ["support_url", "Поддержка"],
  ] as const) {
    const previous = a?.[key] || "";
    rows.push([label, previous, b[key], previous !== b[key]]);
  }
  rows.push([
    "Единица расчёта",
    unitLabel(before.unit),
    unitLabel(after.unit),
    !sameUnit(before.unit, after.unit),
  ]);
  for (const [key, label] of numeric) {
    const value = (x: Template | State) =>
      key.endsWith("_minor")
        ? amountWithUnit(x.terms[key], x.unit)
        : numberFormat.format(x.terms[key]);
    rows.push([
      label,
      value(before),
      value(after),
      before.terms[key] !== after.terms[key],
    ]);
  }
  return rows;
}

function Comparison({ rows }: { rows: Row[] }) {
  return (
    <table className="setup-diff" aria-label="Сравнение с шаблоном">
      <thead>
        <tr>
          <th scope="col">Параметр</th>
          <th scope="col">Сейчас</th>
          <th scope="col">В шаблоне</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, old, next, changed]) => (
          <tr key={label} data-changed={changed}>
            <th scope="row">
              {label}
              {changed && <ArrowRight aria-label="Изменится" />}
            </th>
            <td data-label="Сейчас">{old || "—"}</td>
            <td data-label="В шаблоне">{next || "—"}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Templates({
  api,
  back,
  done,
}: {
  api: API;
  back: () => void;
  done: () => Promise<void>;
}) {
  const task = useResource<State>(api, "company/template");
  const action = useTask();
  const file = useRef<HTMLInputElement>(null);
  const [next, setNext] = useState<Template>();
  const [confirm, setConfirm] = useState("");
  const [agreed, setAgreed] = useState(false);
  if (!task.data) return <Wait task={task} />;
  const current = task.data;
  const { organization, installation, profile_revision, policy_revision } =
    current;
  const rows = next ? differences(current, next) : [];
  const changes = rows.filter(([, , , changed]) => changed).length;
  const matching = next && sameUnit(current.unit, next.unit);
  const shorter = next && next.terms.report_days < current.terms.report_days;
  const ready =
    matching && changes > 0 && confirm === organization && (!shorter || agreed);
  const load = (selected: File) =>
    action.run(async () => {
      setNext(undefined);
      setConfirm("");
      setAgreed(false);
      const parsed = await readTemplate(selected);
      setNext(await api.post<Template>("company/template/preview", parsed));
    });
  return (
    <section className="panel setup">
      <button className="setup-back" disabled={action.busy} onClick={back}>
        <ArrowLeft /> К проверке запуска
      </button>
      <div className="setup-head">
        <div>
          <h2>Настройка из файла</h2>
          <p>
            Профиль, сроки и тарифы компании <b>{organization}</b> ·{" "}
            {location.origin}
          </p>
        </div>
        {current.profile && (
          <button
            className="secondary"
            disabled={action.busy}
            onClick={() =>
              saveJSON(fileName, {
                format: "setup.v1",
                profile: current.profile,
                terms: current.terms,
                unit: current.unit,
              })
            }
          >
            <Download /> Скачать текущий шаблон
          </button>
        )}
      </div>
      <div className="setup-choose">
        <FileCheck2 />
        <div>
          <h3>
            {next
              ? "Шаблон проверен"
              : "Выберите файл из конструктора NetDoctor"}
          </h3>
          <p>
            {next
              ? "Изменения выделены в таблице. Настройки ещё не применены."
              : "Подойдёт и файл из другого кабинета. Формат setup.v1, до 64 КБ."}
          </p>
          {!next && (
            <a
              className="setup-link"
              href="/portal/NetDoctor.html"
              download="NetDoctor.html"
            >
              <Download /> Скачать автономный конструктор
            </a>
          )}
        </div>
        <input
          ref={file}
          name="setup_file"
          hidden
          type="file"
          accept=".json,application/json"
          onChange={(event) => {
            const selected = event.target.files?.[0];
            event.target.value = "";
            if (selected) void load(selected);
          }}
        />
        <button
          className={next ? "secondary" : "primary"}
          disabled={action.busy}
          onClick={() => file.current?.click()}
        >
          <FileUp />
          {next ? "Другой файл" : "Выбрать файл"}
        </button>
      </div>
      {!next && <Problem text={action.error} />}
      <p className="setup-limit">
        <ShieldCheck /> Доступы сотрудников, адреса серверов, интеграции и
        данные обращений в шаблон не входят.
      </p>
      {next && (
        <>
          {!matching && (
            <Problem text="Единицы расчёта не совпадают. Сверьте код и точность в разделе «Правила и тарифы». Шаблон не меняет единицу расчёта." />
          )}
          {!changes && <Note>Настройки уже совпадают с шаблоном.</Note>}
          <Comparison rows={rows} />
          {matching && changes > 0 && (
            <form
              className="setup-submit"
              autoComplete="off"
              onSubmit={(event) => {
                event.preventDefault();
                if (!ready) return;
                void action.run(async () => {
                  await api.put<State>("company/template", {
                    organization,
                    installation,
                    profile_revision,
                    policy_revision,
                    template: next,
                    confirm_shorter_retention: !!shorter && agreed,
                  });
                  await done();
                });
              }}
            >
              <h3>Подтвердите изменения · {changes}</h3>
              <p>
                Новые настройки заменят несохранённые правки профиля и тарифов в
                этой вкладке. Для возврата к прежним значениям заранее скачайте
                текущий шаблон.
              </p>
              {shorter && (
                <label className="check setup-warning">
                  <input
                    type="checkbox"
                    name="confirm_shorter"
                    checked={agreed}
                    onChange={(e) => setAgreed(e.target.checked)}
                    required
                    disabled={action.busy}
                  />
                  <span>
                    Сократить срок хранения с {current.terms.report_days} до{" "}
                    {next.terms.report_days} дн. для существующих и новых
                    отчётов. Уже истёкшие отчёты восстановить нельзя.
                  </span>
                </label>
              )}
              <div className="setup-approve">
                <label>
                  Введите код организации «{organization}»
                  <input
                    autoCapitalize="none"
                    spellCheck={false}
                    name="confirm_org"
                    required
                    value={confirm}
                    disabled={action.busy}
                    onChange={(e) => setConfirm(e.target.value)}
                  />
                </label>
                <button
                  type="submit"
                  className="primary"
                  disabled={!ready || action.busy}
                >
                  Применить шаблон
                </button>
              </div>
              <Problem text={action.error} />
            </form>
          )}
        </>
      )}
    </section>
  );
}
