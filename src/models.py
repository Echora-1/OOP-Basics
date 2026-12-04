from abc import ABC, abstractmethod
from enum import Enum
from typing import TypeVar
import uuid
import math

class Status(Enum):
    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    CLOSED = "CLOSED"


class Currency(Enum):
    RUB = "RUB"
    USD = "USD"
    EUR = "EUR"
    KZT = "KZT"
    CNY = "CNY"

class AccountFrozenError(Exception):
  pass


class AccountClosedError(Exception):
  pass


class InvalidOperationError(Exception):
  pass


class InsufficientFundsError(Exception):
  pass

EnumT = TypeVar("EnumT", bound=Enum)

def _coerce_enum(value: object, enum_cls: type[EnumT], field_name: str) -> EnumT:
  if isinstance(value, enum_cls):
    return value

  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected {enum_cls.__name__} or str, got {type(value).__name__}."
    )

  cleaned = value.strip()

  for candidate in (cleaned, cleaned.upper()):
    if not candidate:
      continue
    if candidate in enum_cls.__members__:
      return enum_cls[candidate]
    try:
      return enum_cls(candidate)
    except ValueError:
       continue

  raise InvalidOperationError(f"Unsupported {field_name}: {value!r}.")

def _coerce_finite_number(
  value: object,
  field_name: str,
  *,
  allow_zero: bool = True
) -> float:
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise InvalidOperationError(
      f"Invalid {field_name}: expected int or float, got {type(value).__name__}."
    )

  number = float(value)

  if not math.isfinite(number):
    raise InvalidOperationError(
      f"Invalid {field_name}: value must be a finite number, got {value!r}."
    )

  if allow_zero:
    if number < 0:
      raise InvalidOperationError(f"Invalid {field_name}: cannot be negative.")
  else:
    if number <= 0:
      raise InvalidOperationError(f"Invalid {field_name}: must be greater than zero.")

  return number

def _normolalize_owner(owner: object) -> dict:
  if not isinstance(owner, dict):
    raise InvalidOperationError(
      f"Invalid owner: expected dict, got {type(owner).__name__}."
    )

  normalized = dict(owner)
  for field in ("first_name", "last_name"):
    raw_value = normalized[field]
    if not isinstance(raw_value, str) or not raw_value.strip():
      raise InvalidOperationError(
        f"Invalid owner: '{field}' must be a non-empty string."
      )
    normalized[field] = raw_value.strip()
  return normalized

class AbstractAccount(ABC):
  def __init__(
    self,
    account_id: str,
    owner: dict,
    balance: float = 0.0,
    status: Status = Status.ACTIVE
  ) -> None:
    self.account_id = account_id
    self.owner = owner
    self._balance = balance
    self.status = status

  @abstractmethod
  def deposit(self, amount: float) -> None:
    pass

  @abstractmethod
  def withdraw(self, amount: float) -> None:
    pass

  @abstractmethod
  def get_account_info(self) -> dict:
    pass


class BankAccount(AbstractAccount):
  def __init__(
    self,
    owner: dict,
    account_id: str | None = None,
    balance: float = 0.0,
    status: Status | str = Status.ACTIVE,
    currency: Currency | str = Currency.USD
  ) -> None:
    if not owner:
      raise InvalidOperationError("Owner data must not be empty.")
    account_id = account_id if account_id else uuid.uuid4().hex[:8]
    normalized_owner = _normolalize_owner(owner)
    normalized_status = _coerce_enum(status, Status, "status")
    normalized_currency = _coerce_enum(currency, Currency, "currency")
    normalized_balance = _coerce_finite_number(balance, "balance")
    super().__init__(
      account_id=account_id,
      owner=normalized_owner,
      balance=normalized_balance,
      status=normalized_status
    )
    self.currency = normalized_currency

  def deposit(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; deposit is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; deposit is not allowed.")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)

    self._balance += normalized_amount

  def withdraw(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; withdrawal is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; withdrawal is not allowed.")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    if normalized_amount > self._balance:
      raise InsufficientFundsError("Insufficient funds for withdrawal.")
    self._balance -= normalized_amount

  def get_account_info(self) -> dict:
    return {
      "account_type": type(self).__name__,
      "account_id": self.account_id,
      "owner": self.owner,
      "status": self.status.value,
      "balance": self._balance,
      "currency": self.currency.value,
    }

  def __str__(self):
      info = self.get_account_info()
      owner = info["owner"]
      owner_label = f"{owner.get('first_name', '')} {owner.get('last_name', '')}".strip()
      return (
          f"{info['account_type']}\n"
          f"Owner: {owner_label}\n"
          f"Account: {info['account_id'][-4:]}\n"
          f"Status: {info['status']}\n"
          f"Balance: {info['balance']} {info['currency']}"
      )

class SavingsAccount(BankAccount):
  def __init__(
    self,
    owner: dict,
    account_id: str | None = None,
    balance: float = 0.0,
    status: Status | str = Status.ACTIVE,
    currency: Currency | str = Currency.USD,
    min_balance: float = 100.0,
    interest_monthly_rate: float = 0.005, # Monthly rate as a decimal fraction (0.005 = 0.5%)
  ) -> None:
    normalized_min_balance = _coerce_finite_number(min_balance, "min_balance", allow_zero=False)
    normalized_interest_monthly_rate = _coerce_finite_number(interest_monthly_rate, "interest_monthly_rate", allow_zero=False)
    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self.min_balance = normalized_min_balance
    self.interest_monthly_rate = normalized_interest_monthly_rate

  def apply_monthly_interest(self) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; interest cannot be applied.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; interest cannot be applied.")
    if self._balance <= 0:
      raise InvalidOperationError("Balance must be greater than zero to apply interest.")
    self._balance = round(self._balance + (self._balance * self.interest_monthly_rate), 2)

  def withdraw(self, amount: float) -> None:
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    if self._balance - normalized_amount < self.min_balance:
      raise InsufficientFundsError(
                  f"Balance cannot fall below minimum balance ({self.min_balance})."
              )
    super().withdraw(normalized_amount)

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["min_balance"] = self.min_balance
    info["interest_monthly_rate"] = self.interest_monthly_rate
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    monthly_rate_percent = round(self.interest_monthly_rate * 100, 2)
    return (
        f"{base_str}\n"
        f"Min balance: {self.min_balance}\n"
        f"Interest monthly rate: {monthly_rate_percent}%"
    )


class PremiumAccount(BankAccount):
  def __init__(
    self,
    owner: dict,
    account_id: str | None = None,
    balance: float = 0.0,
    status: Status| str = Status.ACTIVE,
    currency: Currency | str = Currency.USD,
    withdrawal_limit: float = 10000.0,
    overdraft_limit: float = 100.0,
    fee_rate: float = 0.01, # Decimal fraction (0.01 = 1%)
  ) -> None:
    normalized_withdrawal_limit = _coerce_finite_number(withdrawal_limit, "withdrawal_limit", allow_zero=False)
    normalized_overdraft_limit = _coerce_finite_number(overdraft_limit, "overdraft_limit")
    normalized_fee_rate = _coerce_finite_number(fee_rate, "fee_rate")

    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self.withdrawal_limit = normalized_withdrawal_limit
    self.overdraft_limit = normalized_overdraft_limit
    self.fee_rate = normalized_fee_rate

  def withdraw(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; withdrawal is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; withdrawal is not allowed.")

    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)

    if normalized_amount > self.withdrawal_limit:
      raise InvalidOperationError(
        f"Withdrawal amount ({normalized_amount}) exceeds withdrawal limit ({self.withdrawal_limit})."
      )

    fee = round(normalized_amount * self.fee_rate, 2)
    total_withdrawal = round(normalized_amount + fee, 2)

    if self._balance - total_withdrawal < -self.overdraft_limit:
      raise InsufficientFundsError(
        f"Insufficient funds including overdraft limit ({self.overdraft_limit})."
      )
    self._balance = round(self._balance - total_withdrawal, 2)

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["withdrawal_limit"] = self.withdrawal_limit
    info["overdraft_limit"] = self.overdraft_limit
    info["fee_rate"] = self.fee_rate
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    fee_percent = round(self.fee_rate * 100, 2)
    return (
        f"{base_str}\n"
        f"Withdrawal limit: {self.withdrawal_limit}\n"
        f"Overdraft limit: {self.overdraft_limit}\n"
        f"Fee rate: {fee_percent}%"
    )
