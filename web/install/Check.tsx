import { useState } from "react";
import {
  Activity,
  CircleCheck,
  KeyRound,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";

export function Check({ point }: { point: string | null }) {
  const [result, setResult] = useState<"waiting" | "error" | number>();
  async function check() {
    if (!point || result === "waiting") return;
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(), 3500);
    setResult("waiting");
    try {
      const started = performance.now();
      const reply = await fetch(point + "/v1/ping", {
        method: "HEAD",
        cache: "no-store",
        credentials: "omit",
        redirect: "error",
        referrerPolicy: "no-referrer",
        signal: stop.signal,
      });
      setResult(
        reply.status === 204
          ? Math.max(1, Math.round(performance.now() - started))
          : "error",
      );
    } catch {
      setResult("error");
    } finally {
      clearTimeout(timer);
    }
  }
  return (
    <section className="utility" id="check">
      <div className="pair">
        <Activity />
        <h2>Проверить связь с узлом</h2>
      </div>
      <p>
        Один короткий запрос из браузера. Без нагрузочного теста, кода обращения
        и отчёта.
      </p>
      {!point ? (
        <small>
          Проверка станет доступна, когда провайдер подключит контрольную точку.
        </small>
      ) : (
        <>
          <div className="point">
            {new URL(point).hostname}{" "}
            {point.startsWith("http://") ? "· локальный стенд" : ""}
          </div>
          <button
            className="secondary"
            disabled={result === "waiting"}
            onClick={check}
          >
            {result === "waiting" ? (
              <>
                <LoaderCircle />
                Идёт проверка…
              </>
            ) : result != null ? (
              <>
                <RefreshCw />
                Повторить запрос
              </>
            ) : (
              "Проверить доступность"
            )}
          </button>
          <div role="status">
            {typeof result === "number" ? (
              <>
                <b className="positive">Получен ответ за {result} мс</b>
                <small>
                  Проверен один узел. Чтобы поймать краткий обрыв, начните сеанс
                  в приложении.
                </small>
              </>
            ) : result === "error" ? (
              <>
                <b>Ответ не получен</b>
                <small>
                  Это может быть сбой узла или ограничение браузера. Откройте
                  приложение для сравнения.
                </small>
              </>
            ) : null}
          </div>
        </>
      )}
    </section>
  );
}

export function OneSession() {
  const [active, setActive] = useState(false);
  const [ok, setOk] = useState<boolean>();
  return (
    <section className="utility" id="case">
      <div className="pair">
        <KeyRound />
        <h2>Сеанс по коду обращения</h2>
      </div>
      <p>
        Есть код от поддержки? Проверьте его формат здесь. Действительность
        проверяется при отправке сводки в приложении.
      </p>
      {active ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const field = e.currentTarget.querySelector("input")!;
            const valid = /^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}$/.test(
              field.value.replace(/[- ]/g, "").toUpperCase(),
            );
            setOk(valid);
            if (valid) {
              field.value = "";
              setActive(false);
            } else field.focus();
          }}
        >
          <label>
            Одноразовый код
            <input
              placeholder="12 символов"
              type="password"
              autoComplete="off"
              maxLength={18}
              spellCheck={false}
              aria-invalid={ok === false}
            />
          </label>
          <div className="buttons">
            <button className="primary" type="submit">
              Проверить формат
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => {
                setActive(false);
                setOk(undefined);
              }}
            >
              Отмена
            </button>
          </div>
        </form>
      ) : (
        <button
          className="secondary"
          onClick={() => {
            setActive(true);
            setOk(undefined);
          }}
        >
          {ok ? "Другой код" : "У меня есть код"}
        </button>
      )}
      <div role="status">
        {ok === true ? (
          <>
            <b className="positive">
              <CircleCheck />
              Формат верный. Поле очищено.
            </b>
            <small>
              В приложении завершите замер, откройте «Сводку для поддержки» и
              введите код там. Если его срок истёк, попросите новый.
            </small>
          </>
        ) : ok === false ? (
          <small>
            Проверьте 12 символов. Допустимы цифры от 2 до 9 и латинские буквы
            кроме I и O.
          </small>
        ) : null}
      </div>
      <small className="safe">
        <ShieldCheck />
        Проверка формата выполняется в браузере.
      </small>
    </section>
  );
}
