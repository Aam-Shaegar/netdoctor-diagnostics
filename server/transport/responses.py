from datetime import date, datetime
from uuid import UUID

from pydantic import computed_field

from ..domain import Case, Role
from ..schemas import Body, Summary


class Problem(Body):
    error: str


class SessionInfo(Body):
    token: str
    integration: bool
    role: Role
    user: UUID
    expires: datetime
    stepped_until: datetime | None


class ExpiringId(Body):
    id: UUID
    expires: datetime


class IssuedLink(ExpiringId):
    code: str


class Report(ExpiringId):
    received: datetime
    summary: Summary


class RecordedAction(Body):
    version: int
    decision: str
    line_result: str
    resolution: str
    evidence: str
    occurred_at: datetime
    customer_confirmed: bool
    verified: bool
    minutes: int
    visit: bool
    before_id: UUID | None
    after_id: UUID | None


class LinkedIncident(Body):
    id: UUID
    node: str
    hour_utc: int
    restored_at: datetime | None


class CaseDetail(Body):
    case: Case
    reports: list[Report]
    grants: list[ExpiringId]
    events: list[RecordedAction]
    incidents: list[LinkedIncident]


class OutcomeResult(Body):
    id: UUID
    version: int
    status: str
    verified: bool
    label_allowed: bool


class Invoice(Body):
    cap: int
    line_minor: int
    setup_minor: int
    active: int
    cancellations: int
    services: int
    billable: int
    total_minor: int


class ComparisonGroup(Body):
    arm: str
    cases: int
    solved: int
    visits: int
    confirmed: int
    cost_minor: int
    measured: int
    uncertain: int
    mature: int
    repeats: int
    cost_per_solved: float | None
    repeat_rate: float | None
    unknown_rate: float | None
    confirmed_rate: float | None


class Quality(Body):
    period: date
    invoice: Invoice
    groups: list[ComparisonGroup]
    savings: float | None
    repeat_delta: float | None


class MonthlyInvoice(Invoice):
    frozen: bool

    @computed_field
    def total_minor_exact(self) -> str:
        return str(self.total_minor)


class MonthlyGroup(ComparisonGroup):
    minutes: int
    visit_count: int
    zero_cost: int
    infrastructure_minor_exact: str
    install_minor_exact: str

    @computed_field
    def cost_minor_exact(self) -> str:
        return str(self.cost_minor)


class MonthlyReport(Body):
    period: date
    as_of: datetime
    invoice: MonthlyInvoice
    groups: list[MonthlyGroup]
    savings: float | None
    repeat_delta: float | None


class DeliveryFailure(Body):
    id: UUID
    kind: str
    attempts: int
    failure: str


class DeliveryStatus(Body):
    enabled: bool
    pending: int
    failed: int
    oldest: datetime | None
    latest: datetime | None
    failures: list[DeliveryFailure]


class RevisionResult(Body):
    revision: int


class StaffResult(RevisionResult):
    reassigned: int


class Cluster(Body):
    hour_utc: int
    node: str
    lines: int
    impaired: int
    instrument: int
    unknown: int


class IncidentInfo(LinkedIncident):
    opened_at: datetime
    version: int
    affected: int
    recovered: int


class Network(Body):
    nodes: list[str]
    threshold: int
    clusters: list[Cluster]
    incidents: list[IncidentInfo]


class Recovery(Body):
    version: int
    restored_at: datetime
