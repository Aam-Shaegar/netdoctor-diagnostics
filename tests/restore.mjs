requestAnimationFrame(() =>
  window.__TAURI_INTERNALS__.invoke("observed", {
    result:
      document.querySelector("h1")?.textContent === "Разбор эпизода" &&
      !document.hidden
        ? "restored"
        : "failed",
  }),
);
