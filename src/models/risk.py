from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol, runtime_checkable

from .accounts import BankAccount
from .currency import CurrencyConverter
from .enums import RiskLevel, TransactionType
from .exceptions import InvalidOperationError
from .transaction import Transaction
from .validators import (
  _coerce_enum,
  _coerce_finite_number,
  _ensure_instance,
  _normalize_datetime,
  _normalize_non_empty_str,
)

def _coerce_int(value: object, field_name: str, *, minimum: int) -> int:
  # Only real ints: 2.7 operations or hour 4.9 must not be silently truncated.
  # bool is a subclass of int, so True is rejected explicitly.
  if isinstance(value, bool) or not isinstance(value, int):
    raise InvalidOperationError(f"Invalid {field_name}: expected int, got {type(value).__name__}.")
  if value < minimum:
    raise InvalidOperationError(f"Invalid {field_name}: must be at least {minimum}, got {value}.")
  return value


@dataclass(frozen=True)
class RiskConfig:
  large_amount_threshold: float = 10_000.0
  frequency_max_operations: int = 5
  frequency_window: timedelta = timedelta(minutes=10)
  new_account_max_age: timedelta = timedelta(days=7)
  night_start_hour: int = 0
  night_end_hour: int = 5
  signal_points: int = 40
  medium_threshold: int = 30
  high_threshold: int = 70

  def __post_init__(self) -> None:
    night_start_hour, night_end_hour = self._normalize_night_hours(
      self.night_start_hour, self.night_end_hour
    )
    medium_threshold, high_threshold = self._normalize_thresholds(
      self.medium_threshold, self.high_threshold
    )
    normalized = {
      "large_amount_threshold": _coerce_finite_number(
        self.large_amount_threshold, "large_amount_threshold", allow_zero=False
      ),
      "frequency_max_operations": _coerce_int(
        self.frequency_max_operations, "frequency_max_operations", minimum=1
      ),
      "frequency_window": self._normalize_timedelta(self.frequency_window, "frequency_window"),
      "new_account_max_age": self._normalize_timedelta(
        self.new_account_max_age, "new_account_max_age"
      ),
      "night_start_hour": night_start_hour,
      "night_end_hour": night_end_hour,
      "signal_points": _coerce_int(self.signal_points, "signal_points", minimum=1),
      "medium_threshold": medium_threshold,
      "high_threshold": high_threshold,
    }
    for name, value in normalized.items():
      object.__setattr__(self, name, value)

  @staticmethod
  def _normalize_timedelta(value: object, field_name: str) -> timedelta:
    if not isinstance(value, timedelta) or value <= timedelta(0):
      raise InvalidOperationError(
        f"Invalid {field_name}: expected positive timedelta, got {value!r}."
      )
    return value

  @staticmethod
  def _normalize_night_hours(night_start_hour: object, night_end_hour: object) -> tuple[int, int]:
    start = _coerce_int(night_start_hour, "night_start_hour", minimum=0)
    end = _coerce_int(night_end_hour, "night_end_hour", minimum=0)

    if start > 23 or end > 23:
      raise InvalidOperationError("Invalid night window: hours must be between 0 and 23.")
    if start >= end:
      raise InvalidOperationError(
        f"Invalid night window: night_start_hour ({start}) must be less than "
        f"night_end_hour ({end})."
      )
    return start, end

  @staticmethod
  def _normalize_thresholds(medium_threshold: object, high_threshold: object) -> tuple[int, int]:
    medium = _coerce_int(medium_threshold, "medium_threshold", minimum=1)
    high = _coerce_int(high_threshold, "high_threshold", minimum=1)

    if medium >= high:
      raise InvalidOperationError(
        f"Invalid thresholds: expected medium_threshold ({medium}) < high_threshold ({high})."
      )
    return medium, high


@dataclass(frozen=True)
class RiskSignal:
  rule: str
  points: int
  reason: str

  def __post_init__(self) -> None:
    normalized = {
      "rule": _normalize_non_empty_str(self.rule, "rule"),
      "points": _coerce_int(self.points, "points", minimum=1),
      "reason": _normalize_non_empty_str(self.reason, "reason"),
    }
    for name, value in normalized.items():
      object.__setattr__(self, name, value)


@dataclass(frozen=True)
class RiskAssessment:
  level: RiskLevel
  score: int
  signals: tuple[RiskSignal, ...] = ()

  def __post_init__(self) -> None:
    normalized = {
      "level": _coerce_enum(self.level, RiskLevel, "level"),
      # 0 points is a normal LOW assessment: no rule fired.
      "score": _coerce_int(self.score, "score", minimum=0),
      "signals": self._normalize_signals(self.signals),
    }
    for name, value in normalized.items():
      object.__setattr__(self, name, value)

  @staticmethod
  def _normalize_signals(signals: object) -> tuple[RiskSignal, ...]:
    if not isinstance(signals, tuple):
      raise InvalidOperationError(f"Invalid signals: expected tuple, got {type(signals).__name__}.")
    if not all(isinstance(signal, RiskSignal) for signal in signals):
      raise InvalidOperationError("Invalid signals: every item must be a RiskSignal.")
    return signals

  @classmethod
  def from_signals(cls, signals: Iterable[RiskSignal], config: RiskConfig) -> "RiskAssessment":
    signals = tuple(signals)
    score = sum(signal.points for signal in signals)
    if score >= config.high_threshold:
      level = RiskLevel.HIGH
    elif score >= config.medium_threshold:
      level = RiskLevel.MEDIUM
    else:
      level = RiskLevel.LOW
    return cls(level=level, score=score, signals=signals)

  @property
  def reasons(self) -> tuple[str, ...]:
    return tuple(signal.reason for signal in self.signals)


@dataclass(frozen=True)
class RiskContext:
  """Everything a rule may know besides the transaction itself."""

  now: datetime
  config: RiskConfig
  amount_in_base: float
  recent_operations: tuple[datetime, ...]
  receiver: BankAccount | None

  def __post_init__(self) -> None:
    normalized = {
      "now": _normalize_datetime(self.now, "now"),
      "config": _ensure_instance(self.config, RiskConfig, "config"),
      "amount_in_base": _coerce_finite_number(self.amount_in_base, "amount_in_base"),
      "recent_operations": self._normalize_recent_operations(self.recent_operations),
      "receiver": None
      if self.receiver is None
      else _ensure_instance(self.receiver, BankAccount, "receiver"),
    }
    for name, value in normalized.items():
      object.__setattr__(self, name, value)

  @staticmethod
  def _normalize_recent_operations(recent_operations: object) -> tuple[datetime, ...]:
    if not isinstance(recent_operations, tuple):
      raise InvalidOperationError(
        f"Invalid recent_operations: expected tuple, got {type(recent_operations).__name__}."
      )
    if not all(isinstance(operation, datetime) for operation in recent_operations):
      raise InvalidOperationError("Invalid recent_operations: every item must be a datetime.")
    return recent_operations


@runtime_checkable
class RiskRule(Protocol):
  """A pure check: reads the transaction and context, changes nothing."""

  code: str

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None: ...


class RiskAnalyzer:
  def __init__(
    self,
    converter: CurrencyConverter,
    *,
    config: RiskConfig | None = None,
    rules: Sequence[RiskRule] | None = None,
    clock: Callable[[], datetime] = datetime.now,
    account_lookup: Callable[[str], BankAccount | None] = lambda _account_id: None,
  ) -> None:
    self._converter = _ensure_instance(converter, CurrencyConverter, "converter")
    self._config = (
      RiskConfig() if config is None else _ensure_instance(config, RiskConfig, "config")
    )
    self._rules = DEFAULT_RULES if rules is None else self._normalize_rules(rules)
    self._clock = clock
    self._account_lookup = account_lookup
    # Completed operation times per client (or per account when the owner is
    # unknown), oldest first; entries older than the frequency window are dropped.
    self._history: dict[str, deque[datetime]] = {}

  @property
  def config(self) -> RiskConfig:
    return self._config

  @staticmethod
  def _normalize_rules(rules: object) -> tuple[RiskRule, ...]:
    if not isinstance(rules, Sequence):
      raise InvalidOperationError(f"Invalid rules: expected sequence, got {type(rules).__name__}.")
    if not all(isinstance(rule, RiskRule) for rule in rules):
      raise InvalidOperationError(
        "Invalid rules: every rule must have 'code' and 'evaluate(transaction, context)'."
      )
    return tuple(rules)

  def assess(self, transaction: Transaction) -> RiskAssessment:
    """Evaluate every rule against the transaction. Operations are added to the
    history only in record(), so assessing twice counts nothing twice."""
    _ensure_instance(transaction, Transaction, "transaction")
    now = self._clock()
    key = self._history_key(transaction)
    receiver = (
      None if transaction.to_account_id is None else self._account_lookup(transaction.to_account_id)
    )
    context = RiskContext(
      now=now,
      config=self._config,
      amount_in_base=self._amount_in_base(transaction),
      recent_operations=self._recent_operations(key, now),
      receiver=receiver,
    )
    # A failing rule is a bug, not a safe operation: the exception propagates
    # and the processor rejects the transaction (fail-closed).
    signals = [
      signal for rule in self._rules if (signal := rule.evaluate(transaction, context)) is not None
    ]
    return RiskAssessment.from_signals(signals, self._config)

  def record(self, transaction: Transaction) -> None:
    """Remember a completed operation for the frequency check."""
    _ensure_instance(transaction, Transaction, "transaction")
    now = self._clock()
    key = self._history_key(transaction)
    self._prune(key, now)
    self._history.setdefault(key, deque()).append(now)

  def _amount_in_base(self, transaction: Transaction) -> float:
    base_currency = self._converter.base_currency
    if transaction.currency == base_currency:
      return transaction.amount
    return self._converter.convert(transaction.amount, transaction.currency, base_currency)

  def _history_key(self, transaction: Transaction) -> str:
    # The account that starts the operation: sender, or receiver for a deposit.
    account_id = transaction.from_account_id or transaction.to_account_id
    if account_id is None:
      raise InvalidOperationError("Transaction has neither from_account_id nor to_account_id.")
    account = self._account_lookup(account_id)
    # Counting per client catches a series split across the client's accounts.
    return account_id if account is None else account.owner.client_id

  def _recent_operations(self, key: str, now: datetime) -> tuple[datetime, ...]:
    self._prune(key, now)
    return tuple(self._history.get(key, ()))

  def _prune(self, key: str, now: datetime) -> None:
    """Drop operations at or before now - window; forget clients with none left."""
    history = self._history.get(key)
    if history is None:
      return
    cutoff = now - self._config.frequency_window
    while history and history[0] <= cutoff:
      history.popleft()
    if not history:
      del self._history[key]


def _make_signal(code: str, context: RiskContext, reason: str) -> RiskSignal:
  return RiskSignal(rule=code, points=context.config.signal_points, reason=reason)


def _describe_age(age: timedelta) -> str:
  if age.days >= 1:
    return f"{age.days} day(s) ago"
  hours = age.seconds // 3600
  return f"{hours} hour(s) ago" if hours >= 1 else "less than an hour ago"


class LargeAmountRule:
  code = "large_amount"

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None:
    threshold = context.config.large_amount_threshold
    if context.amount_in_base < threshold:
      return None
    return _make_signal(
      self.code,
      context,
      f"Large amount: {context.amount_in_base} in base currency (threshold {threshold}).",
    )


class HighFrequencyRule:
  code = "high_frequency"

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None:
    # recent_operations holds completed operations only; the current one is not
    # there yet, so reaching the limit means this operation goes over it.
    recent_count = len(context.recent_operations)
    limit = context.config.frequency_max_operations
    if recent_count < limit:
      return None
    return _make_signal(
      self.code,
      context,
      f"High frequency: {recent_count} operations in the last "
      f"{context.config.frequency_window} (limit {limit}).",
    )


class NewAccountTransferRule:
  code = "new_account_transfer"

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None:
    # Only transfers: for a deposit the receiver is the client's own account.
    receiver = context.receiver
    if (
      transaction.transaction_type != TransactionType.TRANSFER
      or receiver is None
      or receiver.opened_at is None
    ):
      return None
    age = context.now - receiver.opened_at
    if age >= context.config.new_account_max_age:
      return None
    return _make_signal(
      self.code,
      context,
      f"Transfer to account '{receiver.account_id}' opened {_describe_age(age)}.",
    )


class NightTimeRule:
  code = "night_time"

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None:
    start = context.config.night_start_hour
    end = context.config.night_end_hour
    if not start <= context.now.hour < end:
      return None
    return _make_signal(
      self.code,
      context,
      f"Night operation at {context.now:%H:%M} (night window {start:02d}:00-{end:02d}:00).",
    )


# NightTimeRule is not a default: the bank bans money operations at night
# before the risk check, so the rule could never fire. It stays available for
# a bank configured without the ban, via risk_rules=.
DEFAULT_RULES: tuple[RiskRule, ...] = (
  LargeAmountRule(),
  HighFrequencyRule(),
  NewAccountTransferRule(),
)
