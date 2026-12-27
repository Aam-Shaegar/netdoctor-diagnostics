import { useCallback, useEffect, useState } from "react";
import { ChevronDown, CircleCheck, Send, ShieldCheck } from "lucide-react";
import { refreshWhileVisible } from "./refresh";
import {
  execute,
  when,
  type Transfer,
  type Report,
  type Preview,
} from "./types";

function status(item: Transfer) {
  switch (item.state) {
    case "queued":
      return "Ждём связи. Повторяем до " + when(item.deadline_ms);
    case "linked":
      return "Отчёт передан. Доступ до " + when(item.expires_ms);
    case "unconfirmed":
      return "Отправка остановлена. Сервер мог получить отчёт до обрыва.";
    case "rejected":
      return "Передача отклонена. Проверьте код или получите новый.";
    case "revoked":
      return "Доступ поддержки и допуск к обучению отозваны.";
    case "erased":
      return "На сервере нет доступной копии. Отправка прекращена.";
  }
}

function Receipt({ item }: { item: Transfer }) {
  return (
    <div className="receipt" role="status">
      {item.state === "linked" && <CircleCheck />}
      <div>
        <b>{status(item)}</b>
        <small>
          {when(item.created_ms)} ·{" "}
          {item.receipt
            ? "Квитанция " + item.receipt.id.slice(0, 8)
            : "Операция " + item.id.slice(0, 8)}{" "}
          ·{" "}
          {item.training
            ? "При отправке разрешено обучение"
            : "Без допуска к обучению"}
        </small>
      </div>
    </div>
  );
}

export function Share({ report }: { report: Report }) {
  const [preview, setPreview] = useState<Preview>();
  const [support, setSupport] = useState(false);
  const [training, setTraining] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [item, setItem] = useState<Transfer>();
  const { synthetic, id, controls } = report.session;
  const legacy = !synthetic && controls === "unknown";
  const prepare = useCallback(async () => {
    setError("");
    setBusy(true);
    setPreview(undefined);
    setItem(undefined);
    setSupport(false);
    setTraining(false);
    setCode("");
    try {
      setPreview(await execute<Preview>({ op: "preview", id }));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }, [id]);
  useEffect(() => {
    if (!synthetic && !legacy) void prepare();
  }, [synthetic, legacy, prepare]);
  const valid = /^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{12}$/.test(code);
  const submit = async () => {
    if (!preview || busy || !support || !valid) return;
    setError("");
    setBusy(true);
    try {
      const answer = await execute<Transfer>({
        op: "share",
        preview: preview.preview,
        code,
        support,
        training,
      });
      setItem(answer);
      setCode("");
      setSupport(false);
      setTraining(false);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="panel privacybox">
      <h2>Сводка для поддержки</h2>
      <p>
        В отчёт входят час начала UTC, симптом, случайный номер сеанса,
        интервалы, счётчики, отметки, версия правил, результаты и основания
        гипотез. Сырые попытки и адреса не передаются.
      </p>
      {legacy && (
        <p>Передача недоступна для старого формата. Начните новый сеанс.</p>
      )}
      {synthetic && (
        <p>Ничего не отправлено. Эта учебная запись остаётся на устройстве.</p>
      )}
      <details>
        <summary>
          Посмотреть точный состав отчёта <ChevronDown />
        </summary>
        <pre>{JSON.stringify(preview?.summary ?? report.summary, null, 2)}</pre>
      </details>
      {error && (
        <div className="notice" role="alert">
          {error}
          <button onClick={prepare}>Обновить просмотр</button>
        </div>
      )}
      {item ? (
        <>
          <Receipt item={item} />
          <p>
            Проверить статус, отозвать доступ и удалить копию можно в разделе
            «Приватность».
          </p>
          {item.state === "rejected" && (
            <button className="secondary" onClick={prepare}>
              Ввести другой код
            </button>
          )}
        </>
      ) : preview ? (
        <form
          className="share-form"
          onSubmit={(event) => {
            event.preventDefault();
            void submit();
          }}
        >
          <div>
            <label htmlFor="support-code">Код из обращения</label>
            <input
              id="support-code"
              value={code}
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="12 символов"
              maxLength={16}
              required
              onChange={(event) =>
                setCode(
                  event.target.value
                    .toUpperCase()
                    .replace(/[-\s]/g, "")
                    .slice(0, 12),
                )
              }
            />
            {code.length > 0 && !valid && (
              <small>
                Нужно 12 латинских букв или цифр. Код не содержит I, O, 0 и 1.
              </small>
            )}
          </div>
          <div>
            <b>
              {controls === "local"
                ? "Получатель на этом устройстве"
                : "Получатель"}
            </b>
            {preview.company && <p>{preview.company}</p>}
            <small>{preview.recipient}</small>
            <small>
              Проверьте адрес у оператора. Срок кода — до{" "}
              {preview.grant_seconds} сек. с момента выдачи.
            </small>
          </div>
          <label className="check">
            <input
              type="checkbox"
              checked={support}
              onChange={(e) => setSupport(e.target.checked)}
            />
            <span>
              Передать эту сводку в поддержку по коду обращения на срок до{" "}
              {preview.report_days} сут.
            </span>
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={training}
              onChange={(e) => setTraining(e.target.checked)}
            />
            <span>
              Разрешить использовать сводку для обучения после подтверждения
              результата. По желанию.
            </span>
          </label>
          <div className="buttons">
            <button
              className="primary"
              type="submit"
              disabled={!support || !valid || busy}
            >
              <Send />
              {busy ? "Отправляем…" : "Передать отчёт"}
            </button>
            <small>
              Без связи повторяем до {preview.grant_seconds} сек., пока
              приложение открыто. Код может истечь раньше.
            </small>
          </div>
        </form>
      ) : (
        busy && <p role="status">Готовим сводку…</p>
      )}
    </section>
  );
}

export function Transfers() {
  const [items, setItems] = useState<Transfer[]>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState("");
  const reload = useCallback(async () => {
    try {
      setItems(await execute<Transfer[]>({ op: "transfers" }));
    } catch (e) {
      setError(String(e));
    }
  }, []);
  useEffect(() => refreshWhileVisible(reload, 5000), [reload]);
  async function act(id: string, action: "locate" | "revoke" | "erase") {
    if (busy) return;
    setBusy(true);
    setError("");
    setConfirm("");
    try {
      await execute<Transfer>(
        action === "locate"
          ? { op: "locate", id }
          : { op: "withdraw", id, erase: action === "erase" },
      );
    } catch (e) {
      setError(String(e));
    } finally {
      await reload();
      setBusy(false);
    }
  }
  return (
    <section className="panel privacybox transfers">
      <h2>
        <ShieldCheck /> Отправки и доступ
      </h2>
      <p>
        До пяти отправок в очереди. Без связи повторяем в пределах срока
        разрешения, максимум 10 минут. Удаление сеанса останавливает повтор.
        Полученную сервером копию удаляйте отдельно здесь.
      </p>
      {error && (
        <div className="notice" role="alert">
          {error}
          <button
            onClick={() => {
              setError("");
              void reload();
            }}
          >
            Обновить
          </button>
        </div>
      )}
      {!items ? (
        <p role="status">Проверяем квитанции…</p>
      ) : items.length === 0 ? (
        <p>Нет активных отправок или недавних квитанций.</p>
      ) : (
        items.map((item) => (
          <div key={item.id} className="transfer">
            <Receipt item={item} />
            {confirm === item.id ? (
              <div className="buttons">
                <b>Остановить отправку и удалить копию из обращения?</b>
                <button
                  className="danger"
                  onClick={() => act(item.id, "erase")}
                >
                  Подтвердить удаление
                </button>
                <button className="secondary" onClick={() => setConfirm("")}>
                  Назад
                </button>
              </div>
            ) : (
              <div className="buttons">
                {item.state === "unconfirmed" && (
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() => act(item.id, "locate")}
                  >
                    Запросить квитанцию
                  </button>
                )}
                {item.state === "linked" && (
                  <button
                    disabled={busy}
                    className="secondary"
                    onClick={() => act(item.id, "revoke")}
                  >
                    Отозвать доступ
                  </button>
                )}
                {item.state !== "erased" && item.state !== "rejected" && (
                  <button
                    disabled={busy}
                    className="danger"
                    onClick={() => setConfirm(item.id)}
                  >
                    {item.state === "queued"
                      ? "Отменить отправку"
                      : "Удалить копию с сервера"}
                  </button>
                )}
              </div>
            )}
          </div>
        ))
      )}
      <small>
        Квитанция хранится до конца срока доступа. После удаления или отказа
        остаётся отметка на 24 часа. Без ответа сервера можно запросить
        квитанцию вручную.
      </small>
    </section>
  );
}
