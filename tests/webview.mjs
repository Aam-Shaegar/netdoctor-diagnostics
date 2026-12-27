(async () => {
  const invoke = window.__TAURI_INTERNALS__.invoke;
  const wait = async (test) => {
    for (let attempt = 0; attempt < 100; ++attempt) {
      if (test()) return;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw Error("Нет подтверждения экрана");
  };
  const page = (heading) =>
    document.querySelector("h1")?.textContent === heading;
  const state = await invoke("execute", { input: { op: "state" } });
  if (state.active) {
    await wait(
      () =>
        page("Фоновое наблюдение") &&
        document.querySelector("button.record") &&
        document.querySelector("progress"),
    );
    return invoke("observed", { result: "background" });
  }
  await wait(() => page("Проверка связи"));
  const button = Array.from(document.querySelectorAll("button")).find((item) =>
    item.textContent.includes("Пример E8"),
  );
  if (!button) throw Error("Нет E8");
  button.click();
  await wait(
    () =>
      page("Разбор эпизода") &&
      document
        .querySelector(".advice h2")
        ?.textContent.includes("По кабелю связь стабильна") &&
      document.querySelector(".stats")?.textContent.includes("19 из 180"),
  );
  const jump = document.querySelector(".bookmarks button");
  if (!jump?.textContent.includes("01:25")) throw Error("Нет отметки");
  jump.click();
  await wait(() => {
    const text = document.querySelector(".readings")?.textContent;
    return (
      text?.includes("01:25") &&
      text.includes("Шлюз · Нет ответа") &&
      text.includes("TCP к узлу A · Нет замера")
    );
  });
  return invoke("observed", { result: "example" });
})().catch(() =>
  window.__TAURI_INTERNALS__.invoke("observed", { result: "failed" }),
);
