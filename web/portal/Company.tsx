import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  Check,
  Download,
  Globe,
  History,
  ImagePlus,
  RotateCcw,
  Upload,
} from "lucide-react";
import {
  palettes,
  useCompany,
  Wordmark,
  Contacts,
  type Profile,
  type Site,
} from "../company";
import { time, useResource, useTask, type API } from "./api";
import { Note, Problem, Wait } from "./common";

type Version = { profile: Profile; revision: number; changed_at: string };
type CompanyData = {
  organization: string;
  site: Site | null;
  history: Version[];
};
const initial: Profile = {
  format: "profile.v1",
  name: "",
  initials: "",
  palette: "teal",
  greeting: "",
  phone: "",
  hours: "",
  support_url: "",
  logo: null,
};

async function readProfile(file: File): Promise<Profile> {
  const invalid = Error(
    "Нужен экспорт оформления NetDoctor в формате profile.v1, до 64 КБ.",
  );
  if (file.size > 65536) throw invalid;
  const data = await file.text();
  let value: unknown;
  try {
    value = JSON.parse(data);
  } catch {
    throw invalid;
  }
  if (
    !value ||
    typeof value !== "object" ||
    Object.keys(value).sort().join() !== Object.keys(initial).sort().join()
  )
    throw invalid;
  const profile = value as Profile;
  if (
    profile.format !== "profile.v1" ||
    !Object.hasOwn(palettes, profile.palette) ||
    Object.entries(profile).some(
      ([k, v]) => k !== "logo" && typeof v !== "string",
    ) ||
    (profile.logo !== null &&
      (typeof profile.logo !== "string" ||
        !/^[a-zA-Z0-9+/]{49152}$/.test(profile.logo)))
  )
    throw invalid;
  return profile;
}

function exportProfile(value: Profile) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(value, null, 2)], { type: "application/json" }),
  );
  const link = document.createElement("a");
  link.href = url;
  link.download = "company-profile.json";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

async function readLogo(file: File) {
  const invalid = Error(
    "Выберите PNG или JPEG размером до 2 МБ и до 4096 пикселей по каждой стороне.",
  );
  if (!["image/png", "image/jpeg"].includes(file.type) || file.size > 2097152)
    throw invalid;
  const signature = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  if (
    !(
      signature[0] === 137 &&
      signature[1] === 80 &&
      signature[2] === 78 &&
      signature[3] === 71
    ) &&
    !(signature[0] === 255 && signature[1] === 216 && signature[2] === 255)
  )
    throw invalid;
  const image = await createImageBitmap(file).catch(() => {
    throw invalid;
  });
  try {
    if (
      !image.width ||
      !image.height ||
      Math.max(image.width, image.height) > 4096
    )
      throw invalid;
    const c = document.createElement("canvas");
    c.width = c.height = 96;
    const context = c.getContext("2d");
    if (!context) throw Error("Браузер не смог обработать изображение.");
    const scale = 96 / Math.max(image.width, image.height);
    const w = scale * image.width,
      h = scale * image.height;
    context.imageSmoothingQuality = "high";
    context.drawImage(image, (96 - w) / 2, (96 - h) / 2, w, h);
    const pixels = context.getImageData(0, 0, 96, 96).data;
    let bytes = "";
    for (const byte of pixels) bytes += String.fromCharCode(byte);
    return btoa(bytes);
  } finally {
    image.close();
  }
}

function Preview({ profile, site }: { profile: Profile; site: Site | null }) {
  return (
    <aside className="company-review">
      <div className="panel preview" data-palette={profile.palette}>
        <div className="preview-head">
          <h2>Как увидит абонент</h2>
          <Globe />
        </div>
        <div className="preview-site">
          <Wordmark profile={profile} />
          <h3>
            Где прерывается <em>связь?</em>
          </h3>
          <p>
            {profile.greeting ||
              "Отметьте момент сбоя. NetDoctor сравнит Wi-Fi и кабель, покажет, где пропали ответы, и предложит один следующий шаг."}
          </p>
          <Contacts profile={profile} preview />
        </div>
        {site ? (
          <a href="/install/" target="_blank" rel="noreferrer">
            Открыть страницу установки <ArrowUpRight />
          </a>
        ) : (
          <small>
            Профиль сохранится в организации. Для публикации подключите её к
            отдельному сайту.
          </small>
        )}
      </div>
      {site && (
        <div className="panel company-points">
          <h2>Адреса подключения</h2>
          <dl>
            {[
              ["Кабинет", site.service],
              ["Узел A", site.alpha],
              ["Узел B", site.beta],
            ].map(([label, address]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{address}</dd>
              </div>
            ))}
          </dl>
          <small>
            Эти адреса задаёт владелец сервера в файле сайта. Импорт оформления
            их не изменяет.
          </small>
        </div>
      )}
    </aside>
  );
}

function Editor({
  api,
  data,
  done,
}: {
  api: API;
  data: CompanyData;
  done: (s: string) => Promise<void>;
}) {
  const { history, site } = data;
  const latest = history[0];
  const [draft, setDraft] = useState<Profile>(latest?.profile ?? initial);
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState("");
  const task = useTask();
  const badge = useRef<HTMLInputElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const changed = Object.keys(initial).some(
    (k) =>
      draft[k as keyof Profile] !==
      (latest?.profile ?? initial)[k as keyof Profile],
  );
  useEffect(() => {
    if (!changed) return;
    const prevent = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", prevent);
    return () => window.removeEventListener("beforeunload", prevent);
  }, [changed]);

  function update(value: Partial<Profile>, notice = "") {
    setMessage(notice);
    setConfirm(false);
    setDraft((old) => ({ ...old, ...value }));
  }

  return (
    <div className="admin-grid company-grid">
      <form
        className="panel profile-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (!changed) return;
          void task.run(async () => {
            if (!confirm) {
              const preview = await api.post<Profile>("company/preview", draft);
              setDraft(preview);
              setConfirm(true);
              setMessage("");
              return;
            }
            await api.put("company", {
              revision: latest?.revision ?? 0,
              profile: draft,
            });
            await done(
              site
                ? "Профиль опубликован. Проверьте страницу установки."
                : "Профиль сохранён для этой организации.",
            );
          });
        }}
      >
        <div className="profile-summary">
          <div>
            <h2>Оформление и контакты</h2>
            <small>
              {latest
                ? "Версия " + latest.revision + " · " + time(latest.changed_at)
                : "Задайте название и выберите цвет оформления."}
            </small>
          </div>
          <div className="buttons">
            <button
              type="button"
              className="icon-action"
              disabled={task.busy}
              onClick={() => input.current?.click()}
            >
              <Upload />
              Импорт
            </button>
            <input
              type="file"
              name="profile_file"
              ref={input}
              hidden
              accept=".json,application/json"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file)
                  void task.run(async () =>
                    update(
                      await readProfile(file),
                      "Файл загружен в черновик. Проверьте контакты и ссылки перед публикацией.",
                    ),
                  );
              }}
            />
            <button
              className="icon-action"
              type="button"
              disabled={!draft.name || task.busy}
              onClick={() => exportProfile(draft)}
            >
              <Download />
              Экспорт
            </button>
          </div>
        </div>
        {message && <Note>{message}</Note>}
        <fieldset disabled={task.busy} className="grid-form">
          <div className="wide brand-fields">
            <label>
              Название компании
              <input
                name="name"
                required
                minLength={2}
                maxLength={56}
                placeholder="Ваша компания"
                value={draft.name}
                onChange={(e) => update({ name: e.target.value })}
              />
            </label>
            <label>
              Инициалы
              <input
                name="initials"
                required
                maxLength={3}
                pattern="[A-ZА-ЯЁ0-9]{1,3}"
                placeholder="ВК"
                title="До трёх букв или цифр"
                value={draft.initials}
                onChange={(e) =>
                  update({ initials: e.target.value.toUpperCase().slice(0, 3) })
                }
              />
            </label>
          </div>
          <div className="wide badge-field buttons">
            <button
              className="secondary"
              type="button"
              onClick={() => badge.current?.click()}
            >
              <ImagePlus />
              {draft.logo ? "Заменить логотип" : "Загрузить логотип"}
            </button>
            <input
              hidden
              ref={badge}
              type="file"
              name="logo_file"
              accept="image/png,image/jpeg"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file)
                  void task.run(async () =>
                    update({ logo: await readLogo(file) }),
                  );
              }}
            />
            {draft.logo ? (
              <button
                type="button"
                className="icon-action"
                onClick={() => update({ logo: null })}
              >
                Вернуть инициалы
              </button>
            ) : (
              <small>PNG или JPEG до 2 МБ</small>
            )}
          </div>
          <fieldset className="wide">
            <legend>Основной цвет</legend>
            <div className="palettes">
              {Object.entries(palettes).map(([key, title]) => (
                <label
                  key={key}
                  title={title}
                  className="swatch"
                  data-palette={key}
                >
                  <input
                    type="radio"
                    name="palette"
                    aria-label={title}
                    value={key}
                    checked={draft.palette === key}
                    onChange={() =>
                      update({ palette: key as Profile["palette"] })
                    }
                  />
                  <span>{draft.palette === key && <Check />}</span>
                </label>
              ))}
              <small>{palettes[draft.palette]}</small>
            </div>
          </fieldset>
          <label className="wide">
            Вводный текст для абонента
            <textarea
              name="greeting"
              maxLength={160}
              placeholder="Что делать при перебоях связи"
              rows={2}
              value={draft.greeting}
              onChange={(e) =>
                update({ greeting: e.target.value.replace(/[\n\r]/g, " ") })
              }
            />
          </label>
          <label>
            Телефон поддержки
            <input
              type="tel"
              name="phone"
              placeholder="Номер с кодом города"
              maxLength={26}
              value={draft.phone}
              onChange={(e) => update({ phone: e.target.value })}
            />
          </label>
          <label>
            Часы работы
            <input
              name="hours"
              placeholder="Круглосуточно"
              maxLength={80}
              value={draft.hours}
              onChange={(e) => update({ hours: e.target.value })}
            />
          </label>
          <label className="wide">
            Сайт поддержки
            <input
              type="url"
              name="support_url"
              placeholder="https://support.example.org"
              maxLength={240}
              value={draft.support_url}
              onChange={(e) => update({ support_url: e.target.value })}
            />
            <small>
              Публичная HTTPS-страница без параметров. Поля контактов можно
              оставить пустыми.
            </small>
          </label>
          <div className="wide">
            <Problem text={task.error} />
            {confirm && (
              <p className="notice" role="alert">
                {site
                  ? "Название, логотип, текст и контакты станут доступны всем посетителям сайта."
                  : "Изменения затронут только выбранную организацию."}{" "}
                Проверьте данные в предпросмотре.
              </p>
            )}
            <div className="buttons">
              <button type="submit" className="primary" disabled={!changed}>
                {task.busy
                  ? "Проверяем…"
                  : confirm
                    ? site
                      ? "Опубликовать профиль"
                      : "Сохранить профиль"
                    : "Проверить изменения"}
              </button>
              {confirm ? (
                <button
                  type="button"
                  className="secondary"
                  onClick={() => setConfirm(false)}
                >
                  Вернуться
                </button>
              ) : (
                changed && (
                  <button
                    className="secondary"
                    type="button"
                    onClick={() => update(latest?.profile ?? initial)}
                  >
                    <RotateCcw />
                    Сбросить
                  </button>
                )
              )}
            </div>
          </div>
        </fieldset>
        {history.length > 1 && (
          <details className="versions">
            <summary>
              <History />
              Предыдущие версии
            </summary>
            {history.slice(1).map((item) => (
              <div key={item.revision}>
                <div>
                  <b>{item.profile.name}</b>
                  <small>
                    Версия {item.revision} · {time(item.changed_at)}
                  </small>
                </div>
                <button
                  type="button"
                  disabled={task.busy}
                  className="icon-action"
                  onClick={() =>
                    update(
                      item.profile,
                      "Версия " +
                        item.revision +
                        " открыта в черновике. Для восстановления подтвердите изменения.",
                    )
                  }
                >
                  В черновик
                </button>
              </div>
            ))}
          </details>
        )}
      </form>
      <Preview profile={draft} site={site} />
    </div>
  );
}

export function Company({ api }: { api: API }) {
  const task = useResource<CompanyData>(api, "company");
  const { refresh } = useCompany();
  const [notice, setNotice] = useState("");
  if (!task.data) return <Wait task={task} />;
  return (
    <>
      {notice && <Note>{notice}</Note>}
      <Editor
        key={task.data.history[0]?.revision ?? 0}
        api={api}
        data={task.data}
        done={async (message) => {
          await task.load();
          refresh();
          setNotice(message);
          window.scrollTo(0, 0);
        }}
      />
    </>
  );
}
