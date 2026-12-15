from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, ClassVar

from .accounts import BankAccount
from .audit import AuditEvent, AuditLog
from .currency import CurrencyConverter
from .enums import (
  AuditCategory,
  AuditLevel,
  Currency,
  RiskLevel,
  TransactionPriority,
  TransactionStatus,
  TransactionType,
)
from .exceptions import InvalidOperationError, RiskBlockedError, TransientError
from .risk import RiskAnalyzer, RiskAssessment
from .transaction import Transaction
from .transaction_queue import TransactionQueue
from .validators import _coerce_enum, _ensure_instance, _normalize_non_empty_str

if TYPE_CHECKING:
  from .bank import Bank


@dataclass(frozen=True)
class ProcessingFailure:
  transaction_id: str
  timestamp: datetime
  attempt: int
  error_type: str
  message: str
  will_retry: bool = False

  # Marks audit events that can be read back as a ProcessingFailure: other
  # TRANSACTION events (e.g. risk blocks) may share the category and level.
  EVENT_KIND: ClassVar[str] = "processing_failure"

  @classmethod
  def is_failure_event(cls, event: AuditEvent) -> bool:
    return event.details.get("event_kind") == cls.EVENT_KIND

  @classmethod
  def from_audit_event(cls, event: AuditEvent) -> "ProcessingFailure":
    details = event.details
    missing = {"attempt", "error_type", "will_retry"} - details.keys()
    if not cls.is_failure_event(event) or event.transaction_id is None or missing:
      raise InvalidOperationError(
        f"Audit event '{event.action}' is not a processing failure event"
        f" (missing: {sorted(missing) or 'event_kind or transaction_id'})."
      )
    return cls(
      transaction_id=event.transaction_id,
      timestamp=event.timestamp,
      attempt=details["attempt"],
      error_type=details["error_type"],
      message=event.message,
      will_retry=details["will_retry"],
    )


class TransactionProcessor:
  MAX_ATTEMPTS = 3
  RETRY_BASE_DELAY = timedelta(minutes=1)
  EXTERNAL_TRANSFER_FEE = 5.0

  def __init__(
    self,
    bank: "Bank",
    converter: CurrencyConverter,
    queue: TransactionQueue,
    *,
    clock: Callable[[], datetime] = datetime.now,
    audit_log: AuditLog | None = None,
    risk_analyzer: RiskAnalyzer | None = None,
  ) -> None:
    # bank is not validated with isinstance: Bank creates the processor itself,
    # and importing Bank at runtime would create a circular import.
    self._bank = bank
    self._converter = _ensure_instance(converter, CurrencyConverter, "converter")
    self._queue = _ensure_instance(queue, TransactionQueue, "queue")
    self._clock = clock
    self._audit_log = (
      AuditLog(clock=clock)
      if audit_log is None
      else _ensure_instance(audit_log, AuditLog, "audit_log")
    )
    self._risk_analyzer = (
      RiskAnalyzer(self._converter, clock=clock, account_lookup=self._find_account)
      if risk_analyzer is None
      else _ensure_instance(risk_analyzer, RiskAnalyzer, "risk_analyzer")
    )
    self._attempts: dict[str, int] = {}
    self._priorities: dict[str, TransactionPriority] = {}
    self._handlers: dict[TransactionType, Callable[[Transaction], float]] = {
      TransactionType.DEPOSIT: self._execute_deposit,
      TransactionType.WITHDRAWAL: self._execute_withdrawal,
      TransactionType.TRANSFER: self._execute_transfer,
      TransactionType.EXTERNAL_TRANSFER: self._execute_external_transfer,
    }

  @property
  def error_log(self) -> list[ProcessingFailure]:
    return [
      ProcessingFailure.from_audit_event(e)
      for e in self._audit_log.filter(category=AuditCategory.TRANSACTION)
      if ProcessingFailure.is_failure_event(e)
    ]

  def process(self, transaction: Transaction) -> Transaction:
    self._ensure_processable(transaction)
    try:
      fee = self._execute(transaction)
    except Exception as exc:
      self._reject(transaction, exc, attempt=1)
      raise
    self._complete(transaction, fee)
    return transaction

  def schedule(
    self,
    transaction: Transaction,
    priority: TransactionPriority | str = TransactionPriority.MEDIUM,
    scheduled_at: datetime | str | None = None,
  ) -> Transaction:
    normalized_priority = _coerce_enum(priority, TransactionPriority, "priority")
    self._queue.add(transaction, normalized_priority, scheduled_at)
    # The queue returns only the transaction, so the priority is remembered
    # here to re-enqueue retries with the same priority.
    self._priorities[transaction.transaction_id] = normalized_priority
    return transaction

  def cancel(self, transaction_id: str) -> None:
    normalized_transaction_id = _normalize_non_empty_str(transaction_id, "transaction_id")
    self._queue.cancel(normalized_transaction_id)
    self._forget(normalized_transaction_id)

  def process_scheduled(self) -> list[Transaction]:
    """Process every transaction ready at clock() and return the finished ones.
    Transactions put back for a retry are not included in the result.
    """
    now = self._clock()
    finished: list[Transaction] = []

    while (transaction := self._queue.pop_ready(now)) is not None:
      transaction_id = transaction.transaction_id
      attempt = self._attempts.get(transaction_id, 0) + 1
      try:
        fee = self._execute(transaction)
      except TransientError as exc:
        if attempt < self.MAX_ATTEMPTS:
          self._retry_later(transaction, exc, attempt, now)
          continue
        self._reject(transaction, exc, attempt)
      except Exception as exc:
        self._reject(transaction, exc, attempt)
      else:
        self._complete(transaction, fee)
      finished.append(transaction)

    return finished

  def _ensure_processable(self, transaction: Transaction) -> None:
    _ensure_instance(transaction, Transaction, "transaction")
    if transaction.status != TransactionStatus.PENDING:
      raise InvalidOperationError(
        f"Cannot process transaction '{transaction.transaction_id[:8]}' with status "
        f"{transaction.status.value}; only PENDING transactions can be processed."
      )

  def _execute(self, transaction: Transaction) -> float:
    # The night ban comes first and is unconditional: a night operation is
    # rejected whatever its risk score, so it is not assessed at all.
    account_id, client_id = self._parties(transaction)
    self._bank.ensure_operating_hours(
      action=transaction.transaction_type.value.lower(),
      client_id=client_id,
      account_id=account_id,
    )
    assessment = self._risk_analyzer.assess(transaction)
    self._log_risk(transaction, assessment)
    if assessment.level == RiskLevel.HIGH:
      raise RiskBlockedError(
        f"Operation blocked: risk {assessment.level.name} ({assessment.score} points): "
        + " ".join(assessment.reasons)
      )
    fee = self._handlers[transaction.transaction_type](transaction)
    self._risk_analyzer.record(transaction)
    return fee

  def _complete(self, transaction: Transaction, fee: float) -> None:
    transaction._complete(fee)
    self._forget(transaction.transaction_id)
    self._log_transaction_event(
      transaction,
      AuditLevel.INFO,
      f"{transaction.transaction_type.value} of {transaction.amount} "
      f"{transaction.currency.value} completed, fee {fee}.",
      {"fee": fee},
    )

  def _reject(self, transaction: Transaction, exc: Exception, attempt: int) -> None:
    self._log_failure(transaction, exc, attempt, will_retry=False)
    transaction._fail(str(exc) or type(exc).__name__)
    self._forget(transaction.transaction_id)

  def _retry_later(
    self, transaction: Transaction, exc: Exception, attempt: int, now: datetime
  ) -> None:
    transaction_id = transaction.transaction_id
    self._log_failure(transaction, exc, attempt, will_retry=True)
    self._attempts[transaction_id] = attempt
    self._queue.add(
      transaction,
      self._priorities.get(transaction_id, TransactionPriority.MEDIUM),
      now + self.RETRY_BASE_DELAY * 2 ** (attempt - 1),
    )

  def _log_failure(
    self, transaction: Transaction, exc: Exception, attempt: int, *, will_retry: bool
  ) -> None:
    # A retry is a warning; a final rejection is an error.
    self._log_transaction_event(
      transaction,
      AuditLevel.WARNING if will_retry else AuditLevel.ERROR,
      str(exc) or type(exc).__name__,
      {
        "event_kind": ProcessingFailure.EVENT_KIND,
        "attempt": attempt,
        "error_type": type(exc).__name__,
        "will_retry": will_retry,
      },
    )

  def _log_transaction_event(
    self,
    transaction: Transaction,
    level: AuditLevel,
    message: str,
    extra_details: dict[str, object],
  ) -> None:
    account_id, client_id = self._parties(transaction)
    self._audit_log.log(
      level,
      AuditCategory.TRANSACTION,
      transaction.transaction_type.value.lower(),
      message,
      client_id=client_id,
      account_id=account_id,
      transaction_id=transaction.transaction_id,
      details={
        "transaction_type": transaction.transaction_type.value,
        "amount": transaction.amount,
        "currency": transaction.currency.value,
        "from_account_id": transaction.from_account_id,
        "to_account_id": transaction.to_account_id,
        **extra_details,
      },
    )

  def _find_account(self, account_id: str) -> BankAccount | None:
    return self._bank.get_account(account_id) if self._bank.has_account(account_id) else None

  def _log_risk(self, transaction: Transaction, assessment: RiskAssessment) -> None:
    # LOW is not logged: every ordinary operation would add noise.
    if assessment.level == RiskLevel.LOW:
      return
    account_id, client_id = self._parties(transaction)
    self._audit_log.log(
      AuditLevel.CRITICAL if assessment.level == RiskLevel.HIGH else AuditLevel.WARNING,
      AuditCategory.RISK,
      transaction.transaction_type.value.lower(),
      f"Risk {assessment.level.name} ({assessment.score} points): " + " ".join(assessment.reasons),
      client_id=client_id,
      account_id=account_id,
      transaction_id=transaction.transaction_id,
      details={
        "risk_level": assessment.level.name,
        "score": assessment.score,
        "rules": [signal.rule for signal in assessment.signals],
        "amount": transaction.amount,
        "currency": transaction.currency.value,
      },
    )

  def _parties(self, transaction: Transaction) -> tuple[str, str | None]:
    """Account the event is filed under (sender, or receiver for a deposit)
    and its owner. The owner is None when the account is not in the bank:
    the log must record the failure, not fail on the lookup."""
    account_id = (
      self._sender_id(transaction)
      if transaction.from_account_id is not None
      else self._receiver_id(transaction)
    )
    if not self._bank.has_account(account_id):
      return account_id, None
    return account_id, self._bank.get_account(account_id).owner.client_id

  def _forget(self, transaction_id: str) -> None:
    self._attempts.pop(transaction_id, None)
    self._priorities.pop(transaction_id, None)

  def _execute_deposit(self, transaction: Transaction) -> float:
    account = self._get_account_for(self._receiver_id(transaction), "deposit")
    account._apply_deposit(
      self._convert(transaction.amount, transaction.currency, account.currency)
    )
    return 0.0

  def _execute_withdrawal(self, transaction: Transaction) -> float:
    account = self._get_account_for(self._sender_id(transaction), "withdraw")
    self._ensure_sender_currency(transaction, account)
    fee = account.withdrawal_fee(transaction.amount)
    account._apply_withdraw(transaction.amount)
    return fee

  def _execute_transfer(self, transaction: Transaction) -> float:
    sender = self._get_account_for(self._sender_id(transaction), "transfer")
    receiver = self._bank.get_operable_account(self._receiver_id(transaction), "transfer")
    sender.ensure_can_operate("transfer")
    receiver.ensure_can_operate("transfer")
    self._ensure_sender_currency(transaction, sender)

    received_amount = self._convert(transaction.amount, transaction.currency, receiver.currency)
    if received_amount <= 0:
      raise InvalidOperationError(
        f"Transfer amount {transaction.amount} {transaction.currency.value} is too small: "
        f"it becomes {received_amount} {receiver.currency.value} after conversion."
      )

    fee = sender.withdrawal_fee(transaction.amount)
    sender._apply_withdraw(transaction.amount)
    try:
      receiver._apply_deposit(received_amount)
    except Exception:
      # Roll back the sender so money is never lost between the two accounts.
      sender._apply_deposit(round(transaction.amount + fee, 2))
      raise
    return fee

  def _execute_external_transfer(self, transaction: Transaction) -> float:
    sender = self._get_account_for(self._sender_id(transaction), "external_transfer")
    external_account_id = self._receiver_id(transaction)
    if self._bank.has_account(external_account_id):
      raise InvalidOperationError(
        f"Account '{external_account_id}' belongs to this bank; use a regular transfer."
      )
    self._ensure_sender_currency(transaction, sender)

    external_fee = self._convert(
      self.EXTERNAL_TRANSFER_FEE, self._converter.base_currency, sender.currency
    )
    total = round(transaction.amount + external_fee, 2)
    withdrawal_fee = sender.withdrawal_fee(total)
    sender._apply_withdraw(total)
    return round(external_fee + withdrawal_fee, 2)

  def _get_account_for(self, account_id: str, action: str) -> BankAccount:
    """Bank rules for the account that starts the operation: lookup and
    blocked client. The night ban is checked earlier, in _execute."""
    return self._bank.get_operable_account(account_id, action)

  @staticmethod
  def _sender_id(transaction: Transaction) -> str:
    return TransactionProcessor._require_party(transaction.from_account_id, "from_account_id")

  @staticmethod
  def _receiver_id(transaction: Transaction) -> str:
    return TransactionProcessor._require_party(transaction.to_account_id, "to_account_id")

  @staticmethod
  def _require_party(account_id: str | None, field_name: str) -> str:
    # Transaction already guarantees the parties for its type; this check
    # narrows "str | None" to "str" for type checkers.
    if account_id is None:
      raise InvalidOperationError(f"Transaction has no {field_name}.")
    return account_id

  @staticmethod
  def _ensure_sender_currency(transaction: Transaction, sender: BankAccount) -> None:
    if transaction.currency != sender.currency:
      raise InvalidOperationError(
        f"Transaction currency {transaction.currency.value} does not match "
        f"sender account currency {sender.currency.value}."
      )

  def _convert(self, amount: float, from_currency: Currency, to_currency: Currency) -> float:
    if from_currency == to_currency:
      return amount
    return self._converter.convert(amount, from_currency, to_currency)
