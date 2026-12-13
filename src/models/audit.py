import json
import warnings
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

from .enums import AuditCategory, AuditLevel
from .exceptions import InvalidOperationError
from .validators import (
  _coerce_enum,
  _ensure_optional_str,
  _normalize_datetime,
  _normalize_non_empty_str,
)


def _freeze(value: Any) -> Any:
  """Make nested details read-only: lists become tuples, dicts read-only
  mappings. MappingProxyType alone protects only the top level."""
  if isinstance(value, Mapping):
    return MappingProxyType({key: _freeze(item) for key, item in value.items()})
  if isinstance(value, (list, tuple)):
    return tuple(_freeze(item) for item in value)
  return value


def _thaw(value: Any) -> Any:
  """Back to plain dicts and lists for JSON."""
  if isinstance(value, Mapping):
    return {key: _thaw(item) for key, item in value.items()}
  if isinstance(value, tuple):
    return [_thaw(item) for item in value]
  return value


@dataclass(frozen=True)
class AuditEvent:
  timestamp: datetime
  level: AuditLevel
  category: AuditCategory
  action: str
  message: str
  client_id: str | None = None
  account_id: str | None = None
  transaction_id: str | None = None
  details: Mapping[str, Any] = field(
    default_factory=dict,
    hash=False,
  )

  def __post_init__(self) -> None:
    normalized = {
      "timestamp": _normalize_datetime(self.timestamp, "timestamp"),
      "level": _coerce_enum(self.level, AuditLevel, "level"),
      "category": _coerce_enum(self.category, AuditCategory, "category"),
      "action": _normalize_non_empty_str(self.action, "action"),
      "message": _normalize_non_empty_str(self.message, "message"),
      "client_id": _ensure_optional_str(self.client_id, "client_id"),
      "account_id": _ensure_optional_str(self.account_id, "account_id"),
      "transaction_id": _ensure_optional_str(self.transaction_id, "transaction_id"),
      "details": _freeze(self._validate_details(self.details)),
    }
    for name, value in normalized.items():
      object.__setattr__(self, name, value)

  @staticmethod
  def _validate_details(details: object) -> dict[str, Any]:
    if not isinstance(details, Mapping):
      raise InvalidOperationError(
        f"Invalid details: expected Mapping, got {type(details).__name__}."
      )
    # JSON object keys are always strings: other keys would either fail to
    # serialize or come back from the file as different values.
    bad_keys = [key for key in details if not isinstance(key, str)]
    if bad_keys:
      raise InvalidOperationError(f"Invalid details: keys must be str, got {bad_keys!r}.")
    return dict(details)

  def to_dict(self) -> dict[str, Any]:
    return {
      "timestamp": self.timestamp.isoformat(),
      "level": self.level.value,
      "category": self.category.value,
      "action": self.action,
      "message": self.message,
      "client_id": self.client_id,
      "account_id": self.account_id,
      "transaction_id": self.transaction_id,
      "details": _thaw(self.details),
    }

  @classmethod
  def from_dict(cls, data: Mapping[str, Any]) -> "AuditEvent":
    return cls(
      timestamp=datetime.fromisoformat(data["timestamp"]),
      level=AuditLevel(data["level"]),
      category=AuditCategory(data["category"]),
      action=data["action"],
      message=data["message"],
      client_id=data["client_id"],
      account_id=data["account_id"],
      transaction_id=data.get("transaction_id"),
      details=data["details"],
    )


class AuditSink(Protocol):
  def write(self, event: AuditEvent) -> None: ...


class MemorySink:
  def __init__(self) -> None:
    self._events: list[AuditEvent] = []

  def write(self, event: AuditEvent) -> None:
    self._events.append(event)

  @property
  def events(self) -> list[AuditEvent]:
    return self._events.copy()


class JsonlFileSink:
  def __init__(self, path: str | Path) -> None:
    self._path = Path(path)

  def write(self, event: AuditEvent) -> None:
    with self._path.open("a", encoding="utf-8") as file:
      file.write(
        json.dumps(
          event.to_dict(),
          ensure_ascii=False,
          default=str,
        )
        + "\n"
      )

  def read_all(self) -> list[AuditEvent]:
    events: list[AuditEvent] = []

    if not self._path.exists():
      return events

    with self._path.open("r", encoding="utf-8") as file:
      for line in file:
        if line.strip():
          data = json.loads(line)
          events.append(AuditEvent.from_dict(data))

    return events


class AuditLog:
  def __init__(
    self, *, clock: Callable[[], datetime] = datetime.now, file_path: Path | str | None = None
  ) -> None:
    self._clock = clock
    self._memory = MemorySink()
    self._sinks: list[AuditSink] = [self._memory]
    if file_path is not None:
      if isinstance(file_path, (str, Path)):
        self._sinks.append(JsonlFileSink(Path(file_path)))
      else:
        raise InvalidOperationError(
          f"Invalid file_path: expected str or Path, got {type(file_path).__name__}."
        )

  def log(
    self,
    level: AuditLevel | str,
    category: AuditCategory | str,
    action: str,
    message: str,
    *,
    client_id: str | None = None,
    account_id: str | None = None,
    transaction_id: str | None = None,
    details: Mapping[str, Any] | None = None,
  ) -> AuditEvent:
    event = AuditEvent(
      timestamp=self._clock(),
      level=_coerce_enum(level, AuditLevel, "level"),
      category=_coerce_enum(category, AuditCategory, "category"),
      action=action,
      message=message,
      client_id=client_id,
      account_id=account_id,
      transaction_id=transaction_id,
      details={} if details is None else details,
    )

    for sink in self._sinks:
      try:
        sink.write(event)
      except OSError as error:
        warnings.warn(
          f"Failed to write audit event: {error}",
          RuntimeWarning,
        )

    return event

  def filter(
    self,
    *,
    min_level: AuditLevel | None = None,
    category: AuditCategory | None = None,
    action: str | None = None,
    client_id: str | None = None,
    account_id: str | None = None,
    transaction_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
  ) -> list[AuditEvent]:

    min_level = None if min_level is None else _coerce_enum(min_level, AuditLevel, "min_level")
    category = None if category is None else _coerce_enum(category, AuditCategory, "category")
    since = None if since is None else _normalize_datetime(since, "since")
    until = None if until is None else _normalize_datetime(until, "until")
    events = self._memory.events

    return [
      event
      for event in events
      if (min_level is None or event.level >= min_level)
      and (category is None or event.category == category)
      and (action is None or event.action == action)
      and (client_id is None or event.client_id == client_id)
      and (account_id is None or event.account_id == account_id)
      and (transaction_id is None or event.transaction_id == transaction_id)
      and (since is None or event.timestamp >= since)
      and (until is None or event.timestamp <= until)
    ]


class AuditLogView:
  """Read-only access to an AuditLog. The bank and the processor write to the
  log itself; everyone else gets this view, so events cannot be forged."""

  def __init__(self, log: AuditLog) -> None:
    self._log = log

  def filter(self, **filters: Any) -> list[AuditEvent]:
    """Same filters as AuditLog.filter."""
    return self._log.filter(**filters)
