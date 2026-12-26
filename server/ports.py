from datetime import datetime
from typing import Protocol
from uuid import UUID

from .domain import Actor, Case, Grant, Receipt


class CaseRepository(Protocol):
    def case(self, actor: Actor, case_id: UUID, *, lock: bool = False) -> Case | None: ...


class GrantStore(Protocol):
    def issue(self, grant: Grant, digest: bytes, prefix: str) -> None: ...

    def lookup(self, prefix: str, now: datetime) -> tuple[Grant, bytes] | None: ...


class ReportRepository(Protocol):
    def replay(self, key: UUID, digest: bytes, now: datetime) -> Receipt | None: ...

    def reports(self, actor: Actor, case_id: UUID, now: datetime) -> list[dict[str, object]]: ...
