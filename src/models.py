from abc import ABC, abstractmethod
from enum import Enum
from typing import TypeVar
import uuid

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
    if balance < 0:
      raise InvalidOperationError("Initial balance cannot be negative.")

    account_id = account_id if account_id else uuid.uuid4().hex[:8]
    normalized_status = _coerce_enum(status, Status, "status")
    normalized_currency = _coerce_enum(currency, Currency, "currency")

    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=normalized_status
    )
    self.currency = normalized_currency

  def deposit(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; deposit is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; deposit is not allowed.")
    if amount <= 0:
      raise InvalidOperationError("Deposit amount must be greater than zero.")
    self._balance += amount

  def withdraw(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; withdrawal is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; withdrawal is not allowed.")
    if amount <= 0:
      raise InvalidOperationError("Withdrawal amount must be greater than zero.")
    if amount > self._balance:
      raise InsufficientFundsError("Insufficient funds for withdrawal.")
    self._balance -= amount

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
    if min_balance <= 0:
      raise InvalidOperationError("Minimum balance must be greater than zero.")
    if interest_monthly_rate <= 0:
      raise InvalidOperationError("Interest rate must be greater than zero.")
    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self.min_balance = min_balance
    self.interest_monthly_rate = interest_monthly_rate

  def apply_monthly_interest(self) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; interest cannot be applied.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; interest cannot be applied.")
    if self._balance <= 0:
      raise InvalidOperationError("Balance must be greater than zero to apply interest.")
    self._balance = round(self._balance + (self._balance * self.interest_monthly_rate), 2)

  def withdraw(self, amount: float) -> None:
    if self._balance - amount < self.min_balance:
      raise InsufficientFundsError(
                  f"Balance cannot fall below minimum balance ({self.min_balance})."
              )
    super().withdraw(amount)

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
    if withdrawal_limit <= 0:
      raise InvalidOperationError("Withdrawal limit must be greater than zero.")
    if overdraft_limit < 0:
      raise InvalidOperationError("Overdraft limit must not be negative.")
    if fee_rate < 0:
      raise InvalidOperationError("Fee rate must not be negative.")
    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self.withdrawal_limit = withdrawal_limit
    self.overdraft_limit = overdraft_limit
    self.fee_rate = fee_rate

  def withdraw(self, amount: float) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; withdrawal is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; withdrawal is not allowed.")
    if amount <= 0:
      raise InvalidOperationError("Withdrawal amount must be greater than zero.")
    if amount > self.withdrawal_limit:
      raise InvalidOperationError(
        f"Withdrawal amount ({amount}) exceeds withdrawal limit ({self.withdrawal_limit})."
      )

    fee = round(amount * self.fee_rate, 2)
    total_withdrawal = round(amount + fee, 2)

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
