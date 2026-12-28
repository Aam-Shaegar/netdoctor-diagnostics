import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Activity,
  Building2,
  History as HistoryIcon,
  LockKeyhole,
  ShieldCheck,
  X,
} from "lucide-react";
import {
  execute,
  type State,
  type Progress,
  type HistoryItem,
  type Report,
  type Command,
  elapsed,
} from "./types";
import { Support, useBrand } from "./Support";
import { Wordmark } from "../company";
import { Companies } from "./Companies";
import { Start } from "./Start";
import { refreshWhileVisible } from "./refresh";
import { Live } from "./Live";
import { History } from "./History";
import { Transfers } from "./Sharing";
import { Result } from "./Result";
import "../shared.css";
import "./style.css";
import "./companies.css";

type Page = "home" | "history" | "privacy" | "result" | "companies";
function App() {
  const [generation, setGeneration] = useState(0);
  const [page, setPage] = useState<Page>("home");
  const [status, setStatus] = useState<State>();
  const brand = useBrand(status?.company, generation);
  const snapshot = useRef<State | undefined>(undefined);
  const accept = useCallback((next: State) => {
    snapshot.current = next;
    setStatus(next);
  }, []);
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [report, setReport] = useState<Report>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const working = useRef(false);
  const directory = useRef(0);
  const focus = useRef<HTMLElement>(null);
  const active = status?.active;
  const change = useCallback((p: Page) => {
    setPage(p);
    setError("");
    focus.current?.scrollTo(0, 0);
    focus.current?.focus({ preventScroll: true });
  }, []);
  const refresh = useCallback(async () => {
    const before = directory.current;
    const items = await execute<HistoryItem[]>({ op: "history" });
    if (directory.current === before) setHistory(items);
  }, []);
  const run = useCallback(
    async (command: Command) => {
      if (working.current) return;
      working.current = true;
      setBusy(true);
      setError("");
      try {
        if (command.op === "open" || command.op === "replay") {
          const view = await execute<Report>(command);
          setReport(view);
          change("result");
          if (command.op === "replay") await refresh();
        } else {
          const data = await execute<State>(command);
          accept(data);
          if (
            command.op === "connect_company" ||
            command.op === "select_company" ||
            command.op === "forget_company"
          ) {
            directory.current += 1;
            setGeneration(directory.current);
            setReport(undefined);
            setHistory([]);
            if (
              command.op === "connect_company" ||
              (command.op === "select_company" && command.id)
            )
              change("home");
            await refresh();
          }
          if (command.op === "begin") change("home");
          if (command.op === "delete" || command.op === "stop") await refresh();
          if (command.op === "delete") setReport(undefined);
          if (command.op === "stop" && data.last) {
            setReport(await execute<Report>({ op: "open", id: data.last }));
            change("result");
          }
        }
      } catch (e) {
        setError(
          command.op === "compare" && command.change === "cable"
            ? "Кабельное подключение не обнаружено. Проверьте маршрут или выберите повтор без кабеля."
            : String(e),
        );
      } finally {
        working.current = false;
        setBusy(false);
      }
    },
    [refresh, change, accept],
  );
  useEffect(() => {
    let current = true;
    async function sync() {
      if (working.current) return;
      const previous = snapshot.current;
      const valid = () =>
        current && !working.current && snapshot.current === previous;
      try {
        const data = await execute<State | Progress>(
          previous?.active
            ? {
                op: "watch",
                revision: previous.revision,
                session: previous.active.session.id,
              }
            : { op: "state" },
        );
        if (!valid()) return;
        if (!("active" in data)) {
          if (previous?.active && data.revision === previous.revision)
            accept({
              ...previous,
              active: { ...previous.active, elapsed_ms: data.elapsed_ms },
            });
          return;
        }
        accept(data);
        if (!data.active) {
          if (previous?.active && data.last)
            await run({ op: "open", id: data.last });
          else await refresh();
        }
      } catch (e) {
        if (valid()) setError(String(e));
      }
    }
    const stop = refreshWhileVisible(sync, active ? 1000 : 30000);
    return () => {
      current = false;
      stop();
    };
  }, [Boolean(active), refresh, run, accept]);
  const navigation = [
    {
      id: "home",
      label: active ? "Текущая проверка" : "Проверка",
      Icon: Activity,
    },
    { id: "companies", label: "Компания", Icon: Building2 },
    { id: "history", label: "История", Icon: HistoryIcon },
    { id: "privacy", label: "Приватность", Icon: ShieldCheck },
  ] as const;
  return (
    <div className="shell" data-palette={status?.company?.palette}>
      <aside className="sidebar">
        <div className="brand">
          <img src="./mark.svg" alt="" width="40" height="40" />
          NetDoctor
        </div>
        <nav aria-label="Разделы">
          {navigation.map(({ id, label, Icon }) => (
            <button
              key={id}
              aria-current={
                page === id || (id === "home" && page === "result")
                  ? "page"
                  : undefined
              }
              onClick={() => change(id)}
            >
              <Icon />
              {label}
              {id === "history" && history.length > 0 && (
                <span className="badge">{history.length}</span>
              )}
            </button>
          ))}
        </nav>
        {active && (
          <button className="record" onClick={() => change("home")}>
            <span className="dot" />
            {active.paused ? "Пауза" : "Идёт запись"} ·{" "}
            {elapsed(active.elapsed_ms)}
          </button>
        )}
        <div className="foot">
          <LockKeyhole />
          <b>Данные у вас</b>
          <small>Передача отчёта только с вашего разрешения</small>
        </div>
      </aside>
      <main ref={focus} tabIndex={-1}>
        <div className="content">
          <header className="top">
            {status?.fixed || page === "companies" ? (
              <span>Диагностика сети</span>
            ) : (
              <button
                className="company-jump"
                onClick={() => change("companies")}
                title={status?.company?.service}
              >
                {brand ? (
                  <Wordmark profile={brand.profile} />
                ) : (
                  <>
                    <Building2 />
                    <span>
                      {status?.company?.name || "Подключить компанию"}
                    </span>
                  </>
                )}
              </button>
            )}
            {brand && page !== "companies" && (
              <Support
                key={generation}
                company={brand}
                manage={() => change("companies")}
              />
            )}
            <button onClick={() => change("privacy")} className="status">
              <ShieldCheck />
              Приватность и доступ
            </button>
          </header>
          {!!error && (
            <div className="notice" role="alert">
              {error}
              <button aria-label="Скрыть ошибку" onClick={() => setError("")}>
                <X />
              </button>
            </div>
          )}
          {status?.directory_error && page !== "companies" && (
            <div className="notice" role="alert">
              Список компаний недоступен. Передача отчётов приостановлена.
            </div>
          )}
          {status?.problem && (
            <div className="notice" role="status">
              {status.problem}
            </div>
          )}
          {!status ? (
            <div className="empty" role="status">
              {error ? (
                <button
                  className="secondary"
                  onClick={() => run({ op: "state" })}
                >
                  Повторить подключение
                </button>
              ) : (
                "Открываем локальную историю…"
              )}
            </div>
          ) : page === "companies" ? (
            <Companies
              key={generation}
              state={status}
              busy={busy}
              run={run}
              home={() => change("home")}
            />
          ) : page === "history" ? (
            <History
              rows={history}
              open={(id) => run({ op: "open", id })}
              remove={(id) => run({ op: "delete", id })}
              back={() => change("home")}
            />
          ) : page === "privacy" ? (
            <>
              <div className="intro">
                <h1>Приватность</h1>
                <p>
                  Вы решаете, когда вести запись и кому показывать результат.
                </p>
              </div>
              <Transfers />
              <section className="panel privacybox">
                <h2>Что остаётся на устройстве</h2>
                <p>
                  Тип подключения, длительности, ответы, пропуски и ваши
                  отметки. NetDoctor не читает содержимое трафика, историю
                  сайтов и список приложений.
                </p>
                <p>
                  Фоновая история хранит последние 10 минут и по минуте до и
                  после отметки. Сеанс и журнал решений доступны 24 часа после
                  завершения. Старые сеансы удаляются при работе или открытии
                  приложения.
                </p>
                <div className="buttons">
                  <button
                    className="secondary"
                    onClick={() => change("history")}
                  >
                    Открыть историю и удалить записи
                  </button>
                  {active && (
                    <button
                      className="danger"
                      onClick={() => run({ op: "stop" })}
                    >
                      Остановить сбор
                    </button>
                  )}
                </div>
                <h2>Контрольные запросы</h2>
                <p>
                  Во время замеров NetDoctor обращается к двум разрешённым
                  узлам, разрешает контрольное имя и с вашего согласия проверяет
                  шлюз. Получатель сетевого запроса видит адрес отправителя.
                  Отчёт при этом не передаётся.
                </p>
                <h2>Отчёт для поддержки</h2>
                <p>
                  Сначала вы видите сводку. Для передачи нужен код обращения.
                  Согласие на использование данных для обучения выбирается
                  отдельно.
                </p>
              </section>
            </>
          ) : page === "result" && report ? (
            <Result
              key={report.session.id}
              report={report}
              again={() => change("home")}
            />
          ) : active ? (
            <Live active={active} busy={busy} act={run} />
          ) : (
            <Start
              greeting={brand?.profile.greeting}
              lab={status.lab}
              busy={busy}
              history={history}
              open={(id) => run({ op: "open", id })}
              replay={() => run({ op: "replay" })}
              begin={(settings) => run({ op: "begin", settings })}
            />
          )}
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
