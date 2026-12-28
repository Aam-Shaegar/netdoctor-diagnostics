import ipaddress
import re
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, field_validator, model_validator

from common.files import protected
from common.signals import Body
from common.site import Site, dns_name
from deploy.offline import NAMES, manifest, references

Account = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
Image = Annotated[str, Field(min_length=76, max_length=360)]
POINTS = ("alpha", "beta")
OBSERVERS = ("east", "west")
NODES = ("cabinet", *POINTS, *OBSERVERS)
USERS = {"api": "nd_api", "worker": "nd_delivery"}
RESERVED = {"postgres", "public", "nd_review", *USERS.values()}


def image_address(value: str) -> str:
    if not re.fullmatch(
        r"[a-z0-9.-]+(?::[1-9][0-9]{0,4})?(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+@sha256:[0-9a-f]{64}",
        value,
    ):
        raise ValueError("Укажите образ с адресом реестра и sha256")
    host = urlsplit("https://" + value.split("/")[0])
    if not dns_name(host.hostname or "") or host.port == 0 or len(set(value[-64:])) == 1:
        raise ValueError("Нужны домен реестра и действительный идентификатор образа")
    return value


class DataSource(Body):
    host: str
    port: int = Field(default=5432, ge=1, le=65535, strict=True)
    name: Account = "netdoctor"
    owner: Account = "nd_owner"
    api: Account = "nd_cabinet"
    worker: Account = "nd_worker"

    @model_validator(mode="after")
    def roles(self) -> Self:
        accounts = {self.owner, self.api, self.worker}
        if (
            len(accounts) != 3
            or accounts.intersection(RESERVED)
            or any(user.startswith("pg_") for user in accounts)
        ):
            raise ValueError("Нужны разные имена владельца, API и очереди")
        if (
            not self.host.isascii()
            or not dns_name(self.host)
            or self.name in {"postgres", "template0", "template1"}
        ):
            raise ValueError("Нужны домен сервера и отдельная база компании")
        return self


class Deployment(Body):
    format: Literal["deployment.v1", "deployment.offline.v1"]
    environment: Literal["staging", "production"]
    site: Site
    database: DataSource
    administrator: str = Field(pattern=r"^[a-z0-9_-]{2,40}$")
    application: Image
    point: Image
    edge: Image | None = None
    east: str
    west: str
    uid: int = Field(default=10001, ge=1, le=2_147_483_647, strict=True)
    gid: int = Field(default=10001, ge=1, le=2_147_483_647, strict=True)

    @field_validator("east", "west")
    @classmethod
    def observer(cls, value: str) -> str:
        address = ipaddress.ip_address(value)
        if "%" in value or any(
            (
                address.is_loopback,
                address.is_multicast,
                address.is_unspecified,
                address.is_link_local,
                address.is_reserved,
                getattr(address, "ipv4_mapped", None),
            )
        ):
            raise ValueError("Укажите отдельный выходной IP наблюдателя")
        return str(address)

    @model_validator(mode="after")
    def separate(self) -> Self:
        self.check_images()
        if self.site.local or any(
            urlsplit(url).port for url in (self.site.service, self.site.alpha, self.site.beta)
        ):
            raise ValueError("Для этой поставки нужны адреса HTTPS без порта")
        if self.east == self.west or self.point[-64:] == self.application[-64:]:
            raise ValueError("Проверьте разные площадки и разные образы процессов")
        return self

    def check_images(self) -> None:
        if self.format == "deployment.v1":
            image_address(self.application)
            image_address(self.point)
            if self.edge is not None:
                raise ValueError("Шлюз поставки с реестром закреплён в Compose")
            return
        arches = set()
        digests = set()
        for role in ("application", "point", "edge"):
            match = NAMES.fullmatch(getattr(self, role) or "")
            if not match or match[2] != role or len(set(match[3])) == 1:
                raise ValueError("Для отдельной поставки нужны точные имена трёх локальных образов")
            arches.add(match[1])
            digests.add(match[3])
        if len(arches) != 1 or len(digests) != 3:
            raise ValueError("Нужны разные образы одной архитектуры")

    def verify_bundle(self, bundle: Path) -> None:
        wanted = references(manifest(bundle))
        if any(getattr(self, key) != wanted[key] for key in ("application", "point", "edge")):
            raise ValueError("План рассчитан на другую сборку")

    @classmethod
    def load(cls, source: Path) -> Self:
        return cls.model_validate_json(protected(source, 16384))

    def host(self, node: str) -> str:
        if node not in ("cabinet", *POINTS):
            raise ValueError("У наблюдателя нет входящего адреса")
        origin = self.site.service if node == "cabinet" else getattr(self.site, node)
        return str(urlsplit(origin).hostname)


def wizard(bundle: Path | None = None) -> Deployment:
    def ask(title: str, default: str = "") -> str:
        hint = f" [{default}]" if default else ""
        return input(title + hint + " > ").strip() or default

    def url(title: str) -> str:
        address = ask(title).removesuffix("/")
        return address if "://" in address else "https://" + address

    names = references(manifest(bundle)) if bundle else None
    print("Только параметры площадок. Пароли и ключи вводить не нужно.")
    mode = ask("Среда (staging или production)", "staging")
    site = Site(
        format="site.v1",
        organization=ask("Код компании"),
        service=url("Домен кабинета"),
        alpha=url("Домен контрольного узла A"),
        beta=url("Домен контрольного узла B"),
    )
    owner = ask("Логин первого администратора", "owner")
    source = DataSource(
        host=ask("Домен PostgreSQL"),
        port=int(ask("Порт БД", "5432")),
        name=ask("Имя БД", "netdoctor"),
        owner=ask("Роль владельца БД", "nd_owner"),
    )
    return Deployment.model_validate(
        {
            "format": "deployment.offline.v1" if names else "deployment.v1",
            "environment": mode,
            "site": site,
            "database": source,
            "administrator": owner,
            "east": ask("Выходной IP наблюдателя east"),
            "west": ask("Выходной IP наблюдателя west"),
            "application": names["application"] if names else ask("Образ кабинета с @sha256"),
            "point": names["point"] if names else ask("Образ узла с @sha256"),
            "edge": names["edge"] if names else None,
        }
    )
