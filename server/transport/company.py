import base64
import re
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import UUID4, Field, StrictBool, field_validator

from common.site import Site, dns_name

from ..schemas import Body, Name, ServiceTerms
from ..service.company import Company
from . import Token
from .accounting import Unit
from .install import local_host
from .responses import RevisionResult


class Profile(Body):
    format: Literal["profile.v1"]
    name: str = Field(min_length=2, max_length=56)
    initials: str = Field(pattern=r"^[A-ZА-ЯЁ0-9]{1,3}$")
    palette: Literal["teal", "blue", "violet", "berry", "forest", "amber"]
    logo: str | None = Field(default=None, min_length=49152, max_length=49152)
    greeting: str = Field(max_length=160)
    phone: str = Field(max_length=26)
    hours: str = Field(max_length=80)
    support_url: str = Field(max_length=240)

    @field_validator("name", "greeting", "hours")
    @classmethod
    def plain_text(cls, value: str) -> str:
        if value.strip() != value or not value.isprintable() or "<" in value or ">" in value:
            raise ValueError("Нужен обычный однострочный текст")
        return value

    @field_validator("logo")
    @classmethod
    def pixels(cls, value: str | None) -> str | None:
        if value is not None and len(base64.b64decode(value, validate=True)) != 96 * 96 * 4:
            raise ValueError("Некорректный размер значка")
        return value

    @field_validator("phone")
    @classmethod
    def number(cls, value: str) -> str:
        if value and (
            not re.fullmatch(r"\+?[0-9][0-9 ()-]*[0-9]", value)
            or not 5 <= len(re.sub(r"\D", "", value)) <= 15
        ):
            raise ValueError("Нужен номер без добавочного кода")
        return value

    @field_validator("support_url")
    @classmethod
    def website(cls, value: str) -> str:
        if not value:
            return value
        if not re.fullmatch(r"https://[a-z0-9.-]+(?:/[a-zA-Z0-9._~/-]*)?", value):
            raise ValueError("Укажите безопасную страницу поддержки без параметров")
        parts = urlsplit(value)
        if not dns_name(parts.hostname or "") or any(
            item in {".", ".."} for item in parts.path.split("/")
        ):
            raise ValueError("Некорректная страница поддержки")
        return value


class Template(Body):
    format: Literal["setup.v1"]
    profile: Profile
    terms: ServiceTerms
    unit: Unit | None


class Target(Body):
    organization: Name
    installation: UUID4
    profile_revision: int = Field(strict=True, ge=0, le=2_000_000_000)
    policy_revision: int = Field(strict=True, ge=1, le=2_000_000_000)


class TemplateState(Target):
    profile: Profile | None
    terms: ServiceTerms
    unit: Unit | None


class ApplyTemplate(Target):
    template: Template
    confirm_shorter_retention: StrictBool


class Readiness(Body):
    organization: Name
    site: Site | None
    checked_at: datetime
    require_otp: bool
    policy_revision: int
    profile_revision: int
    report_days: int
    grant_seconds: int
    integration: bool
    allowed_clients: list[str]
    contact: bool
    agents: int
    supervisors: int
    engineers: int
    report_received: bool
    worker: bool


class ProfileChange(Body):
    revision: int = Field(strict=True, ge=0, le=2_000_000_000)
    profile: Profile


class ProfileVersion(ProfileChange):
    changed_at: datetime


class CompanyPanel(Body):
    organization: Name
    site: Site | None
    history: list[ProfileVersion]


class PublicCompany(Body):
    format: Literal["company.v1"]
    site: Site
    installation: UUID
    revision: int
    profile: Profile | None
    report_days: int
    grant_seconds: int
    allowed_clients: list[str]


def routes(company: Company) -> APIRouter:
    router = APIRouter()

    @router.get("/api/v1/company", response_model=CompanyPanel)
    def read_company(token: Token) -> dict[str, Any]:
        return company.read(token)

    @router.post("/api/v1/company/preview", response_model=Profile)
    def preview(value: Profile, token: Token) -> dict[str, Any]:
        return company.preview(token, value.model_dump())

    @router.get("/api/v1/company/template", response_model=TemplateState)
    def template_state(token: Token) -> dict[str, Any]:
        return company.template(token)

    @router.post("/api/v1/company/template/preview", response_model=Template)
    def check_template(value: Template, token: Token) -> dict[str, Any]:
        return company.preview(token, value.model_dump())

    @router.put("/api/v1/company/template", response_model=TemplateState)
    def apply_template(value: ApplyTemplate, token: Token) -> dict[str, Any]:
        return company.apply(
            token,
            value.organization,
            value.installation,
            value.profile_revision,
            value.policy_revision,
            value.template.model_dump(),
            value.confirm_shorter_retention,
        )

    @router.get("/api/v1/company/readiness", response_model=Readiness)
    def readiness(token: Token) -> dict[str, Any]:
        return company.readiness(token)

    @router.put("/api/v1/company", response_model=RevisionResult)
    def publish(value: ProfileChange, token: Token) -> dict[str, int]:
        return company.save(token, value.revision, value.profile.model_dump())

    @router.get("/install/company.json", response_model=PublicCompany | None)
    def published(request: Request) -> dict[str, Any] | None:
        if company.site and company.site.local and not local_host(request):
            return None
        return company.public()

    return router
