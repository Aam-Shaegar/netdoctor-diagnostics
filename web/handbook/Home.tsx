import { useState } from "react";
import {
  ArrowRight,
  BadgeCheck,
  ClipboardList,
  FileDown,
  Headphones,
  Laptop,
  Play,
  Server,
  Settings2,
  TrendingDown,
} from "lucide-react";
import { book, source, titleOf } from "./library";

const paths = [
  {
    name: "Показ",
    icon: Play,
    links: [
      [
        "operations-preview",
        "Запустите учебный кабинет",
        "Четыре роли и обращения на одном компьютере",
      ],
      [
        "operations-studio",
        "Примерьте оформление компании",
        "Логотип, контакты, сроки и тарифы без подключения к серверу",
      ],
      [
        "operations-pilot",
        "Оцените эффект пилота",
        "Сравните затраты на решение и повторные обращения",
      ],
    ],
  },
  {
    name: "Компания",
    icon: Settings2,
    links: [
      [
        "operations-company",
        "Задайте стиль и контакты",
        "Оформите страницу установки и сохраните профиль поддержки",
      ],
      [
        "operations-team",
        "Пригласите сотрудников",
        "Первый вход, второй фактор и назначение ролей",
      ],
      [
        "operations-launch",
        "Проверьте готовность",
        "Пройдите условия запуска и проверьте расчёт до сохранения",
      ],
    ],
  },
  {
    name: "Абонент",
    icon: Laptop,
    links: [
      [
        "user-install",
        "Установите приложение",
        "Выберите сборку своей системы и проверьте издателя",
      ],
      [
        "user-connection",
        "Подключите компанию",
        "Сверьте адрес, получателя и контрольные точки",
      ],
      [
        "user-subscriber",
        "Отметьте сбой",
        "Сравните условия и решите, передавать ли сводку",
      ],
    ],
  },
  {
    name: "Поддержка",
    icon: Headphones,
    links: [
      [
        "user-provider",
        "Откройте обращение",
        "Проверки, передача инженеру и повтор после исправления",
      ],
      [
        "api-sharing",
        "Разберите ошибку передачи",
        "Срок кода, квитанция, повтор и удаление отчёта",
      ],
      [
        "integrations-tickets",
        "Сверьте систему заявок",
        "Подтверждения и события при подключённом обмене",
      ],
    ],
  },
  {
    name: "Инженер",
    icon: Server,
    links: [
      [
        "operations-planner",
        "Подготовьте план",
        "Три домена, база и две площадки наблюдения",
      ],
      [
        "operations-offline",
        "Установите с диска",
        "Проверьте образы, подготовьте базу и поднимите службы",
      ],
      [
        "operations-verification",
        "Сверьте работающий сайт",
        "Сравните настройки, узлы и файлы с утверждёнными",
      ],
    ],
  },
  {
    name: "Руководитель",
    icon: TrendingDown,
    links: [
      [
        "operations-reporting",
        "Соберите отчёт за месяц",
        "Уникальные линии, полная стоимость и печать",
      ],
      [
        "operations-pilot",
        "Сравните две группы",
        "Порог экономии, зрелость наблюдений и повторы",
      ],
      [
        "ml-prospect",
        "Проверьте границы качества",
        "Прочитайте результаты на искусственных эпизодах",
      ],
    ],
  },
] as const;
const quick = [
  "operations-team",
  "operations-recovery",
  "operations-activity",
  "operations-permissions",
  "operations-maintenance",
  "testing",
];

export function Diagram() {
  return (
    <svg
      className="network"
      viewBox="0 0 360 224"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <pattern id="grid" width="17" height="17" patternUnits="userSpaceOnUse">
          <circle cx="2" cy="2" r="1.15" fill="#b9ffe1" opacity=".21" />
        </pattern>
        <linearGradient id="glass" x1="0" x2="1" y1="0" y2="1">
          <stop stopColor="#20555a" />
          <stop offset="1" stopColor="#133b40" />
        </linearGradient>
      </defs>
      <rect width="360" height="224" fill="url(#grid)" />
      <g stroke="#82dfc4" strokeWidth="1.6">
        <path
          d="M92 37h123q15 0 15 14v29M64 115v52q0 13 13 13h92M207 126h87q12 0 12-13V76"
          strokeDasharray="4 5"
        />
        <path d="M172 145v40h93" />
      </g>
      <rect
        x="79"
        y="58"
        width="185"
        height="108"
        rx="14"
        fill="#0d282d"
        stroke="#719995"
      />
      <rect x="85" y="64" width="173" height="96" rx="10" fill="url(#glass)" />
      <path
        d="M100 84H240M100 106H240M100 128H240M118 74V149M150 74V149M182 74V149M214 74V149"
        stroke="#38716f"
        opacity=".7"
      />
      <path
        d="M98 115h26l14-31 18 55 18-40 9 16h27l12-18 12 18h10"
        stroke="#89f4c9"
        strokeWidth="3.5"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
      <circle
        cx="222"
        cy="97"
        r="7"
        stroke="#9affda"
        fill="#153d43"
        strokeWidth="2"
      />
      <path d="M62 167h219l-5 5q-5 4-10 4H77q-5 0-10-4Z" fill="#b4e7d5" />
      <g fill="#e1fff1" stroke="#f4fff8">
        <rect x="39" y="23" width="58" height="48" rx="13" />
        <rect x="273" y="33" width="54" height="46" rx="12" />
        <rect x="244" y="146" width="62" height="54" rx="14" />
      </g>
      <g stroke="#166153" strokeLinecap="round" strokeWidth="3">
        <path d="M54 43q14-13 28 0M59 49q9-8 18 0M65 55q3-3 6 0" />
        <path d="M289 48h22m-22 8h22m-22 8h13" />
        <path d="M262 174v-3a13 13 0 0 1 26 0v9q0 6-7 6h-4" />
        <rect x="261" y="172" width="6" height="10" rx="3" />
        <rect x="283" y="172" width="6" height="10" rx="3" />
      </g>
    </svg>
  );
}

export function Home() {
  const [active, setActive] = useState(0);
  return (
    <div className="home">
      <div className="banner">
        <div>
          <span className="eyebrow">
            <BadgeCheck size={16} />
            Локальная версия · {book.version}
          </span>
          <h1>
            NetDoctor для
            <br />
            вашей команды
          </h1>
          <p>
            От первого показа до запуска у заказчика. Выберите свою задачу или
            найдите нужную инструкцию.
          </p>
          <a className="cta" href="#memo">
            <FileDown size={18} />
            Памятка для абонента
            <ArrowRight size={17} />
          </a>
        </div>
        <Diagram />
      </div>
      <div className="route-heading">
        <h2>С чего начать</h2>
        <span>Три шага</span>
      </div>
      <div className="roles" role="group" aria-label="Выберите задачу">
        {paths.map(({ icon: Icon, name }, i) => (
          <button
            key={name}
            type="button"
            onClick={() => setActive(i)}
            aria-pressed={i === active}
          >
            <Icon size={16} />
            {name}
          </button>
        ))}
      </div>
      <div className="steps" aria-live="polite">
        {paths[active].links.map(([slug, title, caption], i) => (
          <a key={slug} href={"#" + slug}>
            <span className="num">0{i + 1}</span>
            <span>
              <b>{title}</b>
              <small>{caption}</small>
            </span>
            <ArrowRight size={19} />
          </a>
        ))}
      </div>
      <h2 className="quick-title">
        <ClipboardList size={20} />
        Частые задачи
      </h2>
      <div className="quick">
        {quick.map((key) => (
          <a href={"#" + key} key={key}>
            {titleOf(key)}
            <ArrowRight size={16} />
          </a>
        ))}
      </div>
      <footer>
        {book.pages.length} глав · Поиск работает без сети. Ссылки с символом ↗
        открывают внешние ресурсы.
        <br />
        {book.working ? "Рабочая копия на основе " : "Сборка по версии "}
        <a href={source} target="_blank" rel="noopener noreferrer">
          {book.commit.slice(0, 12)} ↗
        </a>
      </footer>
    </div>
  );
}
