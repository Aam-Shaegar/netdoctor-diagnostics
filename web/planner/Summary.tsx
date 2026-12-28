import {
  Activity,
  BadgeCheck,
  Database,
  Globe2,
  MonitorCheck,
  RadioTower,
  Server,
  ShieldCheck,
} from "lucide-react";
import {
  changed,
  normalize,
  otherImages,
  plan,
  type Config,
  type Previous,
  type Problems,
} from "./spec";

export function Diagram({
  config,
  issues,
}: {
  config: Config;
  issues: Problems;
}) {
  const { form: v } = config;
  return (
    <aside className="network" aria-label="Состав установки">
      <div className="network-head">
        <div className="network-logo">
          <Activity />
          NetDoctor
        </div>
        <span className={config.mode}>
          {" "}
          {config.mode === "production" ? "Production" : "Staging"}
        </span>
      </div>
      <h2>
        {v.organization && !issues.organization
          ? v.organization
          : "Ваша компания"}
      </h2>
      <p>Пять площадок и отдельная база</p>
      <ul className="rack">
        <li>
          <div className="unit">
            <MonitorCheck />
            <div>
              Кабинет и API
              <small>
                {v.service && !issues.service
                  ? normalize(v.service)
                  : "Домен кабинета"}
              </small>
            </div>
          </div>
        </li>
        <li className="paired">
          {(["alpha", "beta"] as const).map((key, i) => (
            <div className="unit" key={key}>
              <RadioTower />
              <div>
                Узел {i === 0 ? "A" : "B"}
                <small>
                  {v[key] && !issues[key] ? normalize(v[key]) : "Домен узла"}
                </small>
              </div>
            </div>
          ))}
        </li>
        <li className="paired">
          {(["east", "west"] as const).map((key) => (
            <div className="unit" key={key}>
              <Globe2 />
              <div>
                {key === "east" ? "Восток" : "Запад"}
                <small>{v[key] && !issues[key] ? v[key] : "Выходной IP"}</small>
              </div>
            </div>
          ))}
        </li>
        <li>
          <div className="unit">
            <Database />
            <div>
              PostgreSQL
              <small>
                {v.host && !issues.host
                  ? v.host + (issues.port ? "" : ":" + v.port)
                  : "Сервер базы данных"}
              </small>
            </div>
          </div>
        </li>
      </ul>
      <div className="hardware">
        <Server />
        <span>
          {config.offline
            ? config.kit
              ? "Linux · " + config.kit.architecture.toUpperCase()
              : "Локальный комплект"
            : "Реестр образов компании"}
        </span>
      </div>
    </aside>
  );
}

export function Summary({
  config,
  previous,
}: {
  config: Config;
  previous?: Previous;
}) {
  const v = plan(config);
  const updates = changed(previous, config);
  return (
    <>
      <h2>Проверьте параметры</h2>
      <p>
        Файл для администратора серверов. Адреса и доступность площадок ещё
        предстоит проверить при установке.
      </p>
      {previous && (
        <div className={updates ? "alert-plan" : "plan-hint"}>
          <BadgeCheck />
          <div>
            {updates
              ? "Изменились компания, среда, база или администратор. Нужна отдельная установка. Ключи прежнего комплекта переносить нельзя."
              : "Идентификаторы прежней установки сохранены. Для обновления используйте --previous и проверенную резервную копию."}
          </div>
        </div>
      )}
      {otherImages(previous, config) && (
        <div className="alert-plan">
          Открыта другая сборка. Сверьте архитектуру и новую опись с
          ответственным за выпуск.
        </div>
      )}
      <dl className="report">
        <div>
          <dt>Компания и среда</dt>
          <dd>
            {v.site.organization} · {v.environment}
          </dd>
        </div>
        <div>
          <dt>Первый администратор</dt>
          <dd>{v.administrator}</dd>
        </div>
        <div>
          <dt>Кабинет</dt>
          <dd>{v.site.service}</dd>
        </div>
        <div>
          <dt>Контрольные точки</dt>
          <dd>
            {v.site.alpha}
            <br />
            {v.site.beta}
          </dd>
        </div>
        <div>
          <dt>Наблюдатели</dt>
          <dd>
            {v.east}
            <br />
            {v.west}
          </dd>
        </div>
        <div>
          <dt>PostgreSQL</dt>
          <dd>
            {v.database.host}:{v.database.port} / {v.database.name}
          </dd>
        </div>
        <div>
          <dt>Владелец базы</dt>
          <dd>{v.database.owner}</dd>
        </div>
        <div>
          <dt>API и обработчик</dt>
          <dd>
            {v.database.api} · {v.database.worker}
          </dd>
        </div>
        <div>
          <dt>UID и GID</dt>
          <dd>
            {v.uid} · {v.gid}
          </dd>
        </div>
        {config.offline && config.kit ? (
          <div>
            <dt>Опись {config.kit.architecture} · SHA-256</dt>
            <dd>
              <code>{config.kit.fingerprint}</code>
            </dd>
          </div>
        ) : (
          <>
            <div>
              <dt>Кабинет</dt>
              <dd>
                <code>{v.application}</code>
              </dd>
            </div>
            <div>
              <dt>Узел</dt>
              <dd>
                <code>{v.point}</code>
              </dd>
            </div>
          </>
        )}
      </dl>
      <div className="plan-hint">
        <ShieldCheck />
        <div>
          Сохраните plan.json в закрытой папке владельца с правами 600 для
          файла. Перед настройкой проверьте его без сети командой{" "}
          <code>
            {config.offline
              ? 'python3 -I manage.py admin "$WORK" check-plan --plan plan.json'
              : "python -m deploy.company check-plan --plan plan.json"}
          </code>
        </div>
      </div>
    </>
  );
}
