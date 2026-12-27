"use strict";
const accounts = ND_BOOK;
const stories = {
  admin: [
    "Настройте свою компанию",
    "Начните с оформления. Все изменения останутся на этом компьютере.",
    [
      "Замените название и логотип",
      "Откройте «Профиль», выберите цвета и добавьте учебные контакты. Сверьте результат в предпросмотре.",
    ],
    [
      "Рассчитайте стоимость",
      "В разделе «Правила и тарифы» введите лимит и ставки. Меняйте количество линий и наблюдайте за суммой.",
    ],
    [
      "Проверьте готовность",
      "В разделе «Запуск» проверьте оба узла. Откройте страницу абонента и убедитесь, что она оформлена в цветах компании.",
    ],
  ],
  agent: [
    "Разберите прерывание звонка",
    "Посмотрите, какие данные попадают на первую линию и как добавить результат помощи.",
    [
      "Откройте DEMO-401",
      "В карточке есть сравнение Wi-Fi и кабеля. Сопоставьте ответы шлюза и двух контрольных точек.",
    ],
    [
      "Создайте проверку",
      "Выберите DEMO-402 и выдайте код. В настольном приложении подключите компанию по адресу http://127.0.0.1:8710. Передавайте только учебную сводку.",
    ],
    [
      "Запишите решение",
      "Укажите итог проверки, выполненное действие и время оператора. При нехватке данных передайте обращение инженеру.",
    ],
  ],
  engineer: [
    "Найдите общий сбой",
    "Сравните контрольные узлы. Данные ограничены теми узлами, которые разрешены вашей роли.",
    [
      "Сверьте время",
      "Посмотрите на группы совпадений по часу. На стенде есть три отдельные учебные линии с ухудшением на узле A.",
    ],
    [
      "Сравните два узла",
      "Убедитесь, что оценки доступности и число наблюдений достаточны. Совпадение по времени само по себе не доказывает причину.",
    ],
    [
      "Проверьте гипотезу",
      "Свяжите обращения, если для этого достаточно данных. После изменения условий понадобится повторный замер.",
    ],
  ],
  supervisor: [
    "Оцените работу поддержки",
    "В примерах есть две группы пилота и обращения вне него. Суммы условные, пользователи вымышлены.",
    [
      "Проверьте начисление",
      "Сравните число привязок и уникальных линий. Обратите внимание на лимит оплаты и разовое подключение.",
    ],
    [
      "Сопоставьте затраты",
      "Изучите выезды, затраты на решение и повторы за семь дней. Не делайте выводов об экономии на учебных данных.",
    ],
    [
      "Сохраните отчёт",
      "Выберите месяц, скачайте CSV или откройте печатную форму. В ней нет логина сотрудника и сведений об отдельных обращениях.",
    ],
  ],
};
const item = (id) => document.getElementById(id);
let role = "admin";
let frame = -1;
let generation = 0;
let hideTimer;
function visible(on) {
  clearTimeout(hideTimer);
  for (const name of ["key", "otp"]) item(name).type = on ? "text" : "password";
  item("reveal").textContent = on ? "Скрыть данные" : "Показать данные";
  if (on) hideTimer = setTimeout(() => visible(false), 15000);
}
function invalidate() {
  generation += 1;
  frame = -1;
  item("otp").value = "";
  document.querySelector('[data-field="otp"]').disabled = true;
  if (item("status").textContent === "Код скопирован")
    item("status").textContent = "";
}
function usable() {
  return !document.hidden && Date.now() % 30000 < 25000;
}
async function refresh() {
  const time = Math.floor(Date.now() / 1000);
  const remaining = 30 - (time % 30);
  if (!usable()) {
    if (frame !== -1) invalidate();
    item("remaining").textContent = "· новый через " + remaining + " с";
    return;
  }
  item("remaining").textContent = "· ещё " + remaining + " с";
  const step = Math.floor(time / 30);
  if (frame === step) return;
  const chosen = role;
  invalidate();
  const version = generation;
  frame = step;
  const copy = document.querySelector('[data-field="otp"]');
  try {
    const secret = Uint8Array.from(atob(accounts[chosen].seed), (letter) =>
      letter.charCodeAt(0),
    );
    const key = await crypto.subtle.importKey(
      "raw",
      secret,
      { name: "HMAC", hash: "SHA-1" },
      false,
      ["sign"],
    );
    const counter = new ArrayBuffer(8);
    new DataView(counter).setBigUint64(0, BigInt(step));
    const signed = await crypto.subtle.sign("HMAC", key, counter);
    const mac = new DataView(signed);
    const offset = mac.getUint8(mac.byteLength - 1) & 15;
    const code = ((mac.getUint32(offset) & 0x7fffffff) % 1000000)
      .toString()
      .padStart(6, "0");
    if (version !== generation) return;
    if (usable() && Math.floor(Date.now() / 30000) === step) {
      item("otp").value = code;
      copy.disabled = false;
    } else invalidate();
  } catch {
    if (version !== generation) return;
    item("status").textContent =
      "Откройте эту страницу локально в Chrome или Safari.";
  }
}
function select(name) {
  role = name;
  invalidate();
  visible(false);
  for (const button of document.querySelectorAll("nav button"))
    button.setAttribute("aria-pressed", String(name === button.dataset.role));
  const [title, description, ...steps] = stories[name];
  item("story").textContent = title;
  item("lead").textContent = description;
  item("steps").replaceChildren(
    ...steps.map(([head, detail]) => {
      const point = document.createElement("li");
      const wrap = document.createElement("div");
      const label = document.createElement("b");
      const hint = document.createElement("p");
      label.textContent = head;
      hint.textContent = detail;
      wrap.append(label, hint);
      point.append(wrap);
      return point;
    }),
  );
  item("login").value = name;
  item("key").value = accounts[name].key;
  item("role").textContent = name;
  item("status").textContent = "";
  void refresh();
}
for (const button of document.querySelectorAll("[data-role]"))
  button.onclick = () => select(button.dataset.role);
for (const button of document.querySelectorAll("[data-field]")) {
  button.onclick = async () => {
    const id = button.dataset.field;
    const field = item(id);
    const chosen = role;
    try {
      if (id === "otp") {
        await refresh();
        if (!usable() || Math.floor(Date.now() / 30000) !== frame) return;
      }
      if (!field.value || chosen !== role) return;
      await navigator.clipboard.writeText(field.value);
      if (chosen === role)
        item("status").textContent = {
          login: "Логин скопирован",
          key: "Ключ скопирован",
          otp: "Код скопирован",
        }[id];
    } catch {
      if (chosen !== role) return;
      visible(true);
      field.select();
      item("status").textContent = "Скопируйте выделенный текст";
    }
  };
}
item("reveal").onclick = () => visible(item("key").type === "password");
document.addEventListener("visibilitychange", () => {
  visible(false);
  if (document.hidden) invalidate();
  else void refresh();
});
if (location.protocol === "file:") {
  select(role);
  setInterval(refresh, 500);
} else {
  document.body.textContent =
    "Панель предназначена только для локального открытия.";
}
