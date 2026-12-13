import uuid
from collections.abc import Callable
from datetime import datetime
from typing import ClassVar

from .enums import Currency, TransactionStatus, TransactionType
from .exceptions import InvalidOperationError
from .validators import _coerce_enum, _coerce_finite_number, _normalize_non_empty_str


class Transaction:
  # (sender required, receiver required)
  _REQUIRED_PARTIES: ClassVar[dict[TransactionType, tuple[bool, bool]]] = {
      TransactionType.DEPOSIT: (False, True),
      TransactionType.WITHDRAWAL: (True, False),
      TransactionType.TRANSFER: (True, True),
      TransactionType.EXTERNAL_TRANSFER: (True, True),
  }

  def __init__(
      self,
      transaction_type: TransactionType | str,
      amount: float,
      currency: Currency | str,
      from_account_id: str | None = None,
      to_account_id: str | None = None,
      *,
      clock: Callable[[], datetime] = datetime.now,
      transaction_id: str | None = None,
  ) -> None:
    self._transaction_id = (
        uuid.uuid4().hex
        if transaction_id is None
        else _normalize_non_empty_str(transaction_id, "transaction_id")
    )
    self._transaction_type = _coerce_enum(
        transaction_type, TransactionType, "transaction_type"
    )
    self._status = TransactionStatus.PENDING
    self._amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    self._currency = _coerce_enum(currency, Currency, "currency")
    self._from_account_id, self._to_account_id = self._validate_parties(
        from_account_id, to_account_id
    )
    self._clock = clock
    self._created_at = clock()
    self._fee = 0.0
    self._failure_reason: str | None = None
    self._processed_at: datetime | None = None

  def _validate_parties(
      self, from_account_id: str | None, to_account_id: str | None
  ) -> tuple[str | None, str | None]:
    required_from, required_to = self._REQUIRED_PARTIES[self._transaction_type]

    for field_name, value, required in (
        ("from_account_id", from_account_id, required_from),
        ("to_account_id", to_account_id, required_to),
    ):
      if value is None and required:
        raise InvalidOperationError(
            f"{self._transaction_type.value} transaction requires {field_name}."
        )
      if value is not None and not required:
        raise InvalidOperationError(
            f"{self._transaction_type.value} transaction must not have {field_name}."
        )

    norm_from_acc_id = (
        _normalize_non_empty_str(from_account_id, "from_account_id")
        if from_account_id is not None
        else None
    )
    norm_to_acc_id = (
        _normalize_non_empty_str(to_account_id, "to_account_id")
        if to_account_id is not None
        else None
    )

    if norm_from_acc_id is not None and norm_from_acc_id == norm_to_acc_id:
      raise InvalidOperationError(
          f"Cannot transfer to the same account '{norm_from_acc_id}'."
      )

    return norm_from_acc_id, norm_to_acc_id

  @property
  def transaction_id(self) -> str:
    return self._transaction_id

  @property
  def transaction_type(self) -> TransactionType:
    return self._transaction_type

  @property
  def status(self) -> TransactionStatus:
    return self._status

  @property
  def amount(self) -> float:
    return self._amount

  @property
  def currency(self) -> Currency:
    return self._currency

  @property
  def fee(self) -> float:
    return self._fee

  @property
  def from_account_id(self) -> str | None:
    return self._from_account_id

  @property
  def to_account_id(self) -> str | None:
    return self._to_account_id

  @property
  def created_at(self) -> datetime:
    return self._created_at

  @property
  def failure_reason(self) -> str | None:
    return self._failure_reason

  @property
  def processed_at(self) -> datetime | None:
    return self._processed_at

  def _ensure_pending(self, action: str) -> None:
    if self._status != TransactionStatus.PENDING:
      raise InvalidOperationError(
          f"Cannot {action} transaction '{self._transaction_id[:8]}' with status "
          f"{self._status.value}; only PENDING transactions can change status."
      )

  # complete/fail are for the processor only: marking a transaction COMPLETED
  # from outside would produce a receipt without any money moved.
  def _complete(self, fee: float = 0.0) -> None:
    self._ensure_pending("complete")
    normalized_fee = _coerce_finite_number(fee, "fee")
    self._fee = normalized_fee
    self._status = TransactionStatus.COMPLETED
    self._processed_at = self._clock()

  def _fail(self, reason: str) -> None:
    self._ensure_pending("fail")
    normalized_reason = _normalize_non_empty_str(reason, "reason")
    self._status = TransactionStatus.REJECTED
    self._failure_reason = normalized_reason
    self._processed_at = self._clock()

  def cancel(self) -> None:
    self._ensure_pending("cancel")
    self._status = TransactionStatus.CANCELLED
    self._processed_at = self._clock()

  def __str__(self) -> str:
    if self._transaction_type == TransactionType.DEPOSIT:
      parties = f"to {self._to_account_id}"
    elif self._transaction_type == TransactionType.WITHDRAWAL:
      parties = f"from {self._from_account_id}"
    else:
      parties = f"from {self._from_account_id} to {self._to_account_id}"

    text = (
        f"{self._transaction_id[:8]} {self._transaction_type.value} "
        f"{self._amount} {self._currency.value} {parties} {self._status.value}"
    )
    if self._fee:
      text += f" (fee {self._fee})"
    if self._failure_reason is not None:
      text += f": {self._failure_reason}"
    return text
