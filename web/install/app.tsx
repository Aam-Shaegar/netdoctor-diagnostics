import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  Copy,
  ArrowDown,
  ArrowRight,
  Cable,
  Check,
  ChevronDown,
  Download,
  LockKeyhole,
  ShieldCheck,
  Wifi,
} from "lucide-react";
import { Check as CheckPoint, OneSession } from "./Check";
import "../shared.css";
import { CompanyProvider, useCompany, Wordmark, Contacts } from "../company";
import "./style.css";

type Artifact = { target: string; file: string; size: number; sha256: string };
type Info = {
  point: string | null;
  version: string | null;
  channel: "test" | "stable" | null;
  publisher: string | null;
  fingerprint: string | null;
  artifacts: Artifact[];
};
const platforms: Record<string, string> = {
  "macos-aarch64": "macOS · Apple Silicon",
  "macos-x86_64": "macOS · Intel",
  "windows-x86_64": "Windows · x64",
};

function SetupAddress({ address }: { address: string }) {
  const [copy, setCopy] = useState<"ok" | "error">();
  const matches = location.origin === address;
  async function copyAddress() {
    try {
      await navigator.clipboard.writeText(address);
      setCopy("ok");
    } catch {
      setCopy("error");
    }
  }
  return (
    <div className="setup-address">
      <h3>После установки</h3>
      {matches ? (
        <>
          <p>
            Откройте «Компания» в NetDoctor, вставьте адрес, проверьте название
            и контрольные узлы. Подключение сохраняется на компьютере.
          </p>
          <div>
            <code>{address}</code>
            <button className="secondary" onClick={copyAddress}>
              <Copy />
              Скопировать адрес
            </button>
          </div>
          {copy && (
            <small role="status">
              {copy === "ok" ? "Адрес скопирован" : "Скопируйте адрес вручную"}
            </small>
          )}
        </>
      ) : (
        <p role="alert">
          Адрес этой страницы отличается от адреса в профиле. Уточните сайт у
          поддержки перед подключением.
        </p>
      )}
    </div>
  );
}

function Example() {
  return (
    <figure className="example">
      <figcaption>
        <span>Пример проверки</span>
        <span>3 мин + 3 мин</span>
      </figcaption>
      <div className="reading">
        <Wifi />
        <b>По Wi-Fi</b>
        <span>18 пропусков</span>
      </div>
      <div
        className="signal degraded"
        aria-label="Из 180 запросов к шлюзу 18 остались без ответа"
      >
        {Array.from({ length: 60 }, (_, i) => (
          <i
            key={i}
            className={[5, 14, 24, 25, 42, 51].includes(i) ? "gap" : ""}
          />
        ))}
      </div>
      <div className="reading">
        <Cable />
        <b>По кабелю</b>
        <span>Без пропусков</span>
      </div>
      <div className="signal" aria-label="Шлюз ответил на все 180 запросов">
        {Array.from({ length: 60 }, (_, i) => (
          <i key={i} />
        ))}
      </div>
      <div className="tip">
        <Check />
        <p>
          По кабелю связь стабильна. <b>Повторите проверку рядом с роутером.</b>
        </p>
      </div>
      <small>Условная схема · по 180 запросов к шлюзу</small>
    </figure>
  );
}

function Downloads({ data }: { data: Info }) {
  if (!data.artifacts.length)
    return (
      <div className="soon">
        <b>Сборки пока не опубликованы</b>
        <p>
          Уточните у поддержки, где получить проверенный установщик. Первичную
          проверку можно пройти в браузере.
        </p>
      </div>
    );
  return (
    <>
      <p>
        Версия {data.version} · Издатель комплекта — {data.publisher}
      </p>
      {data.channel === "test" && (
        <div className="test">
          <b>Только для испытаний</b> У пакетов есть проверяемая подпись стенда.
          Подпись издателя для Windows и нотариализация Apple не подтверждены.
        </div>
      )}
      <div className="download-grid">
        {data.artifacts.map((item) => (
          <div key={item.target} className="package">
            <a
              className="primary"
              download={item.file}
              href={"/downloads/" + encodeURIComponent(item.file)}
            >
              <Download />
              {platforms[item.target]}
            </a>
            <small>
              {item.target === "windows-x86_64"
                ? "Windows 11 · WebView2 · EXE"
                : "macOS 13 и новее · DMG"}{" "}
              · {(item.size / 1e6).toFixed(1).replace(".", ",")} МБ
            </small>
          </div>
        ))}
      </div>
      <details>
        <summary>
          Как проверить установщик
          <ChevronDown />
        </summary>
        <p>
          Сверьте отпечаток ключа с полученным от провайдера по независимому
          каналу. Скачайте каталог и подпись, сравните SHA-256 файла. Если
          данные расходятся или система блокирует запуск, обратитесь в
          поддержку.
        </p>
        <b>SHA-256 открытого ключа издателя</b>
        <code>{data.fingerprint}</code>
        {data.artifacts.map((item) => (
          <div key={item.file}>
            <b>{item.file}</b>
            <code>{item.sha256}</code>
          </div>
        ))}
        <div className="buttons">
          <a href="/downloads/catalog.json" download>
            Каталог
          </a>
          <a href="/downloads/catalog.sig" download>
            Подпись Ed25519
          </a>
        </div>
      </details>
    </>
  );
}

function App() {
  const { current, error: companyError, refresh } = useCompany();
  const company = current?.profile;
  const [info, setInfo] = useState<Info>();
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), 7000);
    let live = true;
    setError(false);
    fetch("./info.json", { credentials: "omit", signal: stop.signal })
      .then((response) => {
        if (!response.ok) throw Error();
        return response.json();
      })
      .then((data) => {
        if (live) setInfo(data);
      })
      .catch(() => {
        if (live) setError(true);
      })
      .finally(() => clearTimeout(timer));
    return () => {
      live = false;
      clearTimeout(timer);
      stop.abort();
    };
  }, [attempt]);
  return (
    <>
      <header className="mast">
        <div className="width">
          <a className="identity" href="#home">
            <Wordmark profile={company} />
          </a>
          <nav>
            <a href="#data">Какие данные</a>
            <a href="#case">
              Сеанс по коду <ArrowRight />
            </a>
          </nav>
        </div>
      </header>
      <main id="home">
        <section className="intro width">
          <div>
            <div className="eyebrow">
              <span />
              Домашняя диагностика
            </div>
            <h1>
              Где прерывается <em>связь?</em>
            </h1>
            <p>
              {company?.greeting ||
                "Отметьте момент сбоя. NetDoctor сравнит Wi-Fi и кабель, покажет, где пропали ответы, и предложит один следующий шаг."}
            </p>
            <div className="buttons">
              <a className="primary" href="#get">
                {info && !info.artifacts.length
                  ? "Как получить приложение"
                  : "Установить приложение"}{" "}
                <ArrowDown />
              </a>
              <a className="secondary" href="#check">
                Проверить в браузере
              </a>
            </div>
            <small>
              <LockKeyhole />
              Без регистрации. Отчёт остаётся у вас.
            </small>
          </div>
          <Example />
        </section>
        <div className="width">
          {companyError && (
            <p role="alert" className="notice">
              Не удалось загрузить данные компании.{" "}
              <button onClick={refresh}>Повторить</button>
            </p>
          )}
          {company && <Contacts profile={company} />}
          <section id="get" className="get">
            <h2>Скачать NetDoctor</h2>
            {info ? (
              <Downloads data={info} />
            ) : error ? (
              <div role="alert">
                Каталог недоступен.{" "}
                <button onClick={() => setAttempt((n) => n + 1)}>
                  Загрузить ещё раз
                </button>
              </div>
            ) : (
              <p role="status">Получаем список сборок…</p>
            )}
          </section>
          {current?.profile && <SetupAddress address={current.site.service} />}
          <div className="tools">
            <CheckPoint point={info?.point ?? null} />
            <OneSession />
          </div>
          <section id="data">
            <div className="eyebrow">
              <ShieldCheck />
              Приватность
            </div>
            <h2>Вы решаете, что передать</h2>
            <div className="steps">
              <div>
                <h3>На компьютере</h3>
                <p>
                  Хранятся тип подключения, счётчики, задержки и ваши отметки.
                  История доступна 24 часа после завершения, до 100 сеансов.
                  Фоновый режим включается отдельно.
                </p>
              </div>
              <div>
                <h3>Во время замера</h3>
                <p>
                  Контрольный сервис видит адрес соединения. Проверка шлюза и
                  радиометрики требуют разрешения. Нет поиска соседних
                  устройств, записи звонка и истории сайтов.
                </p>
              </div>
              <div>
                <h3>В поддержке</h3>
                <p>
                  Только после просмотра и согласия оператор получает сводку без
                  сетевых адресов. Допуск к обучению выбирается отдельно.
                  Отозвать доступ и запросить удаление можно в приложении.
                  {current && (
                    <>
                      {" "}
                      Срок доступа к сводке в этой компании — до{" "}
                      {current.report_days} сут.
                    </>
                  )}
                </p>
              </div>
            </div>
          </section>
        </div>
      </main>
      <footer className="width">
        NetDoctor <span>Локальная диагностика для Windows и macOS</span>
      </footer>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <CompanyProvider title="Проверка домашней связи">
    <App />
  </CompanyProvider>,
);
