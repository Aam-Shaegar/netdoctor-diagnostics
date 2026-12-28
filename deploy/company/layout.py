import json
import re
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

from cryptography.fernet import Fernet
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from common.files import private, protected
from common.publication import Publication
from common.site import Site, public_origin
from server.partner import PartnerHTTP

from . import SetupError
from .certificates import anchor, endpoint, materials
from .plan import NODES, OBSERVERS, POINTS, USERS, Deployment

ROOT = Path(__file__).resolve().parents[1]
OPTION = re.compile(r"\$\{([A-Z_]+):(?:\?|-\d+)\}")


def compose(layout: str, options: dict[str, str]) -> bytes:
    def replace(token: re.Match[str]) -> str:
        value = options[token[1]]
        if not re.fullmatch(r"[a-zA-Z0-9._:/@ -]+", value):
            raise SetupError("Недопустимый параметр развёртывания")
        return value

    content = OPTION.sub(replace, (ROOT / f"compose.{layout}.yaml").read_text())
    if "$" in content:
        raise SetupError("В составе поставки осталось незаполненное поле")
    return content.encode()


def local_images(document: bytes, kind: str, edge: str) -> bytes:
    text, gateways = re.subn(
        r"(?m)^( +image: )caddy:[a-z0-9.-]+@sha256:[a-f0-9]{64}$",
        rf"\g<1>{edge}",
        document.decode(),
    )
    text, pulls = re.subn(r"(?m)^( +)(image: .+)$", r"\1\2\n\1pull_policy: never", text)
    if gateways != (0 if kind == "observer" else 1) or pulls != gateways + 1:
        raise SetupError("Состав образов не совпал с описанием площадки")
    return text.encode()


def config(plan: Deployment, node: str, publication: str | None = None) -> dict[str, bytes]:
    if node not in NODES:
        raise SetupError("Неизвестный тип сервера")
    kind = "service" if node == "cabinet" else "point" if node in POINTS else "observer"
    values = {
        "ND_ENV": plan.environment,
        "ND_REQUIRE_BINDING": "1",
        "ND_UID": str(plan.uid),
        "ND_GID": str(plan.gid),
        "ND_SECRETS": "./secrets",
        "ND_SITE": node,
        "ND_APP_IMAGE": plan.application,
        "ND_POINT_IMAGE": plan.point,
        "ND_WEB_POINT": plan.site.alpha,
        "ND_ALPHA": plan.site.alpha,
        "ND_BETA": plan.site.beta,
        "ND_INSTALL_ORIGIN": plan.site.service,
        "ND_OBSERVERS": f"{plan.east} {plan.west}",
    }
    out = {}
    if node not in OBSERVERS:
        values["ND_HOST"] = plan.host(node)
        file = kind + ".Caddyfile"
        out[file] = (ROOT / file).read_bytes()
    if node == "cabinet":
        out["compose.override.yaml"] = compose("company", values)
        if publication:
            out["compose.publish.yaml"] = compose(
                "publish",
                {"ND_PUBLICATION_DIR": "./publication", "ND_PUBLICATION_KEY": publication},
            )
    prefix = f"name: netdoctor-{plan.environment}-{node}\n"
    document = compose(kind, values)
    if plan.edge:
        document = local_images(document, kind, plan.edge)
    out["compose.yaml"] = prefix.encode() + document
    return out


def dsn(plan: Deployment, account: str, password: str, ca: str = "/run/secrets/ca") -> str:
    db = plan.database
    return make_conninfo(
        host=db.host,
        port=db.port,
        dbname=db.name,
        user=account,
        password=password,
        sslmode="verify-full",
        sslrootcert=ca,
        connect_timeout=5,
        gssencmode="disable",
        channel_binding="require",
    )


def new_secrets(plan: Deployment, tls: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    result: dict[str, dict[str, bytes]] = {node: {} for node in NODES}
    service = result["cabinet"]
    service["ca"] = tls["db-ca"]
    service["site.json"] = plan.site.model_dump_json(indent=2).encode()
    service["partners"] = b"{}"
    service["vault"] = Fernet.generate_key()
    for purpose in USERS:
        user = getattr(plan.database, purpose)
        service[purpose + "-db"] = dsn(plan, user, secrets.token_urlsafe(36)).encode()
    for node in ("cabinet", *POINTS):
        result[node]["metrics"] = secrets.token_urlsafe(36).encode()
        result[node]["tls-cert"] = tls[node + ".crt"]
        result[node]["tls-key"] = tls[node + ".key"]
    pairs = {point: {name: secrets.token_urlsafe(36) for name in OBSERVERS} for point in POINTS}
    for point in POINTS:
        result[point]["witnesses"] = json.dumps(pairs[point]).encode()
    for name in OBSERVERS:
        result[name]["witness"] = json.dumps(
            {point: pairs[point][name] for point in POINTS}
        ).encode()
    return result


def expected(node: str) -> set[str]:
    if node in OBSERVERS:
        return {"witness"}
    public = {"metrics", "tls-cert", "tls-key"}
    if node in POINTS:
        return public | {"witnesses"}
    return public | {"site.json", "vault", "partners", "ca", "api-db", "worker-db"}


def trusted(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 128:
        raise SetupError("Нужен файл открытого ключа каталога")
    value = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[a-f0-9]{64}", value):
        raise SetupError("Нужен открытый ключ каталога в hex")
    return value


def check(root: Path) -> dict[str, int]:
    if root.is_symlink() or not root.is_dir():
        raise SetupError("Требуется исходный каталог установки")
    plan = Deployment.load(root / "plan.json")
    certificates = {}
    public_keys = set()
    keys: set[str] = set()

    def unique(value: str) -> None:
        if not re.fullmatch("[A-Za-z0-9_-]{48}", value) or value in keys:
            raise SetupError("Для каждой службы нужен отдельный ключ")
        keys.add(value)

    trust = root / "publication.hex"
    publication = trusted(trust) if trust.exists() or trust.is_symlink() else None
    if publication:
        store = root / "cabinet" / "publication"
        if store.is_symlink() or (root / "cabinet").is_symlink():
            raise SetupError("Нужен каталог установщиков без ссылок")
        catalog = Publication.open(store, publication)
        if {f.name for f in store.iterdir()} != set(catalog.contents):
            raise SetupError("В каталоге лишние файлы")
    witnesses: dict[str, dict[str, str]] = {}
    for node in NODES:
        base = root / node
        folder = base / "secrets"
        defaults = config(plan, node, publication)
        wanted = {"secrets", *defaults}
        if node == "cabinet" and publication:
            wanted.add("publication")
        if (
            base.is_symlink()
            or folder.is_symlink()
            or {p.name for p in base.iterdir()} != wanted
            or {p.name for p in folder.iterdir()} != expected(node)
        ):
            raise SetupError(f"Неверный состав каталога {node}")
        for file, content in defaults.items():
            if protected(base / file, 32768) != content:
                raise SetupError(f"Изменилась конфигурация {node}")
        saved = {file: protected(folder / file, 1_048_576) for file in expected(node)}
        if node in OBSERVERS:
            if json.loads(saved["witness"]) != {point: witnesses[point][node] for point in POINTS}:
                raise SetupError("Наблюдатели и узлы не согласованы")
            continue
        days, key = endpoint(plan.host(node), saved["tls-cert"], saved["tls-key"])
        if key in public_keys:
            raise SetupError("Для каждого сервера требуется свой ключ TLS")
        public_keys.add(key)
        certificates[node] = days
        unique(saved["metrics"].decode())
        if node in POINTS:
            pair = json.loads(saved["witnesses"])
            if not isinstance(pair, dict) or set(pair) != set(OBSERVERS):
                raise SetupError("Не заданы независимые наблюдатели")
            for value in pair.values():
                unique(value)
            witnesses[node] = pair
            continue
        if Site.model_validate_json(saved["site.json"]) != plan.site:
            raise SetupError("Открытый профиль не соответствует плану")
        anchor(saved["ca"])
        Fernet(saved["vault"])
        partners = PartnerHTTP.load(folder / "partners")
        if set(partners.organizations()) - {plan.site.organization}:
            raise SetupError("В интеграции указан другой получатель")
        for peer in partners.accounts.values():
            if public_origin(peer.origin) in {plan.host(n) for n in ("cabinet", *POINTS)}:
                raise SetupError("Системе заявок нужен отдельный разрешённый домен")
            if peer.access in keys:
                raise SetupError("Системе заявок нужен собственный ключ")
            keys.add(peer.access)
        for purpose in USERS:
            raw = saved[purpose + "-db"].decode()
            password = conninfo_to_dict(raw)["password"]
            if not isinstance(password, str):
                raise TypeError("Не задан пароль сервиса")
            unique(password)
            if raw != dsn(plan, getattr(plan.database, purpose), password):
                raise SetupError("Подключение БД не соответствует плану")
    return certificates


def reuse(plan: Deployment, previous: Path, data: dict[str, dict[str, bytes]]) -> None:
    old = Deployment.load(previous / "plan.json")
    if (
        previous.is_symlink()
        or old.environment != plan.environment
        or old.database != plan.database
        or old.site.organization != plan.site.organization
        or old.administrator != plan.administrator
    ):
        raise SetupError("Нельзя переносить ключи между разными компаниями, базами и средами")
    for node in NODES:
        base = previous / node
        folder = base / "secrets"
        if base.is_symlink() or folder.is_symlink():
            raise SetupError("Нужны исходные файлы узла без ссылок")
        for file in expected(node) - {"ca", "tls-cert", "tls-key", "site.json"}:
            data[node][file] = protected(folder / file, 1_048_576)


def create(
    source: Path,
    inputs: Path,
    dest: Path,
    *,
    previous: Path | None = None,
    catalog: Path | None = None,
    trust: Path | None = None,
    partner_file: Path | None = None,
) -> dict[str, int]:
    plan = Deployment.load(source)
    if dest.exists() or dest.is_symlink():
        raise FileExistsError
    if inputs.is_symlink():
        raise SetupError("Нужен каталог сертификатов без ссылки")
    files = new_secrets(plan, materials(inputs))
    if previous:
        reuse(plan, previous, files)
        if (previous / "publication.hex").exists() and not catalog:
            raise SetupError("Для обновления повторно укажите каталог и независимый открытый ключ")
    if partner_file:
        original = PartnerHTTP.parse(files["cabinet"]["partners"]).accounts
        supplied = protected(partner_file, 16384)
        target = PartnerHTTP.parse(supplied).accounts
        slug = plan.site.organization
        if set(target) != {slug}:
            raise SetupError("Укажите один адрес системы заявок для организации из плана")
        if original and (set(original) != {slug} or original[slug].origin != target[slug].origin):
            raise SetupError("Для смены получателя сначала завершите обмен и сверку очереди")
        files["cabinet"]["partners"] = supplied
    if bool(catalog) != bool(trust):
        raise SetupError("Для публикации нужен каталог вместе с открытым ключом")
    public = trusted(trust) if trust else None
    if catalog and (
        catalog.is_symlink() or not trust or trust.resolve().is_relative_to(catalog.resolve())
    ):
        raise SetupError("Ключ доверия должен храниться отдельно от каталога")
    dest.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        path = Path(tmp) / "deployment"
        path.mkdir(mode=0o700)
        private(path / "plan.json", plan.model_dump_json(indent=2, exclude_none=True).encode())
        for node, data in files.items():
            (path / node).mkdir(mode=0o700)
            for name, value in config(plan, node, public).items():
                private(path / node / name, value)
            for name, value in data.items():
                private(path / node / "secrets" / name, value)
        if catalog and public:
            publication = Publication.open(catalog, public)
            private(path / "publication.hex", public.encode())
            for filename, content in publication.contents.items():
                private(path / "cabinet" / "publication" / filename, content)
            del publication
        days = check(path)
        dest.mkdir(mode=0o700)
        path.replace(dest)
    return days
