from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from .audit import AuditEvent
from .enums import AuditCategory, AuditLevel, RiskLevel
from .exceptions import InvalidOperationError
from .processor import ProcessingFailure
from .validators import _coerce_enum, _normalize_non_empty_str

RankedCounts = tuple[tuple[str, int], ...]


class AuditReader(Protocol):
  def filter(self, **filters: Any) -> list[AuditEvent]: ...


def _ranked(values: Iterable[str]) -> RankedCounts:
  # Most frequent first, ties by name, so the order never depends on the input.
  return tuple(sorted(Counter(values).items(), key=lambda item: (-item[1], item[0])))


def _format_counts(counts: RankedCounts) -> str:
  return ", ".join(f"{name}: {count}" for name, count in counts) or "none"


def _is_completion(event: AuditEvent) -> bool:
  return event.level == AuditLevel.INFO and not ProcessingFailure.is_failure_event(event)


def _is_final_failure(event: AuditEvent) -> bool:
  # A failed attempt that will be retried is not a rejection: the transaction
  # may still complete. Only will_retry=False is a final outcome.
  return ProcessingFailure.is_failure_event(event) and event.details["will_retry"] is False


def _is_retried_attempt(event: AuditEvent) -> bool:
  return ProcessingFailure.is_failure_event(event) and event.details["will_retry"] is True


@dataclass(frozen=True)
class SuspiciousOperation:
  timestamp: datetime
  transaction_id: str | None
  client_id: str | None
  account_id: str | None
  operation: str
  amount: float
  currency: str
  risk_level: RiskLevel
  score: int
  rules: tuple[str, ...]
  reason: str

  @property
  def blocked(self) -> bool:
    return self.risk_level == RiskLevel.HIGH

  @classmethod
  def from_audit_event(cls, event: AuditEvent) -> "SuspiciousOperation":
    if event.category != AuditCategory.RISK:
      raise InvalidOperationError(
        f"Audit event '{event.action}' is not a risk event (category {event.category.value})."
      )
    details = event.details
    return cls(
      timestamp=event.timestamp,
      transaction_id=event.transaction_id,
      client_id=event.client_id,
      account_id=event.account_id,
      operation=event.action,
      amount=details["amount"],
      currency=details["currency"],
      risk_level=RiskLevel[details["risk_level"]],
      score=details["score"],
      rules=tuple(details["rules"]),
      reason=event.message,
    )

  def to_text(self) -> str:
    outcome = "BLOCKED" if self.blocked else "allowed"
    return (
      f"{self.timestamp:%Y-%m-%d %H:%M} {self.risk_level.name:<6} {outcome:<7} "
      f"{self.operation} {self.amount} {self.currency} account={self.account_id} "
      f"rules={', '.join(self.rules)}"
    )


@dataclass(frozen=True)
class ClientRiskProfile:
  client_id: str
  completed: int
  rejected: int
  flagged: int
  blocked: int
  security_incidents: int
  top_rules: RankedCounts
  risk_level: RiskLevel

  @property
  def total_operations(self) -> int:
    return self.completed + self.rejected

  def to_text(self) -> str:
    return "\n".join(
      [
        f"Client {self.client_id}: risk {self.risk_level.name}",
        f"  operations: {self.total_operations} "
        f"(completed {self.completed}, rejected {self.rejected})",
        f"  risky: {self.flagged} flagged (MEDIUM), {self.blocked} blocked (HIGH)",
        f"  security incidents: {self.security_incidents}",
        f"  triggered rules: {_format_counts(self.top_rules)}",
      ]
    )


@dataclass(frozen=True)
class ErrorStatistics:
  completed: int
  rejected: int
  retried_attempts: int
  blocked_by_risk: int
  by_error_type: RankedCounts
  by_operation: RankedCounts

  @property
  def finished(self) -> int:
    return self.completed + self.rejected

  @property
  def failure_rate(self) -> float:
    return 0.0 if self.finished == 0 else round(self.rejected / self.finished, 4)

  def to_text(self) -> str:
    return "\n".join(
      [
        f"Finished transactions: {self.finished} "
        f"(completed {self.completed}, rejected {self.rejected}, "
        f"failure rate {self.failure_rate:.1%})",
        f"  retried attempts: {self.retried_attempts}",
        f"  blocked by risk: {self.blocked_by_risk}",
        f"  rejections by error: {_format_counts(self.by_error_type)}",
        f"  rejections by operation: {_format_counts(self.by_operation)}",
      ]
    )


class AuditReporter:
  def __init__(self, reader: AuditReader) -> None:
    if not callable(getattr(reader, "filter", None)):
      raise InvalidOperationError(
        f"Invalid reader: expected an object with filter(), got {type(reader).__name__}."
      )
    self._reader = reader

  def suspicious_operations(
    self,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    min_level: RiskLevel | str = RiskLevel.MEDIUM,
  ) -> list[SuspiciousOperation]:
    normalized_min_level = _coerce_enum(min_level, RiskLevel, "min_level")
    operations = (
      SuspiciousOperation.from_audit_event(event)
      for event in self._reader.filter(category=AuditCategory.RISK, since=since, until=until)
    )
    return [operation for operation in operations if operation.risk_level >= normalized_min_level]

  def client_risk_profile(self, client_id: str) -> ClientRiskProfile:
    normalized_client_id = _normalize_non_empty_str(client_id, "client_id")
    transactions = self._reader.filter(
      category=AuditCategory.TRANSACTION, client_id=normalized_client_id
    )
    risks = [
      SuspiciousOperation.from_audit_event(event)
      for event in self._reader.filter(category=AuditCategory.RISK, client_id=normalized_client_id)
    ]
    incidents = self._reader.filter(category=AuditCategory.SECURITY, client_id=normalized_client_id)
    return ClientRiskProfile(
      client_id=normalized_client_id,
      completed=sum(1 for event in transactions if _is_completion(event)),
      rejected=sum(1 for event in transactions if _is_final_failure(event)),
      flagged=sum(1 for risk in risks if risk.risk_level == RiskLevel.MEDIUM),
      blocked=sum(1 for risk in risks if risk.blocked),
      security_incidents=len(incidents),
      top_rules=_ranked(rule for risk in risks for rule in risk.rules),
      # A client with no risk events is a normal LOW profile, not an error.
      risk_level=max((risk.risk_level for risk in risks), default=RiskLevel.LOW),
    )

  def error_stats(
    self, *, since: datetime | None = None, until: datetime | None = None
  ) -> ErrorStatistics:
    events = self._reader.filter(category=AuditCategory.TRANSACTION, since=since, until=until)
    final_failures = [event for event in events if _is_final_failure(event)]
    return ErrorStatistics(
      completed=sum(1 for event in events if _is_completion(event)),
      rejected=len(final_failures),
      retried_attempts=sum(1 for event in events if _is_retried_attempt(event)),
      blocked_by_risk=sum(
        1 for event in final_failures if event.details["error_type"] == "RiskBlockedError"
      ),
      by_error_type=_ranked(event.details["error_type"] for event in final_failures),
      by_operation=_ranked(event.action for event in final_failures),
    )
