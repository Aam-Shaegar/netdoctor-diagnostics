import { useRef } from "react";
import { Check, ImagePlus, Trash2 } from "lucide-react";
import { palettes, type Profile, Wordmark } from "../company";
import { readLogo } from "../profile";

function suggest(name: string) {
  return (
    name
      .toUpperCase()
      .match(/[А-ЯЁA-Z0-9]+/g)
      ?.slice(0, 3)
      .map((part) => part[0])
      .join("") || ""
  );
}

export function Identity({
  profile,
  edit,
  busy,
  perform,
}: {
  profile: Profile;
  edit: (change: Partial<Profile>) => void;
  busy: boolean;
  perform: (action: () => Promise<void>) => void;
}) {
  const logo = useRef<HTMLInputElement>(null);
  return (
    <fieldset className="studio-fields" disabled={busy}>
      <legend>Как вас видит абонент</legend>
      <div className="studio-row">
        <label>
          Название компании
          <input
            required
            name="name"
            autoComplete="off"
            maxLength={56}
            placeholder="Название компании"
            value={profile.name}
            onChange={(event) => {
              const name = event.target.value;
              edit(
                profile.initials === suggest(profile.name)
                  ? { name, initials: suggest(name) }
                  : { name },
              );
            }}
          />
        </label>
        <label>
          Сокращение
          <input
            name="initials"
            required
            maxLength={3}
            placeholder="НД"
            value={profile.initials}
            onChange={(event) =>
              edit({ initials: event.target.value.toUpperCase().slice(0, 3) })
            }
          />
        </label>
      </div>
      <div className="image-upload">
        <div data-palette={profile.palette}>
          <Wordmark
            profile={{ ...profile, name: profile.name || "Компания" }}
          />
        </div>
        <div>
          <button
            type="button"
            className="secondary"
            onClick={() => logo.current?.click()}
          >
            <ImagePlus /> {profile.logo ? "Заменить" : "Выбрать логотип"}
          </button>
          {profile.logo && (
            <button
              className="delete-logo"
              type="button"
              aria-label="Убрать логотип"
              onClick={() => edit({ logo: null })}
            >
              <Trash2 />
            </button>
          )}
          <input
            hidden
            ref={logo}
            name="logo"
            type="file"
            accept="image/png,image/jpeg"
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file)
                perform(async () => edit({ logo: await readLogo(file) }));
            }}
          />
        </div>
      </div>
      <p className="hint">
        PNG или JPEG до 2 МБ. Если файла нет, покажем сокращение.
      </p>
      <div className="swatches" role="group" aria-label="Основной цвет">
        {Object.entries(palettes).map(([id, label]) => (
          <button
            type="button"
            key={id}
            aria-pressed={profile.palette === id}
            aria-label={label}
            title={label}
            onClick={() => edit({ palette: id as Profile["palette"] })}
          >
            <div data-palette={id}>{profile.palette === id && <Check />}</div>
            {label}
          </button>
        ))}
      </div>
      <label>
        Приветствие для абонента
        <input
          name="greeting"
          maxLength={160}
          placeholder="Проверьте соединение и сравните два замера"
          value={profile.greeting}
          onChange={(e) => edit({ greeting: e.target.value })}
        />
      </label>
      <h3>Служба поддержки</h3>
      <div className="studio-pair">
        <label>
          Телефон
          <input
            name="phone"
            type="tel"
            autoComplete="off"
            maxLength={26}
            placeholder="С кодом страны или города"
            value={profile.phone}
            onChange={(e) => edit({ phone: e.target.value })}
          />
        </label>
        <label>
          Часы работы
          <input
            name="hours"
            maxLength={80}
            placeholder="Ежедневно, 8–20"
            value={profile.hours}
            onChange={(e) => edit({ hours: e.target.value })}
          />
        </label>
      </div>
      <label>
        Страница поддержки
        <input
          name="support_url"
          maxLength={240}
          placeholder="https://support.example.org"
          autoCapitalize="none"
          spellCheck={false}
          value={profile.support_url}
          onChange={(e) => edit({ support_url: e.target.value })}
        />
      </label>
      <p className="hint">
        Укажите публичный телефон или HTTPS-страницу, чтобы абонент мог
        связаться с поддержкой.
      </p>
    </fieldset>
  );
}
