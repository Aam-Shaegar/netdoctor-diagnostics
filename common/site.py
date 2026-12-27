import re
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, model_validator

from .environment import managed
from .signals import Body

LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def dns_name(host: str) -> bool:
    labels = host.split(".")
    return (
        len(host) <= 253
        and len(labels) >= 2
        and labels[-1].isalpha()
        and len(labels[-1]) >= 2
        and labels[-1] not in {"localhost", "local"}
        and all(LABEL.fullmatch(label) for label in labels)
    )


def public_origin(value: str) -> str:
    if not re.fullmatch(r"https://[a-z0-9.-]+(?::[1-9][0-9]{0,4})?", value):
        raise ValueError("Укажите HTTPS-адрес без пути и параметров")
    parts = urlsplit(value)
    if not parts.hostname or not dns_name(parts.hostname) or parts.port == 443:
        raise ValueError("Нужно полное доменное имя без стандартного порта")
    return parts.hostname


class Site(Body):
    format: Literal["site.v1"]
    organization: str = Field(pattern=r"^[a-z0-9_-]{2,40}$")
    service: str = Field(max_length=280)
    alpha: str = Field(max_length=280)
    beta: str = Field(max_length=280)

    @property
    def local(self) -> bool:
        return self.service.startswith("http://")

    @model_validator(mode="after")
    def origins(self) -> Self:
        addresses = (self.service, self.alpha, self.beta)
        if self.local and not managed():
            if (
                not all(
                    re.fullmatch(r"http://(?:127\.0\.0\.1|localhost):[1-9][0-9]{0,4}", address)
                    for address in addresses
                )
                or len({urlsplit(address).port for address in addresses}) != 3
            ):
                raise ValueError("Для локального стенда нужны три разных порта")
        elif len({public_origin(address) for address in addresses}) != 3:
            raise ValueError("Для кабинета и двух точек нужны разные доменные имена")
        return self

    @classmethod
    def load(cls, path: Path) -> Self:
        with path.open("rb") as source:
            data = source.read(4097)
        if len(data) > 4096:
            raise ValueError("Слишком большой файл параметров сайта")
        return cls.model_validate_json(data)
