export function refreshWhileVisible(
  action: () => Promise<void>,
  delay: number,
) {
  let timer: number | undefined;
  let running = false;
  async function update() {
    if (running) return;
    running = true;
    try {
      await action();
    } finally {
      running = false;
    }
  }
  function visibility() {
    window.clearInterval(timer);
    if (!document.hidden) {
      void update();
      timer = window.setInterval(update, delay);
    }
  }
  document.addEventListener("visibilitychange", visibility);
  if (document.hidden) void update();
  else visibility();
  return () => {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", visibility);
  };
}
