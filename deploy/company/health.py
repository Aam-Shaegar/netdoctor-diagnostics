import json
import re
import time
from typing import Any

import httpx
from pydantic import TypeAdapter

from common.publication import MAX_INSTALLER, SUFFIXES, name
from server.transport.company import PublicCompany
from server.transport.install import InstallInfo

from .plan import POINTS, Deployment


def fetch(client: httpx.Client, address: str) -> dict[str, Any]:
    with client.stream(
        "GET", address, headers={"Accept": "application/json", "Accept-Encoding": "identity"}
    ) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-type", "").split(";")[0] != "application/json"
            or "content-encoding" in response.headers
        ):
            raise ValueError("Неверный ответ сайта")
        chunks = bytearray()
        for data in response.iter_bytes():
            if len(chunks) + len(data) > 98304:
                raise ValueError("Ответ сайта слишком большой")
            chunks.extend(data)
    obj = json.loads(chunks)
    if not isinstance(obj, dict):
        raise TypeError("Ожидался объект JSON")
    return obj


def inspect(plan: Deployment, client: httpx.Client) -> dict[str, bool]:
    result = {"site": False, "profile": False, "installers": False, "alpha": False, "beta": False}
    current = None
    try:
        current = PublicCompany.model_validate(
            fetch(client, plan.site.service + "/install/company.json")
        )
        result["site"] = current.site == plan.site
        result["profile"] = result["site"] and current.revision > 0 and current.profile is not None
    except (httpx.HTTPError, ValueError, TypeError):
        current = None
    try:
        info = TypeAdapter(InstallInfo).validate_python(
            fetch(client, plan.site.service + "/install/info.json")
        )
        result["installers"] = bool(
            result["site"]
            and current
            and info.channel == "stable"
            and info.point == plan.site.alpha
            and info.version
            and info.version in current.allowed_clients
            and info.publisher
            and info.publisher.strip()
            and re.fullmatch("[a-f0-9]{64}", info.fingerprint or "")
            and 1 <= len(info.artifacts) <= len(SUFFIXES)
            and len({a.target for a in info.artifacts}) == len(info.artifacts)
            and all(
                a.file == name(a.target, info.version)
                and 0 < a.size <= MAX_INSTALLER
                and re.fullmatch("[a-f0-9]{64}", a.sha256)
                for a in info.artifacts
            )
        )
    except (httpx.HTTPError, ValueError, TypeError):
        result["installers"] = False
    for point in POINTS:
        try:
            response = client.head(getattr(plan.site, point) + "/v1/ping")
            headers = response.headers
            result[point] = (
                response.status_code == 204
                and headers.get("x-nd-alpha") == headers.get("x-nd-beta") == "up"
                and 0 < int(headers.get("x-nd-until", "0")) - time.time() <= 120
            )
        except (ValueError, httpx.HTTPError, OverflowError):
            result[point] = False
    return result
