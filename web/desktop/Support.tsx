import { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Clock3,
  Globe2,
  Headphones,
  Phone,
  ShieldCheck,
  X,
} from "lucide-react";
import { Wordmark } from "../company";
import { execute, type Company, type State } from "./types";
import "./support.css";

export function useBrand(
  company: State["company"] | undefined,
  generation: number,
) {
  const [loaded, setLoaded] = useState<{ data: Company; generation: number }>();
  const service = company?.service;
  const revision = company?.revision;
  const installation = company?.installation;
  useEffect(() => {
    let current = true;
    if (!service) {
      setLoaded(undefined);
      return;
    }
    execute<Company | null>({ op: "company_profile" })
      .then((data) => {
        if (
          current &&
          data &&
          data.site.service === service &&
          data.installation === installation &&
          data.revision === revision
        )
          setLoaded({ data, generation });
      })
      .catch(() => {
        if (current) setLoaded(undefined);
      });
    return () => {
      current = false;
    };
  }, [service, revision, installation, generation]);
  return loaded &&
    loaded.generation === generation &&
    loaded.data.site.service === service &&
    loaded.data.installation === installation &&
    loaded.data.revision === revision
    ? loaded.data
    : undefined;
}

export function Support({
  company,
  manage,
}: {
  company: Company;
  manage: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const { profile, site } = company;
  if (!profile.phone && !profile.hours && !profile.support_url) return null;
  return (
    <>
      <button
        className="support-toggle"
        aria-label="Контакты поддержки"
        aria-haspopup="dialog"
        onClick={() => dialog.current?.showModal()}
      >
        <Headphones /> <span>Поддержка</span>
      </button>
      <dialog
        className="subscriber-help"
        ref={dialog}
        aria-labelledby="help-title"
      >
        <div className="help-title">
          <h2 id="help-title">Служба поддержки</h2>
          <button
            className="icon-btn"
            type="button"
            aria-label="Закрыть контакты"
            onClick={() => dialog.current?.close()}
          >
            <X />
          </button>
        </div>
        <div className="help-brand">
          <Wordmark profile={profile} />
          <small>{site.service}</small>
        </div>
        <dl>
          {profile.phone && (
            <div>
              <dt>
                <Phone />
                Телефон
              </dt>
              <dd>{profile.phone}</dd>
            </div>
          )}
          {profile.hours && (
            <div>
              <dt>
                <Clock3 />
                Часы работы
              </dt>
              <dd>{profile.hours}</dd>
            </div>
          )}
          {profile.support_url && (
            <div>
              <dt>
                <Globe2 />
                Страница поддержки
              </dt>
              <dd>{profile.support_url}</dd>
            </div>
          )}
        </dl>
        <p className="help-note">
          <ShieldCheck />{" "}
          <span>
            Контакты из сохранённого профиля компании. Передача отчёта требует
            отдельного разрешения. Коды входа и пароли сообщать не нужно.
          </span>
        </p>
        <button
          className="secondary"
          onClick={() => {
            dialog.current?.close();
            manage();
          }}
        >
          Проверить подключение компании <ArrowRight />
        </button>
      </dialog>
    </>
  );
}
