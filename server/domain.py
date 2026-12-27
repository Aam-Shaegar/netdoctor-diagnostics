from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID


def charge(bill: dict[str, Any]) -> dict[str, Any]:
    units = min(bill["active"], bill["cap"])
    return {
        **bill,
        "billable": units,
        "total_minor": bill["setup_minor"] + units * bill["line_minor"],
    }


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
    arm: str
    opened_at: datetime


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
    require_otp: bool


@dataclass(frozen=True)
class Invitation:
    id: UUID
    login: str
    role: Role
    nodes: list[str]
    expires: datetime


@dataclass(frozen=True)
class Pending:
    id: UUID
    login: str
    role: Role
    expires: datetime
    factor: bytes | None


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
    summary: dict[str, Any]
    session: UUID
    revoke_key: str
    client: str
    max_retention_days: int | None = None


@dataclass(frozen=True)
class Observation:
    hour: int
    uncertain: bool
    alpha: str
    beta: str


@dataclass(frozen=True)
class Outcome:
    version: int
    decision: str
    line_result: str
    resolution: str
    evidence: str
    before_id: UUID | None
    after_id: UUID | None
    customer_confirmed: bool
    minutes: int
    visit: bool
    infrastructure_minor: int
    install_minor: int


@dataclass(frozen=True)
class TicketEvent:
    id: UUID
    version: int
    kind: str
    occurred_at: datetime
    reference: str
    line: str
    hour_utc: int | None
    resolution: str | None


@dataclass(frozen=True)
class Lease:
    key: UUID
    event: TicketEvent
    attempt: int


class PartnerFault(Exception):
    def __init__(self, code: str, permanent: bool = False):
        self.code = code
        self.permanent = permanent
        super().__init__(code)


@dataclass(frozen=True)
class Policy:
    revision: int
    report_days: int
    grant_seconds: int
    monthly_cap: int
    pilot: bool
    setup_minor: int
    line_minor: int
    minute_minor: int
    visit_minor: int
    nodes: list[str]
    allowed_clients: list[str]
    integration: bool


@dataclass(frozen=True)
class StaffChange:
    revision: int
    role: Role
    enabled: bool
    nodes: list[str]
    reassign_to: UUID | None
