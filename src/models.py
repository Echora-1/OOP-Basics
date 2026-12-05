from abc import ABC, abstractmethod
from enum import Enum
from typing import TypeVar
from datetime import date, datetime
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

class ClientStatus(Enum):
    ACTIVE = "ACTIVE"
    BLOCKED = "BLOCKED"

def _normalize_non_empty_str(value: object, field_name: str) -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )
  cleaned = value.strip()
  if not cleaned:
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty string."
    )
  return cleaned

def _normalize_optional_str(value: object, field_name: str) -> str | None:
  if value is None:
    return None

  if not isinstance(value, str):
    raise InvalidOperationError(
      f"Invalid {field_name}: expected str or None, got {type(value).__name__}."
    )

  cleaned = value.strip()
  return cleaned if cleaned else None

def _normalize_phone(value: object, field_name: str = "phone") -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )

  cleaned = value.strip()
  if not cleaned:
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty phone string."
    )

  allowed_chars = set("0123456789+-() ")
  if any(ch not in allowed_chars for ch in cleaned):
    raise InvalidOperationError(
        f"Invalid {field_name}: contains unsupported characters."
    )

  if "+" in cleaned and not cleaned.startswith("+"):
    raise InvalidOperationError(
        f"Invalid {field_name}: '+' is only allowed at the beginning."
    )

  digits_count = sum(ch.isdigit() for ch in cleaned)
  if digits_count < 7 or digits_count > 15:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected between 7 and 15 digits, got {digits_count}."
    )

  return cleaned

def _normalize_email(value: object, field_name: str = "email") -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )

  cleaned = value.strip().lower()
  if not cleaned or any(ch.isspace() for ch in cleaned):
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty string without spaces."
    )

  if cleaned.count("@") != 1:
    raise InvalidOperationError(
        f"Invalid {field_name}: must contain exactly one '@'."
    )

  local_part, domain_part = cleaned.split("@")
  if not local_part or not domain_part:
    raise InvalidOperationError(
        f"Invalid {field_name}: missing local part or domain."
    )

  if (
      "." not in domain_part
      or domain_part.startswith(".")
      or domain_part.endswith(".")
      or ".." in domain_part
  ):
    raise InvalidOperationError(
        f"Invalid {field_name}: invalid domain '{domain_part}'."
    )

  return cleaned


MIN_CLIENT_AGE = 18
MAX_CLIENT_AGE = 130


def _calculate_age(birth_date: date, today: date | None = None) -> int:
  ref = today if today is not None else date.today()
  years = ref.year - birth_date.year
  if (ref.month, ref.day) < (birth_date.month, birth_date.day):
    years -= 1
  return years


def _normalize_birth_date(
    value: object,
    field_name: str = "birth_date",
    today: date | None = None,
) -> date:
  ref = today if today is not None else date.today()

  if isinstance(value, datetime):
    birth_date = value.date()
  elif isinstance(value, date):
    birth_date = value
  elif isinstance(value, str):
    try:
      birth_date = date.fromisoformat(value.strip())
    except ValueError as exc:
      raise InvalidOperationError(
          f"Invalid {field_name}: expected ISO date 'YYYY-MM-DD', got '{value}'."
      ) from exc
  else:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected date or ISO date string, got {type(value).__name__}."
    )

  if birth_date > ref:
    raise InvalidOperationError(
        f"Invalid {field_name}: birth date cannot be in the future."
    )

  age = _calculate_age(birth_date, ref)
  if age > MAX_CLIENT_AGE:
    raise InvalidOperationError(
        f"Invalid {field_name}: unrealistic age ({age})."
    )
  if age < MIN_CLIENT_AGE:
    raise InvalidOperationError(
        f"Invalid {field_name}: client must be at least {MIN_CLIENT_AGE} years old, got {age}."
    )

  return birth_date

class Client:
  def __init__(
    self,
    first_name: str,
    last_name: str,
    birth_date: date,
    middle_name: str | None = None,
    phone: str = "",
    email: str | None = None,
    client_id: str | None = None,
    status: ClientStatus | str = ClientStatus.ACTIVE
  ) -> None:
    self.client_id = client_id if client_id else uuid.uuid4().hex[:8]
    self.first_name = _normalize_non_empty_str(first_name, "first_name")
    self.last_name = _normalize_non_empty_str(last_name, "last_name")
    self.birth_date = _normalize_birth_date(birth_date)
    self.middle_name = _normalize_optional_str(middle_name, "middle_name")
    self.phone = _normalize_phone(phone)
    self.email = None if email is None else _normalize_email(email)
    self.status = _coerce_enum(status, ClientStatus, "status")
    self.account_ids: list[str] = []

  @property
  def age(self) -> int:
    return _calculate_age(self.birth_date)

  @property
  def full_name(self) -> str:
    parts = [self.last_name, self.first_name]
    if self.middle_name:
      parts.append(self.middle_name)
    return " ".join(parts)

  def __str__(self) -> str:
    return f"Client({self.client_id}: {self.full_name}, {self.status.value})"


class AbstractAccount(ABC):
  def __init__(
    self,
    account_id: str,
    owner: Client,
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
    owner: Client,
    account_id: str | None = None,
    balance: float = 0.0,
    status: Status | str = Status.ACTIVE,
    currency: Currency | str = Currency.USD
  ) -> None:
    if not isinstance(owner, Client):
          raise InvalidOperationError(
              f"Invalid owner: expected Client, got {type(owner).__name__}."
          )
    account_id = account_id if account_id else uuid.uuid4().hex[:8]
    normalized_status = _coerce_enum(status, Status, "status")
    normalized_currency = _coerce_enum(currency, Currency, "currency")
    normalized_balance = _coerce_finite_number(balance, "balance")
    super().__init__(
      account_id=account_id,
      owner=owner,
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
      "owner": self.owner.full_name,
      "status": self.status.value,
      "balance": self._balance,
      "currency": self.currency.value,
    }

  def __str__(self):
      info = self.get_account_info()
      return (
        f"{info["account_type"]}\n"
        f"Owner: {info["owner"]}\n"
        f"Account: {info["account_id"][-4:]}\n"
        f"Status: {info["status"]}\n"
        f"Balance: {info["balance"]} {info["currency"]}"
      )

class SavingsAccount(BankAccount):
  def __init__(
    self,
    owner: Client,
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
    if self._balance < self.min_balance:
      raise InvalidOperationError(
        f"Balance must be at least minimum balance ({self.min_balance}) to apply interest."
      )
    # Very small rates on low balances may round to zero due to float and 2 decimal rounding.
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
    owner: Client,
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


ALLOWED_ASSET_TYPES = ("stocks", "bonds", "etf")

def _normalize_portfolio(portfolio: object) -> dict:
  if portfolio is None:
    portfolio = {}

  if not isinstance(portfolio, dict):
    raise InvalidOperationError(
      f"Invalid portfolio: expected dict, got {type(portfolio).__name__}."
    )

  normalized_portfolio: dict[str, float] = {}
  for asset_type in ALLOWED_ASSET_TYPES:
    normalized_portfolio[asset_type] = 0.0

  for asset_type, amount in portfolio.items():
    if asset_type not in ALLOWED_ASSET_TYPES:
      raise InvalidOperationError(f"Unsupported asset type: {asset_type}.")
    normalized_amount = _coerce_finite_number(amount, "amount")
    normalized_portfolio[asset_type] = round(float(normalized_amount), 2)
  return normalized_portfolio


class InvestmentAccount(BankAccount):
  def __init__(
    self,
    owner: Client,
    account_id: str | None = None,
    status: Status = Status.ACTIVE,
    currency: Currency = Currency.USD,
    portfolio: dict[str, float] | None = None,
  ) -> None:

    normalized_portfolio = _normalize_portfolio(portfolio)
    initial_balance = round(sum(normalized_portfolio.values()), 2)

    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=initial_balance,
      status=status,
      currency=currency,
    )

    self.portfolio = normalized_portfolio


  def deposit(self, amount: float, asset_type: str | None = None) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; deposit is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; deposit is not allowed.")
    if asset_type is None:
      raise InvalidOperationError("Asset type must be specified for deposit.")
    if asset_type not in ALLOWED_ASSET_TYPES:
      raise InvalidOperationError(f"Unsupported asset type: {asset_type}.")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)

    self.portfolio[asset_type] = round(self.portfolio[asset_type] + normalized_amount, 2)
    self._balance = round(sum(self.portfolio.values()), 2)

  def withdraw(self, amount: float, asset_type: str | None = None) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError("Account is closed; withdrawal is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError("Account is frozen; withdrawal is not allowed.")
    if asset_type is None:
      raise InvalidOperationError("Asset type must be specified for withdrawal.")
    if asset_type not in ALLOWED_ASSET_TYPES:
      raise InvalidOperationError(f"Unsupported asset type: {asset_type}.")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)

    if self.portfolio[asset_type] < normalized_amount:
      raise InsufficientFundsError(
        f"Insufficient funds in '{asset_type}' for withdrawal."
      )

    self.portfolio[asset_type] = round(self.portfolio[asset_type] - normalized_amount, 2)
    self._balance = round(sum(self.portfolio.values()), 2)

  def project_yearly_growth(self, growth_rates: object) -> float:
    if not isinstance(growth_rates, dict):
      raise InvalidOperationError(
        f"Invalid growth_rates: expected dict, got {type(growth_rates).__name__}."
      )

    total_growth = 0.0
    for asset_type, rate in growth_rates.items():
      if asset_type not in ALLOWED_ASSET_TYPES:
        raise InvalidOperationError(f"Unsupported asset type: {asset_type}.")
      normalized_rate = _coerce_finite_number(rate, "rate", allow_zero=True)
      total_growth += self.portfolio[asset_type] * normalized_rate

    return round(total_growth, 2)

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["portfolio"] = self.portfolio
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    positions = "\n".join(
      f"  - {asset_type}: {amount:.2f} {self.currency.value}"
      for asset_type, amount in self.portfolio.items()
    )
    return (
      f"{base_str}\n"
      f"Portfolio:\n"
      f"{positions}"
    )
