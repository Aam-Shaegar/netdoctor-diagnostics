import { useRef, useState, type ReactNode } from "react";
import {
  Calculator,
  ArrowRight,
  Upload,
  Download,
  FileSliders,
} from "lucide-react";
import { type API, useTask } from "./api";
import { Problem } from "./common";
import { UnitChoice } from "./UnitChoice";
import { type Unit, amountWithUnit, useUnit } from "./money";
import { saveJSON } from "./export";
import { NodeList } from "./Team";
import {
  asInputs,
  amounts,
  differences,
  draft,
  numeric,
  numberFormat,
  readPolicy,
  type Policy,
} from "./policy";

function Estimate({
  values,
  unit,
}: {
  values: ReturnType<typeof amounts>;
  unit?: Unit | null;
}) {
  const [active, setActive] = useState("100");
  const valid = /^[0-9]{1,10}$/.test(active);
  const count = BigInt(valid ? active : 0);
  const limit = BigInt(values?.monthly_cap ?? 0);
  const used = count > limit ? limit : count;
  const monthly = used * BigInt(values?.line_minor ?? 0);
  const total = monthly + (count > 0n ? BigInt(values?.setup_minor ?? 0) : 0n);
  return (
    <section className="panel estimate">
      <h2>
        <Calculator /> Пример расчёта
      </h2>
      <p>Посмотрите, как изменится плата за сервис по новым тарифам.</p>
      <label>
        Уникальных активных линий
        <input
          name="sample_lines"
          type="text"
          inputMode="numeric"
          maxLength={10}
          value={active}
          onChange={(e) => setActive(e.target.value)}
          aria-invalid={!valid}
        />
      </label>
      <div aria-live="polite">
        {values && valid ? (
          <div
            className={
              monthly > 999999999n ? "estimate-bill expanded" : "estimate-bill"
            }
          >
            <span>К оплате за линии</span>
            <b>
              {numberFormat.format(used)} ×{" "}
              {amountWithUnit(values.line_minor, unit)}
            </b>
            <span>За обычный месяц</span>
            <b>{amountWithUnit(monthly, unit)}</b>
            <span>Первый месяц с подключением</span>
            <strong>{amountWithUnit(total, unit)}</strong>
          </div>
        ) : (
          <small>Проверьте значения в полях. Используйте целые числа.</small>
        )}
      </div>
      <small>
        Повторные отчёты по линии не увеличивают счёт. Подключение учитывается
        один раз, с первым отчётом. Затраты на операторов и выезды сюда не
        входят.
      </small>
    </section>
  );
}

function Review({ before, after }: { before: Policy; after: Policy }) {
  const rows = differences(before, after);
  return (
    <div className="policy-review" role="status">
      <h3>Проверьте изменения</h3>
      {rows.length ? (
        <dl>
          {rows.map(([label, prev, next]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>
                {prev}
                <ArrowRight />
                <b>{next}</b>
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p>Значения не меняются. Подтвердите текущие настройки.</p>
      )}
      {after.report_days < before.report_days && (
        <p className="notice" role="alert">
          Сокращение срока хранения затронет и ранее принятые сводки. Увеличение
          срока позже не вернёт удалённые данные.
        </p>
      )}
      {before.allowed_clients.some(
        (v) => !after.allowed_clients.includes(v),
      ) && (
        <p className="notice" role="alert">
          Клиенты исключённых версий больше не смогут передавать сводки.
        </p>
      )}
      {before.integration && !after.integration && (
        <p className="notice" role="alert">
          Вы отключаете передачу событий в систему заявок.
        </p>
      )}
    </div>
  );
}

export function Settings({
  api,
  value,
  configured,
  reload,
  children,
}: {
  api: API;
  value: Policy;
  configured: boolean;
  reload: (msg: string) => Promise<void>;
  children: ReactNode;
}) {
  const task = useTask();
  const money = useUnit(api);
  const unit = money.data?.unit;
  const [revision, setRevision] = useState(value.revision);
  const [fields, setFields] = useState(() => asInputs(value));
  const [confirm, setConfirm] = useState<Policy>();
  const [error, setError] = useState("");
  const [transfer, setTransfer] = useState("");
  const [fileError, setFileError] = useState("");
  const [reading, setReading] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const values = amounts(fields);
  const locked = task.busy || reading;
  async function loadTemplate(source: File) {
    setTransfer("");
    setFileError("");
    setError("");
    setConfirm(undefined);
    setReading(true);
    try {
      if (unit === undefined) throw Error();
      setFields(await readPolicy(source, unit));
      setTransfer(
        "Семь значений загружены в черновик. Сверьте изменения перед сохранением.",
      );
    } catch {
      setFileError(
        unit
          ? "Не удалось прочитать шаблон. Нужен policy.v2 до 4 КБ с той же валютой и числом знаков."
          : "Не удалось прочитать шаблон. Нужен файл policy.v1 до 4 КБ с семью числовыми параметрами.",
      );
    } finally {
      setReading(false);
    }
  }
  return (
    <div className="admin-grid tariff">
      <form
        className="panel"
        onChange={() => {
          setConfirm(undefined);
          setError("");
          setTransfer("");
        }}
        onSubmit={(event) => {
          event.preventDefault();
          if (locked) return;
          const source = new FormData(event.currentTarget);
          if (!values) {
            setError("Проверьте значения и допустимые диапазоны.");
            return;
          }
          const next = draft(source, revision, values);
          if (!next) {
            setError(
              "Укажите до 20 разных версий в формате 0.2.0 через запятую.",
            );
            return;
          }
          if (!confirm || differences(confirm, next).length) {
            setConfirm(next);
            setError("");
            return;
          }
          void task.run(async () => {
            await api.put("settings", confirm);
            await reload("Настройки организации сохранены.");
          });
        }}
      >
        <h2>Параметры организации</h2>
        <p>
          Ставки указываются в минимальных денежных единицах, например в
          копейках. Лимит и тариф за линию фиксируются при первом принятом
          отчёте месяца.
        </p>
        <fieldset className="grid-form" disabled={locked}>
          {numeric.map(([key, label, min, max]) => (
            <label key={key}>
              {label}
              <input
                type="text"
                inputMode="numeric"
                required
                pattern="[0-9]+"
                name={key}
                maxLength={String(max).length}
                value={fields[key]}
                onChange={(event) =>
                  setFields({ ...fields, [key]: event.target.value })
                }
                aria-invalid={
                  !/^[0-9]+$/.test(fields[key]) ||
                  Number(fields[key]) < min ||
                  Number(fields[key]) > max
                }
              />
              {unit && key.endsWith("_minor") && values && (
                <b className="sub-money">{amountWithUnit(values[key], unit)}</b>
              )}
              <small>
                От {numberFormat.format(min)} до {numberFormat.format(max)}
              </small>
            </label>
          ))}
          <label>
            Версии клиента через запятую
            <input
              required
              name="versions"
              defaultValue={value.allowed_clients.join(", ")}
              maxLength={260}
            />
            <small>До 20 разных версий</small>
          </label>
          <NodeList selected={value.nodes} />
          <small className="wide">
            Список ограничивает видимость узлов инженерам. Сетевые адреса задаёт
            владелец сайта в конфигурации сервера.
          </small>
          <label className="check wide">
            <input name="pilot" type="checkbox" defaultChecked={value.pilot} />{" "}
            Закреплять вариант пилота за линией
          </label>
          <label className="check wide">
            <input
              name="integration"
              type="checkbox"
              disabled={!configured}
              defaultChecked={value.integration && configured}
            />{" "}
            Обмениваться событиями с системой заявок
          </label>
          {!configured && (
            <small className="wide">
              Сначала владелец сервера должен подключить разрешённый адрес
              системы заявок.
            </small>
          )}

          <div className="wide">
            <Problem text={task.error || error} />
            {confirm && <Review before={value} after={confirm} />}
            <div className="buttons">
              <button type="submit" className="primary" disabled={locked}>
                {task.busy
                  ? "Сохраняем…"
                  : confirm
                    ? "Применить изменения"
                    : "Сохранить параметры"}
              </button>
              {confirm && (
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setConfirm(undefined)}
                >
                  Вернуться
                </button>
              )}
            </div>
          </div>
        </fieldset>
      </form>
      <div className="policy-side">
        <Estimate values={values} unit={unit} />
        <UnitChoice
          api={api}
          info={money}
          disabled={locked || !!confirm}
          revision={revision}
          changed={() => {
            setRevision(revision + 1);
            setTransfer("");
            setFileError("");
            setConfirm(undefined);
          }}
        />
        <section className="panel">
          <h2>
            <FileSliders />
            Шаблон настроек
          </h2>
          <p>
            Перенесите сроки, лимит и ставки в другую установку. Версии, доступ
            к узлам, пилот и обмен с системой заявок останутся прежними.
          </p>
          <input
            ref={file}
            type="file"
            name="policy_file"
            accept=".json,application/json"
            hidden
            disabled={locked || unit === undefined}
            onChange={(event) => {
              const source = event.target.files?.[0];
              event.target.value = "";
              if (source) void loadTemplate(source);
            }}
          />
          <div className="buttons">
            <button
              className="secondary"
              onClick={() => file.current?.click()}
              disabled={locked || unit === undefined}
            >
              <Upload />
              Загрузить шаблон
            </button>
            <button
              className="secondary"
              onClick={() =>
                values &&
                saveJSON("netdoctor-policy.json", {
                  ...(unit
                    ? {
                        format: "policy.v2",
                        unit: { code: unit.code, digits: unit.digits },
                      }
                    : { format: "policy.v1" }),
                  ...values,
                })
              }
              disabled={locked || !values || unit === undefined}
            >
              <Download />
              Скачать шаблон
            </button>
          </div>
          {transfer && <p role="status">{transfer}</p>}
          <Problem text={fileError} />
        </section>
        {children}
      </div>
    </div>
  );
}
