import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ArrowUpRight, Phone } from "lucide-react";
import "./company.css";

export const palettes = {
  teal: "Бирюзовый",
  blue: "Синий",
  violet: "Фиолетовый",
  berry: "Ягодный",
  forest: "Зелёный",
  amber: "Янтарный",
};

export type Profile = {
  format: "profile.v1";
  name: string;
  initials: string;
  palette: keyof typeof palettes;
  greeting: string;
  logo: string | null;
  phone: string;
  support_url: string;
  hours: string;
};

export type Site = {
  format: "site.v1";
  organization: string;
  service: string;
  alpha: string;
  beta: string;
};

type PublicCompany = {
  format: "company.v1";
  site: Site;
  installation: string;
  revision: number;
  profile: Profile | null;
  report_days: number;
  grant_seconds: number;
  allowed_clients: string[];
};

interface Branding {
  current?: PublicCompany | null;
  error: boolean;
  refresh: () => void;
}

const Context = createContext<Branding | null>(null);
export function useCompany() {
  const value = useContext(Context);
  if (!value) throw Error("Нет контекста организации");
  return value;
}

export function CompanyProvider({
  children,
  title,
}: {
  children: ReactNode;
  title: string;
}) {
  const [current, setCurrent] = useState<PublicCompany | null>();
  const [error, setError] = useState(false);
  const [request, setRequest] = useState(0);
  const refresh = useCallback(() => setRequest((n) => n + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 6500);
    let active = true;
    setError(false);
    fetch("/install/company.json", {
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: controller.signal,
    })
      .then(async (reply) => {
        if (!reply.ok) throw Error();
        const value: PublicCompany | null = await reply.json();
        if (value && value.format !== "company.v1") throw Error();
        if (active) setCurrent(value);
      })
      .catch(() => {
        if (active) {
          setCurrent(null);
          setError(true);
        }
      })
      .finally(() => clearTimeout(timeout));
    return () => {
      active = false;
      clearTimeout(timeout);
      controller.abort();
    };
  }, [request]);
  const profile = current?.profile;
  useEffect(() => {
    document.title = (profile?.name || "NetDoctor") + " — " + title;
    document.documentElement.dataset.palette = profile?.palette || "teal";
  }, [profile, title]);
  return (
    <Context.Provider value={{ current, error, refresh }}>
      {children}
    </Context.Provider>
  );
}

function Logo({ value }: { value: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const pixels = Uint8ClampedArray.from(atob(value), (c) => c.charCodeAt(0));
    const image = new ImageData(pixels, 96, 96);
    canvas.current?.getContext("2d")?.putImageData(image, 0, 0);
  }, [value]);
  return (
    <canvas
      aria-hidden="true"
      ref={canvas}
      width="96"
      height="96"
      className="company-logo"
    />
  );
}

export function Wordmark({
  profile,
}: {
  profile?: Pick<Profile, "logo" | "name" | "initials"> | null;
}) {
  return (
    <span className="wordmark">
      {profile?.logo ? (
        <Logo value={profile.logo} />
      ) : profile ? (
        <span className="monogram" aria-hidden="true">
          {profile.initials || "ND"}
        </span>
      ) : (
        <img src="./mark.svg" alt="" width="38" height="38" />
      )}
      <span className="wordmark-label" title={profile?.name}>
        {profile?.name || "NetDoctor"}
      </span>
    </span>
  );
}

export function Contacts({
  profile,
  preview = false,
}: {
  profile: Profile;
  preview?: boolean;
}) {
  if (!profile.phone && !profile.support_url && !profile.hours) return null;
  return (
    <div className="contact-box">
      <div>
        <b>Служба поддержки</b>
        {profile.hours && <small>{profile.hours}</small>}
      </div>
      <div className="buttons">
        {profile.phone &&
          (preview ? (
            <span>{profile.phone}</span>
          ) : (
            <a href={"tel:" + profile.phone.replace(/[^\d+]/g, "")}>
              <Phone />
              {profile.phone}
            </a>
          ))}
        {profile.support_url &&
          (preview ? (
            <span>{profile.support_url}</span>
          ) : (
            <a
              href={profile.support_url}
              rel="noreferrer noopener"
              target="_blank"
            >
              {new URL(profile.support_url).hostname} <ArrowUpRight />
            </a>
          ))}
      </div>
    </div>
  );
}
