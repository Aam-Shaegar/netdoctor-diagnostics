from dataclasses import dataclass
from threading import Lock

TTL = 45


@dataclass(frozen=True)
class Vote:
    at: int
    alpha: bool
    beta: bool


def consensus(votes: list[bool]) -> str:
    if len(votes) < 2 or len(set(votes)) != 1:
        return "unknown"
    return "up" if votes[0] else "down"


class Status:
    def __init__(self) -> None:
        self.votes: dict[str, Vote] = {}
        self.lock = Lock()

    def submit(self, site: str, vote: Vote, now: int) -> bool:
        with self.lock:
            if vote.at > now or now - vote.at >= TTL:
                return False
            last = self.votes.get(site)
            if last and last.at >= vote.at:
                return False
            self.votes[site] = vote
            return True

    def snapshot(self, now: int) -> dict[str, str]:
        with self.lock:
            fresh = [v for v in self.votes.values() if 0 <= now - v.at < TTL]
        return {
            "X-ND-Alpha": consensus([v.alpha for v in fresh]),
            "X-ND-Beta": consensus([v.beta for v in fresh]),
            "X-ND-Until": str(min((v.at + TTL for v in fresh), default=now)),
            "Cache-Control": "no-store",
        }
