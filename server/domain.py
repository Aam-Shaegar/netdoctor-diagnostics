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
    retention_days: int


@dataclass(frozen=True)
class Receipt:
    id: UUID
    expires_ms: int
    status: str


class Rejected(Exception):
    def __init__(self, status: int, code: str):
        self.status = status
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class Staff:
    org: UUID
    user: UUID
    role: Role
    factor: bytes


@dataclass(frozen=True)
class StoredReport:
    grant: Grant
    operation: UUID
    fingerprint: bytes
    session: UUID
    revoke_hash: bytes
    received: datetime
    expires: datetime
    body: bytes
    training: bool


@dataclass(frozen=True)
class Unsealed:
    operation: UUID
    fingerprint: bytes
    code: str
    permission_expires: datetime
    support: bool
    training: bool
    summary: dict[str, object]
    session: UUID
    revoke_key: str
