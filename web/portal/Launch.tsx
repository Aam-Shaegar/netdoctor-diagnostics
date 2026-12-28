import { useEffect, useState } from "react";
import {
  ArrowRight,
  ArrowUpRight,
  CircleCheck,
  CircleDashed,
  Download,
  Globe2,
  FileUp,
  Radio,
  Server,
  ShieldCheck,
} from "lucide-react";
import { useCompany, type Site } from "../company";
import { type API, time, useResource } from "./api";
import { Wait } from "./common";
import { saveJSON } from "./export";

export type Section =
  "launch" | "people" | "settings" | "company" | "activity" | "template";
interface Status {
  organization: string;
  site: Site | null;
  checked_at: string;
  require_otp: boolean;
  policy_revision: number;
  profile_revision: number;
  report_days: number;
  grant_seconds: number;
  integration: boolean;
  allowed_clients: string[];
  contact: boolean;
  agents: number;
  supervisors: number;
  engineers: number;
  report_received: boolean;
  worker: boolean;
}
type Step = {
  title: string;
  description: string;
  passed: boolean;
  section?: Section;
  measured?: boolean;
};
type Downloads = {
  channel: "test" | "stable" | null;
  version: string | null;
  artifacts: { target: string }[];
};
type Observation = {
  result: "up" | "down" | "unknown" | "offline";
  until: number;
};
type Test = { at: number; alpha: Observation; beta: Observation };
const outcomes = {
  up: "Доступность подтверждена",
  down: "Есть сообщения о сбое",
  unknown: "Пока нет подтверждения",
  offline: "Нет ответа из этого браузера",
};

async function measure(origin: string): Promise<Observation> {
  try {
    const reply = await fetch(origin + "/v1/ping", {
      method: "HEAD",
      mode: "cors",
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      referrerPolicy: "no-referrer",
      signal: AbortSignal.timeout(4500),
    });
    if (reply.status !== 204) throw Error();
    const flags = ["X-ND-Alpha", "X-ND-Beta"].map((h) => reply.headers.get(h));
    const until = Number(reply.headers.get("X-ND-Until")) * 1000;
    if (
      until <= Date.now() ||
      until > Date.now() + 60000 ||
      !Number.isFinite(until)
    )
      return { result: "unknown", until: Date.now() + 15000 };
    return {
      result: flags.includes("down")
        ? "down"
        : flags.every((v) => v === "up")
          ? "up"
          : "unknown",
      until,
    };
  } catch {
    return { result: "offline", until: Date.now() + 15000 };
  }
}

function useCatalog() {
  const [files, setFiles] = useState<Downloads | null>();
  useEffect(() => {
    let current = true;
    fetch("/install/info.json", {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.timeout(6000),
    })
      .then(async (response) => {
        if (!response.ok) throw Error();
        const info = (await response.json()) as Downloads;
        if (!Array.isArray(info.artifacts)) throw Error();
        if (current) setFiles(info);
      })
      .catch(() => {
        if (current) setFiles(null);
      });
    return () => {
      current = false;
    };
  }, []);
  return files;
}

function Checklist({
  data,
  go,
}: {
  data: Status;
  go: (section: Section) => void;
}) {
  const company = useCompany();
  const files = useCatalog();
  const [test, setTest] = useState<Test>();
  const [checking, setChecking] = useState(false);
  const [stale, setStale] = useState(false);
  const site = data.site;
  const matches =
    site?.service === location.origin &&
    company.current?.site.organization === data.organization;
  const contact = Boolean(
    matches &&
    company.current?.profile &&
    data.profile_revision > 0 &&
    data.profile_revision === company.current.revision &&
    data.contact,
  );
  const local = site?.service.startsWith("http://");
  const packages = Boolean(
    files?.channel === "stable" &&
    files.version &&
    data.allowed_clients.includes(files.version) &&
    files.artifacts.length > 0,
  );
  const confirmed = Boolean(
    test && !stale && test.alpha.result === "up" && test.beta.result === "up",
  );
  const steps: Step[] = [
    {
      title: "Сайт и контакты",
      passed: contact,
      section: "company",
      description: !site
        ? "Для установки по адресу нужен выделенный сайт компании."
        : !matches
          ? "Откройте кабинет на основном домене и обновите данные профиля."
          : contact
            ? "Профиль опубликован, указан способ связи с поддержкой."
            : "Добавьте название компании и телефон или сайт поддержки. Опубликуйте профиль.",
    },
    {
      title: "Сотрудники",
      passed: data.agents > 0 && data.engineers > 0 && data.supervisors > 0,
      section: "people",
      description:
        "Первая линия — " +
        data.agents +
        ", инженеры с доступом к узлам — " +
        data.engineers +
        ", руководители — " +
        data.supervisors +
        ".",
    },
    {
      title: "Второй фактор",
      passed: data.require_otp,
      section: "people",
      description: data.require_otp
        ? "Код аутентификатора нужен всем сотрудникам."
        : "Включите обязательный код для всей команды после регистрации сотрудников.",
    },
    {
      title: "Сроки и тарифы",
      passed: data.policy_revision > 1,
      section: "settings",
      description:
        (data.policy_revision > 1
          ? "Сохранено. "
          : "Проверьте и сохраните параметры. ") +
        "Срок кода — " +
        data.grant_seconds +
        " сек., доступ к отчёту — до " +
        data.report_days +
        " сут.",
    },
    {
      title: "Обработка очереди",
      passed: data.worker,
      description: data.worker
        ? "Служба очистки и доставки отметилась за последние три минуты."
        : "Нет свежего сигнала. Попросите администратора проверить фоновую службу и соединение с базой.",
    },
    {
      title: "Установщики",
      passed: packages,
      description: packages
        ? "В рабочем каталоге доступна разрешённая версия " +
          files?.version +
          "."
        : files === undefined
          ? "Запрашиваем каталог…"
          : files === null
            ? "Не удалось открыть список загрузок."
            : files.channel === "test"
              ? "Подключены только стендовые сборки."
              : files.channel === "stable"
                ? "Убедитесь, что версия каталога разрешена в настройках."
                : "Издателю нужно подключить утверждённые сборки с подписью.",
    },
    {
      title: "Первый отчёт",
      passed: data.report_received,
      description: data.report_received
        ? "В этой организации уже принимали сводку по коду обращения."
        : "На стенде создайте учебную заявку и пройдите передачу с согласия абонента.",
    },
    {
      title: "Контрольные узлы",
      measured: true,
      passed: confirmed,
      description: confirmed
        ? "Обе точки отвечают, получены подтверждения наблюдателей."
        : stale
          ? "Срок показаний истёк. Запустите повторную проверку."
          : test
            ? "Сверьте ответы точек и состояние наблюдателей."
            : "Запустите проверку двух точек на этой странице.",
    },
  ];
  const passed = steps.filter((s) => s.passed).length;

  useEffect(() => {
    if (!test) return;
    const until = Math.min(test.alpha.until, test.beta.until);
    const refresh = () => {
      if (Date.now() >= until) setStale(true);
    };
    const timer = setTimeout(
      () => setStale(true),
      Math.max(0, until - Date.now()),
    );
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [test]);
  async function check() {
    if (!site || !matches || checking) return;
    setTest(undefined);
    setStale(false);
    setChecking(true);
    const [alpha, beta] = await Promise.all([
      measure(site.alpha),
      measure(site.beta),
    ]);
    setTest({ at: Date.now(), alpha, beta });
    setChecking(false);
  }
  function exportResults() {
    const valid = Boolean(
      test && Math.min(test.alpha.until, test.beta.until) > Date.now(),
    );
    saveJSON("netdoctor-readiness.json", {
      format: "readiness.v1",
      kind: local ? "local" : site ? "dedicated" : "shared",
      checked_at: data.checked_at,
      downloaded_at: new Date().toISOString(),
      network_at: test ? new Date(test.at).toISOString() : null,
      steps: steps.map((s) => ({
        title: s.title,
        passed: s.passed && (!s.measured || valid),
      })),
    });
  }
  return (
    <div className="launch-layout">
      <div className="panel launch-steps">
        <div className="launch-head">
          <div>
            <h2>Проверка запуска</h2>
            <p>Состояние на {time(data.checked_at)}</p>
          </div>
          <b>
            {passed} из {steps.length}
          </b>
        </div>
        <progress
          value={passed}
          max={steps.length}
          aria-label="Подтверждённые пункты"
        />
        <button
          className="secondary launch-import"
          onClick={() => go("template")}
        >
          <FileUp /> Настроить из файла
        </button>
        <ol>
          {steps.map(({ title, passed: ok, description, section }) => (
            <li key={title}>
              {ok ? (
                <CircleCheck className="ok" aria-label="Подтверждено" />
              ) : (
                <CircleDashed aria-label="Требует внимания" />
              )}
              <div>
                <h3>{title}</h3>
                <small>{description}</small>
              </div>
              {section && (
                <button
                  className="launch-go"
                  aria-label={"Настроить — " + title}
                  onClick={() => go(section)}
                >
                  <ArrowRight />
                </button>
              )}
            </li>
          ))}
        </ol>
      </div>
      <div className="launch-side">
        <section className="panel launch-address">
          <h2>
            <Globe2 />
            {local
              ? "Локальный стенд"
              : site
                ? "Сайт компании"
                : "Общий кабинет"}
          </h2>
          <p>
            {site?.service || "Сайт отдельной организации ещё не назначен."}
          </p>
          <small>
            {data.integration
              ? "Обмен с системой заявок включён."
              : "Обращения ведутся в NetDoctor. Внешняя система заявок не требуется."}
          </small>
          <a href="/install/" target="_blank" rel="noopener noreferrer">
            Страница установки <ArrowUpRight />
          </a>
        </section>
        {site && (
          <section className="panel launch-controls">
            <h2>
              <Radio />
              Связь с узлами
            </h2>
            {(["alpha", "beta"] as const).map((id, i) => (
              <div key={id} className="launch-probe">
                <Server />
                <div>
                  <b>Узел {i === 0 ? "A" : "B"}</b>
                  <small>{site[id]}</small>
                  {test && (
                    <small
                      className={!stale && test[id].result === "up" ? "ok" : ""}
                    >
                      {stale ? "Показания устарели" : outcomes[test[id].result]}
                    </small>
                  )}
                </div>
              </div>
            ))}
            <small>
              {local
                ? "Проверка остаётся на этом устройстве."
                : "Каждый узел увидит сетевой адрес браузера. Пароль, сессия и данные абонентов не передаются."}
            </small>
            <button
              className="primary"
              disabled={!matches || checking}
              onClick={check}
            >
              {checking
                ? "Проверяем…"
                : test
                  ? "Проверить ещё раз"
                  : "Проверить оба узла"}
            </button>
            {test && (
              <small role="status">
                {confirmed
                  ? "Обе точки подтверждены"
                  : stale
                    ? "Повторите замер"
                    : "Полного подтверждения нет"}{" "}
                · {time(test.at)}
              </small>
            )}
          </section>
        )}
        <section className="panel launch-report">
          <h2>
            <ShieldCheck />
            Результаты настройки
          </h2>
          <p>
            В файле только время и состояние пунктов. Перед запуском отдельно
            проверьте подписи, восстановление и качество на своих линиях.
          </p>
          <button
            className="secondary"
            disabled={files === undefined || checking}
            onClick={exportResults}
          >
            <Download />
            Скачать проверку
          </button>
        </section>
      </div>
    </div>
  );
}

export function Launch({
  api,
  go,
}: {
  api: API;
  go: (section: Section) => void;
}) {
  const task = useResource<Status>(api, "company/readiness");
  return task.data ? (
    <Checklist data={task.data} go={go} />
  ) : (
    <Wait task={task} />
  );
}
