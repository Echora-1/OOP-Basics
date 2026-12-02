from abc import ABC, abstractmethod
from enum import Enum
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
    status: Status = Status.ACTIVE,
    currency: Currency = Currency.USD
  ) -> None:
    if not owner:
      raise InvalidOperationError("Owner data must not be empty.")
    if balance < 0:
      raise InvalidOperationError("Initial balance cannot be negative.")

    account_id = account_id if account_id else uuid.uuid4().hex[:8]
    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status
    )
    self.currency = currency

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
