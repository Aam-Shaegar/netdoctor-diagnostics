import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from common.environment import enforce_https
from common.files import secret

from .domain import PartnerFault, TicketEvent


@dataclass(frozen=True)
class Endpoint:
    origin: str
    access: str

    def __post_init__(self) -> None:
        enforce_https(self.origin)
        target = urlsplit(self.origin)
        local = target.hostname in {"127.0.0.1", "localhost", "::1"}
        if (
            not target.hostname
            or target.username is not None
            or target.password is not None
            or target.query
            or target.fragment
            or target.path
            or "\\" in self.origin
            or not self.origin.isascii()
            or not (target.scheme == "https" or (local and target.scheme == "http"))
            or not re.fullmatch(r"[a-zA-Z0-9_-]{40,120}", self.access)
        ):
            raise ValueError("Недопустимый адрес или ключ интеграции")
        if target.port == 0:
            raise ValueError("Недопустимый порт")


class PartnerHTTP:
    def __init__(self, accounts: dict[str, Endpoint]):
        self.accounts = accounts

    @classmethod
    def load(cls, path: Path | None) -> "PartnerHTTP":
        if path is None:
            return cls({})
        return cls.parse(secret(path))

    @classmethod
    def parse(cls, content: bytes) -> "PartnerHTTP":
        def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            fields = dict(pairs)
            if len(fields) != len(pairs):
                raise ValueError("Повтор параметра системы заявок")
            return fields

        data = json.loads(content, object_pairs_hook=unique)
        if not isinstance(data, dict) or not all(
            re.fullmatch(r"[a-z0-9_-]{2,40}", slug)
            and isinstance(value, dict)
            and set(value) == {"origin", "access"}
            and all(isinstance(item, str) for item in value.values())
            for slug, value in data.items()
        ):
            raise ValueError("Неверная конфигурация партнёра")
        return cls({name: Endpoint(**value) for name, value in data.items()})

    def organizations(self) -> list[str]:
        return sorted(self.accounts)

    def request(
        self, slug: str, method: str, route: str, event: TicketEvent | None = None
    ) -> dict[str, Any] | None:
        if slug not in self.accounts:
            raise PartnerFault("not_configured", True)
        target = self.accounts[slug]
        headers = {"Authorization": "Bearer " + target.access, "Accept-Encoding": "identity"}
        data = None
        if event:
            headers["Idempotency-Key"] = str(event.id)
            data = {
                **asdict(event),
                "schema": "ticket.v1",
                "id": str(event.id),
                "occurred_at": event.occurred_at.isoformat(),
            }
        try:
            start = monotonic()
            with (
                httpx.Client(timeout=3.0, follow_redirects=False, trust_env=False) as http,
                http.stream(
                    method, target.origin + "/tickets/v1/" + route, headers=headers, json=data
                ) as reply,
            ):
                if method == "GET" and reply.status_code == 404:
                    return None
                if reply.status_code in {408, 429} or reply.status_code >= 500:
                    raise PartnerFault("retry_later")
                if (
                    reply.status_code not in {200, 201}
                    or reply.headers.get("content-type", "").split(";")[0] != "application/json"
                ):
                    raise PartnerFault("contract_rejected", True)
                raw = bytearray()
                for block in reply.iter_raw():
                    if len(raw) + len(block) > 8192 or monotonic() - start > 4:
                        raise PartnerFault("response_limit")
                    raw.extend(block)
                result = json.loads(raw)
                if not isinstance(result, dict):
                    raise PartnerFault("invalid_reply", True)
                return result
        except httpx.TransportError as exc:
            raise PartnerFault("unreachable") from exc
        except (ValueError, RecursionError) as exc:
            raise PartnerFault("invalid_reply", True) from exc

    def deliver(self, slug: str, event: TicketEvent) -> None:
        confirmation = self.request(slug, "POST", "events", event)
        if confirmation != {"ack": str(event.id), "version": event.version}:
            raise PartnerFault("invalid_ack", True)

    def exists(self, slug: str, event_id: UUID, version: int) -> bool:
        reply = self.request(slug, "GET", f"events/{event_id}")
        if reply is None:
            return False
        if reply != {"ack": str(event_id), "version": version}:
            raise PartnerFault("invalid_ack", True)
        return True

    def lookup(self, slug: str, reference: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", reference):
            raise PartnerFault("invalid_reference", True)
        reply = self.request(slug, "GET", "cases/" + reference)
        if reply is None:
            raise PartnerFault("ticket_missing", True)
        line = reply.get("line")
        if (
            not isinstance(line, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", line)
            or reply != {"reference": reference, "line": line}
        ):
            raise PartnerFault("invalid_ticket", True)
        return line
