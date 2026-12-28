import {
  StrictMode,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
} from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  House,
  Menu,
  NotebookText,
  Printer,
  Search,
  X,
} from "lucide-react";
import {
  book,
  byId,
  groups,
  locationKey,
  search,
  type Chapter,
} from "./library";
import { Home } from "./Home";
import { Memo } from "./Memo";
import "./style.css";

function Navigation({ id, close }: { id: string; close?: () => void }) {
  const group = byId.get(id)?.group || groups[0]!;
  return (
    <nav
      className="sidebar"
      aria-label="Разделы руководства"
      onClick={(e) => {
        if ((e.target as Element).closest("a")) close?.();
      }}
    >
      <div className="brand">
        <a href="#home">
          <svg viewBox="0 0 42 42" width="38" height="38" aria-hidden="true">
            <rect width="42" height="42" rx="12" fill="#103b3b" />
            <path
              d="M7 22h7l3-9 5 17 4-12 3 4h6"
              stroke="#88efc6"
              strokeWidth="3"
              fill="none"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <circle cx="31" cy="11" r="2" fill="white" />
          </svg>
          <span>
            NetDoctor<small>Руководство</small>
          </span>
        </a>
        {close && (
          <button
            type="button"
            className="tool"
            aria-label="Закрыть разделы"
            onClick={close}
          >
            <X size={20} />
          </button>
        )}
      </div>
      <div className="outline">
        <a
          className="pinned"
          href="#home"
          aria-current={id === "home" ? "page" : undefined}
        >
          <House size={17} />
          Главная
        </a>
        <a
          className="pinned"
          href="#memo"
          aria-current={id === "memo" ? "page" : undefined}
        >
          <NotebookText size={17} />
          Памятка абонента
        </a>
        <div className="navtitle">
          Оглавление<span>{book.pages.length}</span>
        </div>
        {groups.map((name) => {
          const pages = book.pages.filter((p) => p.group === name);
          return (
            <details key={name} open={group === name}>
              <summary>
                <ChevronDown size={16} />
                {name}
              </summary>
              {pages.map((page) => (
                <a
                  key={page.id}
                  href={"#" + page.id}
                  aria-current={id === page.id ? "page" : undefined}
                >
                  {page.title}
                </a>
              ))}
            </details>
          );
        })}
      </div>
    </nav>
  );
}

function Results({ term, reset }: { term: string; reset: () => void }) {
  const [limit, setLimit] = useState(18);
  const results = search(term);
  const clear = () => {
    reset();
    window.scrollTo(0, 0);
  };
  return (
    <div className="results">
      <span className="eyebrow">
        <Search size={16} />
        Локальный поиск
      </span>
      <h1>Результаты поиска</h1>
      <p role="status">
        {results.length
          ? "Найдено разделов · " + results.length
          : "Совпадений нет. Попробуйте другое слово или его начало."}
      </p>
      <div className="matches">
        {results.slice(0, limit).map(({ item, preview }) => (
          <a href={"#" + item.id} key={item.id} onClick={clear}>
            <small>
              {item.group} / {item.title}
            </small>
            <b>{item.label}</b>
            <span>{preview}</span>
          </a>
        ))}
      </div>
      {results.length > limit ? (
        <button
          className="primary"
          type="button"
          onClick={() => setLimit((n) => n + 18)}
        >
          Показать ещё
        </button>
      ) : null}
      <button className="secondary" type="button" onClick={clear}>
        Завершить поиск
      </button>
    </div>
  );
}

function Article({ chapter }: { chapter: Chapter }) {
  const body = useRef<HTMLElement>(null);
  const [message, setMessage] = useState("");
  const index = book.pages.indexOf(chapter);
  useEffect(() => {
    const root = body.current!;
    const remove = Array.from(root.querySelectorAll("pre")).map((pre) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "copy";
      button.textContent = "Копировать";
      button.setAttribute("aria-label", "Копировать блок");
      const box = document.createElement("div");
      box.className = "sample";
      pre.before(box);
      box.append(button, pre);
      button.onclick = async () => {
        try {
          await navigator.clipboard.writeText(pre.textContent || "");
          setMessage("Блок скопирован");
        } catch {
          const selection = window.getSelection();
          const range = document.createRange();
          range.selectNodeContents(pre);
          selection?.removeAllRanges();
          selection?.addRange(range);
          setMessage("Блок выделен. Используйте команду копирования.");
        }
      };
      return () => {
        box.before(pre);
        box.remove();
      };
    });
    return () => remove.forEach((f) => f());
  }, []);
  useEffect(() => {
    if (!message) return;
    const id = setTimeout(() => setMessage(""), 2600);
    return () => clearTimeout(id);
  }, [message]);
  return (
    <div className="reading">
      <div className="col">
        <span className="eyebrow">
          <BookOpen size={16} />
          {chapter.group}
        </span>
        <article
          ref={body}
          className="chapter"
          dangerouslySetInnerHTML={{ __html: chapter.html }}
        />
        <div className="turn">
          {[book.pages[index - 1], book.pages[index + 1]].map((item, i) =>
            item ? (
              <a key={i} href={"#" + item.id}>
                {i === 0 ? <ArrowLeft size={18} /> : null}
                <span>
                  <small>
                    {i === 0 ? "Предыдущая глава" : "Следующая глава"}
                  </small>
                  {item.title}
                </span>
                {i === 1 ? <ArrowRight size={18} /> : null}
              </a>
            ) : (
              <span key={i} />
            ),
          )}
        </div>
      </div>
      {chapter.toc.length > 0 && (
        <aside aria-label="В этой главе" className="toc">
          <b>В этой главе</b>
          {chapter.toc.map((h) => (
            <a key={h.id} href={"#" + h.id}>
              {h.title}
            </a>
          ))}
        </aside>
      )}
      {message && (
        <div className="toast" role="status">
          <Check size={18} />
          {message}
        </div>
      )}
    </div>
  );
}

function focusHeading(route: string, main: RefObject<HTMLElement | null>) {
  const target =
    (route.includes("/") && document.getElementById(route)) ||
    main.current?.querySelector("h1");
  if (target instanceof HTMLElement) {
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
  }
  if (route.includes("/") && target) target.scrollIntoView();
  else window.scrollTo(0, 0);
}

function App() {
  const [route, setRoute] = useState(locationKey);
  const [query, setQuery] = useState("");
  const [menu, setMenu] = useState(false);
  const term = query.trim();
  const field = useRef<HTMLInputElement>(null);
  const drawer = useRef<HTMLDialogElement>(null);
  const main = useRef<HTMLElement>(null);
  const id = route.split("/")[0]!;
  const chapter = byId.get(id);
  const title = term
    ? "Поиск"
    : chapter?.title || (id === "memo" ? "Памятка абонента" : "Главная");
  useEffect(() => {
    function go() {
      setQuery("");
      drawer.current?.close();
      setRoute(locationKey());
    }
    function hotkey(e: KeyboardEvent) {
      if (drawer.current?.open) return;
      if (
        ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") ||
        (e.key === "/" && !(e.target instanceof HTMLInputElement))
      ) {
        e.preventDefault();
        field.current?.focus();
        field.current?.select();
      }
      if (e.key === "Escape" && document.activeElement === field.current) {
        setQuery("");
        field.current?.blur();
      }
    }
    window.addEventListener("hashchange", go);
    window.addEventListener("keydown", hotkey);
    return () => {
      window.removeEventListener("hashchange", go);
      window.removeEventListener("keydown", hotkey);
    };
  }, []);
  useLayoutEffect(() => {
    document.title = title + " · NetDoctor";
    if (!term) focusHeading(route, main);
    else window.scrollTo(0, 0);
  }, [route, title, Boolean(term)]);
  useEffect(() => {
    if (menu) drawer.current?.showModal();
  }, [menu]);
  return (
    <>
      <div className="shell">
        <div
          className="rail"
          onClick={(e) => {
            if ((e.target as Element).closest("a")) setQuery("");
          }}
        >
          <Navigation id={id} />
        </div>
        <div className="workspace">
          <header className="bar">
            <button
              type="button"
              className="tool mobile"
              aria-label="Открыть разделы"
              onClick={() => setMenu(true)}
            >
              <Menu size={21} />
            </button>
            <div className="crumb">
              <a href="#home" onClick={() => setQuery("")}>
                Руководство
              </a>
              <ChevronRight size={15} />
              <span>{title}</span>
            </div>
            <label className="find">
              <Search size={18} />
              <input
                ref={field}
                type="search"
                autoComplete="off"
                maxLength={96}
                aria-label="Поиск по руководству"
                placeholder="Поиск по руководству"
                value={query}
                onChange={(e) => setQuery(e.currentTarget.value)}
              />
              {query ? (
                <button
                  aria-label="Сбросить поиск"
                  type="button"
                  onClick={() => {
                    setQuery("");
                    field.current?.focus();
                  }}
                >
                  <X size={17} />
                </button>
              ) : (
                <kbd>/</kbd>
              )}
            </label>
            {!term && (
              <button
                type="button"
                className="tool print-page"
                aria-label="Печать"
                onClick={() => window.print()}
              >
                <Printer size={18} />
              </button>
            )}
          </header>
          <main ref={main}>
            {term ? (
              <Results key={term} term={term} reset={() => setQuery("")} />
            ) : chapter ? (
              <Article key={chapter.id} chapter={chapter} />
            ) : id === "memo" ? null : (
              <Home />
            )}
            {id === "memo" && (
              <div hidden={Boolean(term)}>
                <Memo />
              </div>
            )}
          </main>
        </div>
      </div>
      <dialog
        aria-label="Оглавление"
        ref={drawer}
        onClose={() => setMenu(false)}
        onClick={(e) => {
          if (e.target === drawer.current) drawer.current?.close();
        }}
      >
        {menu && (
          <Navigation
            id={id}
            close={() => {
              drawer.current?.close();
              setQuery("");
            }}
          />
        )}
      </dialog>
    </>
  );
}
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
