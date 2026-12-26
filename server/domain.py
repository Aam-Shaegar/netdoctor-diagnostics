from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class Role(StrEnum):
    AGENT = "agent"
    ENGINEER = "engineer"
    SUPERVISOR = "supervisor"
    ADMIN = "admin"


@dataclass(frozen=True)
class Actor:
    org: UUID
    user: UUID
    role: Role
    session: UUID
    stepped_until: datetime | None


@dataclass(frozen=True)
class Case:
    id: UUID
    org: UUID
    owner: UUID
    reference: str
    line: str
    status: str
    version: int


@dataclass(frozen=True)
class Grant:
    id: UUID
    org: UUID
    case: UUID
    expires: datetime
    attempts: int
    consumed: bool


@dataclass(frozen=True)
class Receipt:
    id: UUID
    expires_ms: int
    status: str
