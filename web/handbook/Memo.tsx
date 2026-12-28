import { useState, useRef } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  FileUp,
  Printer,
  RotateCcw,
} from "lucide-react";
import { Wordmark, type Profile } from "../company";
import { host, normalize } from "../planner/spec";
import { readTemplate } from "../template";
import "./memo.css";

type PublicInfo = { profile: Profile; seconds: number; days: number };

async function download(original: HTMLElement) {
  const page = original.cloneNode(true) as HTMLElement;
  const canvas = original.querySelector("canvas");
  if (canvas) {
    const image = document.createElement("img");
    image.src = canvas.toDataURL("image/png");
    image.alt = "";
    image.width = 48;
    image.height = 48;
    page.querySelector("canvas")!.replaceWith(image);
  }
  const css = document.head.querySelector("style")!.textContent!;
  const bytes = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(css),
  );
  const hash = btoa(String.fromCharCode(...new Uint8Array(bytes)));
  const rules =
    "default-src 'none'; script-src 'none'; base-uri 'none'; form-action 'none'; object-src 'none'; img-src data:; style-src 'sha256-" +
    hash +
    "'";
  const doc =
    '<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="referrer" content="no-referrer"><meta http-equiv="Content-Security-Policy" content="' +
    rules +
    '"><title>NetDoctor · Памятка абонента</title><style>' +
    css +
    '</style></head><body class="standalone">' +
    page.outerHTML +
    "</body></html>";
  const a = document.createElement("a");
  a.download = "NetDoctor-Help.html";
  a.href = URL.createObjectURL(
    new Blob([doc], { type: "text/html;charset=utf-8" }),
  );
  document.body.append(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}

export function Memo() {
  const [info, setInfo] = useState<PublicInfo>();
  const [site, setSite] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const address = normalize(site);
  const siteError = Boolean(site.trim()) && !host(address);
  const profile = info?.profile;
  function reset() {
    setInfo(undefined);
    setError("");
    setSite("");
    setSaved(false);
  }
  async function load(data: File) {
    reset();
    setBusy(true);
    try {
      const { profile, terms } = await readTemplate(data);
      setInfo({
        profile,
        days: terms.report_days,
        seconds: terms.grant_seconds,
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось открыть шаблон.");
    } finally {
      setBusy(false);
    }
  }
  async function save() {
    if (siteError || !sheet.current || error) return;
    setBusy(true);
    setSaved(false);
    try {
      await download(sheet.current);
      setSaved(true);
    } catch {
      setError(
        "Не удалось сохранить файл. Откройте свежую версию браузера или выберите печать.",
      );
    } finally {
      setBusy(false);
    }
  }
  const disabled = siteError || Boolean(error) || busy;
  return (
    <div className="maker">
      <div className="intro">
        <a className="back" href="#home">
          <ArrowLeft size={15} />
          На главную
        </a>
        <h1>Памятка абонента</h1>
        <p>
          Подготовьте один лист для печати или сохраните автономный HTML. Можно
          оставить нейтральное оформление.
        </p>
      </div>
      <div className="maker-grid">
        <div className="options">
          <b>Оформление компании</b>
          <p>
            Откройте утверждённый шаблон setup.v1 из{" "}
            <a href="#operations-studio">конструктора</a>. Файл останется на
            компьютере.
          </p>
          <input
            type="file"
            ref={file}
            hidden
            accept=".json,application/json"
            aria-label="Шаблон компании"
            onChange={(e) => {
              const picked = e.currentTarget.files?.[0];
              e.currentTarget.value = "";
              if (picked) void load(picked);
            }}
          />
          <button
            className="secondary"
            disabled={busy}
            onClick={() => file.current?.click()}
          >
            <FileUp size={17} />
            {info ? "Заменить шаблон" : "Открыть шаблон"}
          </button>
          {info && (
            <span className="ready">
              <CheckCircle2 size={16} />
              Шаблон проверен
            </span>
          )}
          <label htmlFor="company-host">Сайт подключения</label>
          <input
            id="company-host"
            type="text"
            spellCheck="false"
            maxLength={260}
            value={site}
            placeholder="care.example.org"
            autoCapitalize="none"
            autoComplete="off"
            disabled={busy}
            aria-invalid={siteError}
            aria-describedby="hint"
            onChange={(e) => {
              setSite(e.target.value);
              setSaved(false);
            }}
          />
          <small id="hint">
            {siteError
              ? "Укажите домен HTTPS без порта и пути."
              : "Необязательно. Уточните адрес у администратора. Сам сайт при вводе не проверяется."}
          </small>
          {error && <p role="alert">{error}</p>}
          <hr />
          <button
            className="primary"
            disabled={disabled}
            onClick={() => void save()}
          >
            <Download size={17} />
            Сохранить памятку
          </button>
          <button
            className="secondary"
            disabled={disabled}
            onClick={() => window.print()}
          >
            <Printer size={17} />
            Печать на A4
          </button>
          <button className="plain" onClick={reset} disabled={busy}>
            <RotateCcw size={15} />
            Сбросить
          </button>
          {saved && (
            <p role="status">
              Подготовлен NetDoctor-Help.html. Проверьте его перед передачей.
            </p>
          )}
          <p className="hint">
            В файл войдут только видимые на листе сведения. Тарифы и лимиты
            расчёта не включены.
          </p>
        </div>
        <div
          className="sheet"
          data-palette={profile?.palette || "teal"}
          ref={sheet}
        >
          <div className="sheet-brand">
            {profile ? (
              <Wordmark profile={profile} />
            ) : (
              <b className="sheet-name">NetDoctor</b>
            )}
            <span>Памятка абонента</span>
          </div>
          <h2>Если прерывается связь</h2>
          <p>
            {profile?.greeting ||
              "Проверьте соединение на компьютере и решите, какие результаты показать поддержке."}
          </p>
          <ol>
            <li>
              <b>Откройте NetDoctor</b>
              <p>
                {address && !siteError ? (
                  <>
                    В разделе «Компания» введите{" "}
                    <strong>https://{address}</strong>. Сверьте название и адрес
                    с информацией от поддержки.{" "}
                  </>
                ) : null}
                Выберите симптом и «Сейчас». Доступ к данным о сигнале Wi-Fi
                можно не давать.
              </p>
            </li>
            <li>
              <b>Отметьте момент сбоя</b>
              <p>
                Нажмите «Сейчас зависло». Дайте приложению собрать наблюдения.
                Во время звонка не запускайте нагрузочные проверки.
              </p>
            </li>
            <li>
              <b>Сравните условия</b>
              <p>
                Если возможно, подойдите ближе к роутеру или подключите кабель.
                Повторите проверку, затем нажмите «Завершить» и «Открыть отчёт».
              </p>
            </li>
            <li>
              <b>Свяжитесь с поддержкой, если сбой остался</b>
              <p>
                Чтобы поделиться сводкой, запросите код обращения, проверьте
                получателя, состав и срок хранения. Отправляйте только с вашего
                согласия. Разрешение на обучение даётся отдельно.
              </p>
            </li>
          </ol>
          <div className="privacy">
            <b>Вы управляете передачей</b>
            <p>
              Без передачи отчёт доступен на компьютере. В разделе «Приватность»
              можно отозвать доступ и запросить удаление. Дождитесь
              подтверждения сервера.
            </p>
            {info && (
              <p>
                По настройкам компании срок кода до {info.seconds} с, хранение
                отчёта до {info.days} дн. Проверьте фактический срок на экране.
              </p>
            )}
          </div>
          {profile &&
            (profile.phone || profile.hours || profile.support_url) && (
              <div className="contact">
                <b>Поддержка</b>
                <span>{profile.phone}</span>
                <span>{profile.hours}</span>
                <span>{profile.support_url}</span>
              </div>
            )}
          <div className="sheet-foot">
            NetDoctor · Проверка соединения{" "}
            <span>Не сообщайте посторонним коды доступа.</span>
          </div>
        </div>
      </div>
    </div>
  );
}
