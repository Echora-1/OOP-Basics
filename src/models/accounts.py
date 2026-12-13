import uuid
from abc import ABC, abstractmethod
from datetime import datetime

from .client import Client
from .enums import Currency, Status
from .exceptions import (
  AccountClosedError,
  AccountFrozenError,
  InsufficientFundsError,
  InvalidOperationError,
)
from .validators import _coerce_enum, _coerce_finite_number, _normalize_datetime


class AbstractAccount(ABC):
  def __init__(
    self, account_id: str, owner: Client, balance: float = 0.0, status: Status = Status.ACTIVE
  ) -> None:
    self._account_id = account_id
    self._owner = owner
    self._balance = balance
    self._status = status

  # Set once: a new owner would bypass the blocked-client check, a new id would
  # no longer match the bank's records.
  @property
  def account_id(self) -> str:
    return self._account_id

  @property
  def owner(self) -> Client:
    return self._owner

  @property
  def status(self) -> Status:
    return self._status

  @property
  def balance(self) -> float:
    return self._balance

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
    currency: Currency | str = Currency.USD,
  ) -> None:
    if not isinstance(owner, Client):
      raise InvalidOperationError(f"Invalid owner: expected Client, got {type(owner).__name__}.")
    account_id = account_id if account_id else uuid.uuid4().hex[:8]
    normalized_status = _coerce_enum(status, Status, "status")
    normalized_currency = _coerce_enum(currency, Currency, "currency")
    normalized_balance = _coerce_finite_number(balance, "balance")
    super().__init__(
      account_id=account_id, owner=owner, balance=normalized_balance, status=normalized_status
    )
    self._currency = normalized_currency
    # Set once by Bank.open_account with the bank's clock; None for a free account.
    self._opened_at: datetime | None = None

  @property
  def currency(self) -> Currency:
    return self._currency

  @property
  def opened_at(self) -> datetime | None:
    return self._opened_at

  @property
  def is_managed(self) -> bool:
    # Derived from opened_at, so "managed" and "opened" can never disagree.
    return self._opened_at is not None

  def _mark_managed(self, opened_at: datetime) -> None:
    if self.is_managed:
      raise InvalidOperationError(f"Account '{self.account_id}' is already managed by a bank.")
    self._opened_at = _normalize_datetime(opened_at, "opened_at")

  def _set_status(self, status: Status) -> None:
    self._status = _coerce_enum(status, Status, "status")

  def ensure_can_operate(self, action: str) -> None:
    if self.status == Status.CLOSED:
      raise AccountClosedError(f"Account is closed; {action} is not allowed.")
    if self.status == Status.FROZEN:
      raise AccountFrozenError(f"Account is frozen; {action} is not allowed.")

  def _ensure_not_managed(self, action: str) -> None:
    if self.is_managed:
      raise InvalidOperationError(
        f"Account '{self.account_id}' is managed by a bank; use Bank.{action}() instead."
      )

  def _apply_deposit(self, amount: float) -> None:
    self.ensure_can_operate("deposit")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)

    self._balance = round(self._balance + normalized_amount, 2)

  def deposit(self, amount: float) -> None:
    self._ensure_not_managed("deposit")
    self._apply_deposit(amount)

  @property
  def available_funds(self) -> float:
    return self.balance

  def withdrawal_fee(self, amount: float) -> float:
    return 0.0

  def _validate_withdrawal(self, amount: float) -> None:
    pass

  def _apply_withdraw(self, amount: float) -> None:
    self.ensure_can_operate("withdrawal")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    self._validate_withdrawal(normalized_amount)
    fee = self.withdrawal_fee(normalized_amount)
    normalized_amount_with_fee = round(normalized_amount + fee, 2)
    if normalized_amount_with_fee > self.available_funds:
      raise InsufficientFundsError(
        f"Insufficient funds: requested {normalized_amount_with_fee} (incl. fee {fee}), "
        f"available {self.available_funds}."
      )
    self._balance = round(self._balance - normalized_amount_with_fee, 2)

  def withdraw(self, amount: float) -> None:
    self._ensure_not_managed("withdraw")
    self._apply_withdraw(amount)

  def get_account_info(self) -> dict:
    return {
      "account_type": type(self).__name__,
      "account_id": self.account_id,
      "owner": self.owner.full_name,
      "status": self.status.value,
      "balance": self._balance,
      "currency": self.currency.value,
      "opened_at": None if self._opened_at is None else self._opened_at.isoformat(),
    }

  def __str__(self) -> str:
    info = self.get_account_info()
    return (
      f"{info['account_type']}\n"
      f"Owner: {info['owner']}\n"
      f"Account: {info['account_id'][-4:]}\n"
      f"Status: {info['status']}\n"
      f"Balance: {info['balance']} {info['currency']}"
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
    interest_monthly_rate: float = 0.005,  # Monthly rate as a decimal fraction (0.005 = 0.5%)
  ) -> None:
    normalized_min_balance = _coerce_finite_number(min_balance, "min_balance", allow_zero=False)
    normalized_interest_monthly_rate = _coerce_finite_number(
      interest_monthly_rate, "interest_monthly_rate", allow_zero=False
    )
    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self._min_balance = normalized_min_balance
    self._interest_monthly_rate = normalized_interest_monthly_rate

  @property
  def min_balance(self) -> float:
    return self._min_balance

  @property
  def interest_monthly_rate(self) -> float:
    return self._interest_monthly_rate

  def _apply_monthly_interest(self) -> float:
    self.ensure_can_operate("interest")
    if self._balance < self.min_balance:
      raise InvalidOperationError(
        f"Balance must be at least minimum balance ({self.min_balance}) to apply interest."
      )
    # Very small rates on low balances may round to zero due to float and 2 decimal rounding.
    monthly_increase = round(self._balance * self.interest_monthly_rate, 2)
    self._balance = round(self._balance + monthly_increase, 2)
    return monthly_increase

  def apply_monthly_interest(self) -> float:
    self._ensure_not_managed("apply_monthly_interest")
    return self._apply_monthly_interest()

  @property
  def available_funds(self) -> float:
    return max(0.0, round(self._balance - self.min_balance, 2))

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["min_balance"] = self.min_balance
    info["interest_monthly_rate"] = self.interest_monthly_rate
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    monthly_rate_percent = round(self.interest_monthly_rate * 100, 2)
    return (
      f"{base_str}\nMin balance: {self.min_balance}\nInterest monthly rate: {monthly_rate_percent}%"
    )


class PremiumAccount(BankAccount):
  def __init__(
    self,
    owner: Client,
    account_id: str | None = None,
    balance: float = 0.0,
    status: Status | str = Status.ACTIVE,
    currency: Currency | str = Currency.USD,
    withdrawal_limit: float = 10000.0,
    overdraft_limit: float = 100.0,
    fixed_fee: float = 1.5,
  ) -> None:
    normalized_withdrawal_limit = _coerce_finite_number(
      withdrawal_limit, "withdrawal_limit", allow_zero=False
    )
    normalized_overdraft_limit = _coerce_finite_number(overdraft_limit, "overdraft_limit")
    normalized_fixed_fee = _coerce_finite_number(fixed_fee, "fixed_fee")

    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=balance,
      status=status,
      currency=currency,
    )
    self._withdrawal_limit = normalized_withdrawal_limit
    self._overdraft_limit = normalized_overdraft_limit
    self._fixed_fee = normalized_fixed_fee

  @property
  def withdrawal_limit(self) -> float:
    return self._withdrawal_limit

  @property
  def overdraft_limit(self) -> float:
    return self._overdraft_limit

  @property
  def fixed_fee(self) -> float:
    return self._fixed_fee

  @property
  def available_funds(self) -> float:
    return max(0.0, round(self._balance + self.overdraft_limit, 2))

  def withdrawal_fee(self, amount: float) -> float:
    return self.fixed_fee

  def _validate_withdrawal(self, amount: float) -> None:
    if amount > self.withdrawal_limit:
      raise InvalidOperationError(
        f"Withdrawal amount ({amount}) exceeds withdrawal limit ({self.withdrawal_limit})."
      )

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["withdrawal_limit"] = self.withdrawal_limit
    info["overdraft_limit"] = self.overdraft_limit
    info["fixed_fee"] = self.fixed_fee
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    return (
      f"{base_str}\n"
      f"Withdrawal limit: {self.withdrawal_limit}\n"
      f"Overdraft limit: {self.overdraft_limit}\n"
      f"Fixed fee: {self.fixed_fee} {self.currency.value}"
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
  """Brokerage-style account: free cash plus invested assets.

  deposit/withdraw follow the BankAccount contract and work with cash only;
  buy/sell move money between cash and portfolio positions.
  """

  def __init__(
    self,
    owner: Client,
    account_id: str | None = None,
    status: Status | str = Status.ACTIVE,
    currency: Currency | str = Currency.USD,
    portfolio: dict[str, float] | None = None,
    cash: float = 0.0,
  ) -> None:
    normalized_portfolio = _normalize_portfolio(portfolio)
    normalized_cash = _coerce_finite_number(cash, "cash")
    initial_balance = round(normalized_cash + sum(normalized_portfolio.values()), 2)

    super().__init__(
      account_id=account_id,
      owner=owner,
      balance=initial_balance,
      status=status,
      currency=currency,
    )

    self._portfolio = normalized_portfolio

  @property
  def portfolio(self) -> dict[str, float]:
    return self._portfolio.copy()

  @property
  def invested(self) -> float:
    return round(sum(self._portfolio.values()), 2)

  @property
  def cash(self) -> float:
    return round(self._balance - self.invested, 2)

  @property
  def available_funds(self) -> float:
    return max(0.0, self.cash)

  @staticmethod
  def _validate_asset_type(asset_type: str | None, action: str) -> None:
    if asset_type is None:
      raise InvalidOperationError(f"Asset type must be specified for {action}.")
    if asset_type not in ALLOWED_ASSET_TYPES:
      raise InvalidOperationError(f"Unsupported asset type: {asset_type}.")

  def _apply_buy(self, asset_type: str, amount: float) -> None:
    self.ensure_can_operate("buy")
    self._validate_asset_type(asset_type, "buy")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    if normalized_amount > self.cash:
      raise InsufficientFundsError(
        f"Insufficient cash to buy '{asset_type}': "
        f"requested {normalized_amount}, available {self.cash}."
      )
    self._portfolio[asset_type] = round(self._portfolio[asset_type] + normalized_amount, 2)

  def buy(self, asset_type: str, amount: float) -> None:
    self._ensure_not_managed("buy_asset")
    self._apply_buy(asset_type, amount)

  def _apply_sell(self, asset_type: str, amount: float) -> None:
    self.ensure_can_operate("sell")
    self._validate_asset_type(asset_type, "sell")
    normalized_amount = _coerce_finite_number(amount, "amount", allow_zero=False)
    if normalized_amount > self._portfolio[asset_type]:
      raise InsufficientFundsError(
        f"Insufficient '{asset_type}' to sell: "
        f"requested {normalized_amount}, available {self._portfolio[asset_type]}."
      )
    self._portfolio[asset_type] = round(self._portfolio[asset_type] - normalized_amount, 2)

  def sell(self, asset_type: str, amount: float) -> None:
    self._ensure_not_managed("sell_asset")
    self._apply_sell(asset_type, amount)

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
      total_growth += self._portfolio[asset_type] * normalized_rate

    return round(total_growth, 2)

  def get_account_info(self) -> dict:
    info = super().get_account_info()
    info["cash"] = self.cash
    info["portfolio"] = dict(self._portfolio)
    return info

  def __str__(self) -> str:
    base_str = super().__str__()
    positions = "\n".join(
      f"  - {asset_type}: {amount:.2f} {self.currency.value}"
      for asset_type, amount in self._portfolio.items()
    )
    return f"{base_str}\nCash: {self.cash:.2f} {self.currency.value}\nPortfolio:\n{positions}"
