import { useEffect, useState } from "react";
import {
  ArrowRight,
  BadgeCheck,
  Building2,
  CircleCheck,
  Globe2,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import { Wordmark } from "../company";
import {
  execute,
  type Command,
  type Directory,
  type Company,
  type Proposal,
  type State,
} from "./types";
import "./companies.css";

function Details({ data }: { data: Company }) {
  const { site, profile } = data;
  return (
    <div data-palette={profile.palette} className="connection-info">
      <Wordmark profile={profile} />
      {(profile.phone || profile.hours) && (
        <small>
          {[profile.phone, profile.hours].filter(Boolean).join(" · ")}
        </small>
      )}
      <dl>
        <dt>Получатель</dt>
        <dd>{site.service}</dd>
        <dt>Контрольные узлы</dt>
        <dd>
          {site.alpha}
          <br />
          {site.beta}
        </dd>
        <dt>Доступ поддержки</dt>
        <dd>До {data.report_days} сут. после отправки</dd>
        <dt>Код обращения</dt>
        <dd>До {data.grant_seconds} сек.</dd>
      </dl>
      <details>
        <summary>Идентификатор подключения</summary>
        <small>
          {site.organization} · {data.installation} · версия профиля{" "}
          {data.revision}
        </small>
      </details>
    </div>
  );
}

export function Companies({
  state,
  run,
  busy,
  home,
}: {
  state: State;
  run: (command: Command) => Promise<void>;
  busy: boolean;
  home: () => void;
}) {
  const [book, setBook] = useState<Directory>();
  const [address, setAddress] = useState(state.company?.service || "");
  const [pending, setPending] = useState<Proposal>();
  const [error, setError] = useState("");
  const [checking, setChecking] = useState(false);
  const [remove, setRemove] = useState<string>();
  const [confirmed, setConfirmed] = useState(false);
  useEffect(() => {
    let current = true;
    execute<Directory>({ op: "companies" })
      .then((value) => {
        if (current) setBook(value);
      })
      .catch((e) => {
        if (current) setError(String(e));
      });
    return () => {
      current = false;
    };
  }, []);
  const locked = Boolean(state.active) || busy || checking || !book;
  const selected = book?.selected && book.entries[book.selected];
  const saved = Object.entries(book?.entries || {}).filter(
    ([id]) => id !== book?.selected,
  );
  async function inspect() {
    if (locked || !address.trim()) return;
    setError("");
    setChecking(true);
    setPending(undefined);
    setConfirmed(false);
    setRemove(undefined);
    try {
      setPending(
        await execute<Proposal>({
          op: "inspect_company",
          address: address.trim(),
        }),
      );
    } catch (e) {
      setError(String(e));
    } finally {
      setChecking(false);
    }
  }
  return (
    <>
      <div className="intro">
        <h1>Подключение компании</h1>
        <p>
          Профили, история и отправки хранятся для каждой компании отдельно.
        </p>
      </div>
      {state.directory_error ? (
        <div className="notice" role="alert">
          Список компаний недоступен. Перезапустите NetDoctor или восстановите
          резервную копию локального профиля. Передача отчётов приостановлена.
        </div>
      ) : state.fixed ? (
        <section className="panel connection">
          <h2>
            <ShieldCheck />
            Настройки издателя
          </h2>
          <p>
            В этой сборке адреса диагностики закреплены издателем. Чтобы
            изменить их, обратитесь в службу поддержки.
          </p>
        </section>
      ) : (
        <div className="connection-layout">
          <section className="panel connection">
            <h2>
              <Globe2 />
              {selected
                ? "Проверить или сменить компанию"
                : "Адрес от службы поддержки"}
            </h2>
            <p>
              Введите адрес, который получили от своей компании. При проверке
              сайт увидит сетевой адрес устройства. Сеансы и отчёты останутся на
              компьютере.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void inspect();
              }}
            >
              <label htmlFor="origin">Сайт компании</label>
              <div className="connection-input">
                <input
                  id="origin"
                  type="text"
                  inputMode="url"
                  maxLength={282}
                  autoComplete="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  required
                  disabled={locked}
                  placeholder="https://support.example.org"
                  value={address}
                  onChange={(e) => {
                    setAddress(e.target.value);
                    setPending(undefined);
                    setError("");
                  }}
                />
                <button
                  type="submit"
                  className={pending ? "secondary" : "primary"}
                  disabled={locked || !address.trim()}
                >
                  {checking ? (
                    "Проверяем…"
                  ) : pending ? (
                    <>
                      <RefreshCw />
                      Обновить
                    </>
                  ) : (
                    "Проверить адрес"
                  )}
                </button>
              </div>
            </form>
            {state.active && (
              <p role="status">
                Для смены компании завершите запись в разделе «Проверка».
              </p>
            )}
            {error && (
              <div role="alert" className="notice">
                {error}
              </div>
            )}
            {pending && (
              <div className="connection-preview">
                <h3>
                  <BadgeCheck />
                  Данные с указанного сайта
                </h3>
                <Details data={pending.company} />
                {!pending.compatible && (
                  <div role="alert" className="notice">
                    Компания не принимает отчёты от версии {state.version}.
                    Обратитесь за обновлением.
                  </div>
                )}
                <label className="check">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(e) => setConfirmed(e.target.checked)}
                  />
                  <span>
                    Я сверил название и адрес с поддержкой. Разрешаю
                    использовать эти узлы во время проверок. Передачу отчёта
                    подтвержу отдельно.
                  </span>
                </label>
                <div className="buttons">
                  <button
                    disabled={locked || !confirmed || !pending.compatible}
                    className="primary"
                    onClick={() => {
                      void run({
                        op: "connect_company",
                        proposal: pending.proposal,
                      });
                      setPending(undefined);
                    }}
                  >
                    Подключить компанию
                    <ArrowRight />
                  </button>
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() => setPending(undefined)}
                  >
                    Отмена
                  </button>
                </div>
              </div>
            )}
          </section>
          <div className="connections">
            <section className="panel connection">
              {selected ? (
                <>
                  <h2>
                    <CircleCheck />
                    Подключено
                  </h2>
                  <Details data={selected} />
                  <button
                    className="secondary"
                    disabled={locked}
                    onClick={() => run({ op: "select_company", id: null })}
                  >
                    Перейти в локальный режим
                  </button>
                </>
              ) : (
                <>
                  <h2>
                    <Building2 />
                    Локальный режим
                  </h2>
                  <p>
                    Без подключения доступен пример E8. Для полных замеров нужны
                    адреса контрольных узлов от вашей компании или запущенный
                    локальный стенд.
                  </p>
                </>
              )}
              <button className="secondary" onClick={home}>
                {state.active ? "Вернуться к записи" : "К проверке связи"}
                <ArrowRight />
              </button>
            </section>
            {saved.length > 0 && (
              <section className="panel connection">
                <h2>Сохранённые компании</h2>
                <p>
                  Можно выбрать профиль без интернета. Перед отправкой мы ещё
                  раз проверим получателя.
                </p>
                {saved.map(([id, item]) => (
                  <div
                    key={id}
                    className="connection-saved"
                    data-palette={item.profile.palette}
                  >
                    <Wordmark profile={item.profile} />
                    <small>
                      {item.site.service} · {item.installation.slice(0, 8)}
                    </small>
                    {remove === id ? (
                      <>
                        <p>
                          Убрать это подключение? Сначала нужно удалить его
                          сеансы и завершить отправки.
                        </p>
                        <div className="buttons">
                          <button
                            className="danger"
                            disabled={locked}
                            onClick={() => run({ op: "forget_company", id })}
                          >
                            Забыть профиль
                          </button>
                          <button
                            className="secondary"
                            onClick={() => setRemove(undefined)}
                          >
                            Отмена
                          </button>
                        </div>
                      </>
                    ) : (
                      <div className="buttons">
                        <button
                          className="secondary"
                          disabled={locked}
                          onClick={() => run({ op: "select_company", id })}
                        >
                          Выбрать
                        </button>
                        <button
                          className="connection-forget"
                          disabled={locked}
                          onClick={() => setRemove(id)}
                        >
                          Убрать
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </section>
            )}
          </div>
        </div>
      )}
    </>
  );
}
