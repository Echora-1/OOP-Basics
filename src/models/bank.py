import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar, NamedTuple, TypeVar

from .accounts import (
  BankAccount,
  InvestmentAccount,
  PremiumAccount,
  SavingsAccount,
)
from .audit import AuditEvent, AuditLog, AuditLogView
from .client import Client
from .currency import CurrencyConverter
from .enums import (
  AuditCategory,
  AuditLevel,
  ClientStatus,
  Currency,
  Status,
  TransactionPriority,
  TransactionStatus,
  TransactionType,
)
from .exceptions import InvalidOperationError
from .processor import ProcessingFailure, TransactionProcessor
from .risk import RiskAnalyzer, RiskConfig, RiskRule
from .transaction import Transaction
from .transaction_queue import TransactionQueue
from .validators import _coerce_enum, _ensure_instance, _normalize_non_empty_str, _normalize_pin

AccountT = TypeVar("AccountT", bound=BankAccount)


class BalancePoint(NamedTuple):
  timestamp: datetime
  balance: float


@dataclass(frozen=True)
class SuspiciousActivity:
  timestamp: datetime
  action: str
  reason: str
  client_id: str | None = None
  account_id: str | None = None

  @classmethod
  def from_audit_event(cls, event: AuditEvent) -> "SuspiciousActivity":
    return cls(
      timestamp=event.timestamp,
      action=event.action,
      reason=event.message,
      client_id=event.client_id,
      account_id=event.account_id,
    )


class Bank:
  ACCOUNT_TYPE_MAP: ClassVar[dict[str, type[BankAccount]]] = {
    "bank": BankAccount,
    "bankaccount": BankAccount,
    "savings": SavingsAccount,
    "savingsaccount": SavingsAccount,
    "premium": PremiumAccount,
    "premiumaccount": PremiumAccount,
    "investment": InvestmentAccount,
    "investmentaccount": InvestmentAccount,
  }
  MAX_FAILED_ATTEMPTS = 3
  NIGHT_START_HOUR = 0
  NIGHT_END_HOUR = 5

  def __init__(
    self,
    name: str = "Bank",
    *,
    clock: Callable[[], datetime] = datetime.now,
    converter: CurrencyConverter | None = None,
    audit_log: AuditLog | None = None,
    risk_config: RiskConfig | None = None,
    risk_rules: Sequence[RiskRule] | None = None,
  ) -> None:
    self.name = _normalize_non_empty_str(name, "name")
    self._clock = clock
    self._clients: dict[str, Client] = {}
    self._accounts: dict[str, BankAccount] = {}
    self._failed_login_attempts: dict[str, int] = {}
    self._client_pins: dict[str, str] = {}
    # Every transaction the bank created or scheduled, in creation order.
    # The audit log files a transfer under the sender only, so it cannot
    # answer "what reached this account"; the registry can.
    self._transactions: dict[str, Transaction] = {}
    # Balance after every change, per account. It cannot be rebuilt from the
    # transactions: they do not keep the amount after conversion, and
    # interest changes the balance without a transaction.
    self._balance_history: dict[str, list[BalancePoint]] = {}
    # One log for the whole bank: the processor writes to the same instance.
    self._audit_log = (
      AuditLog(clock=clock)
      if audit_log is None
      else _ensure_instance(audit_log, AuditLog, "audit_log")
    )
    normalized_converter = CurrencyConverter() if converter is None else converter
    self._converter = normalized_converter
    # _accounts.get returns None for an unknown id (e.g. an external account),
    # which is what the analyzer expects from account_lookup.
    risk_analyzer = RiskAnalyzer(
      normalized_converter,
      config=risk_config,
      rules=risk_rules,
      clock=clock,
      account_lookup=self._accounts.get,
    )
    self._processor = TransactionProcessor(
      self,
      normalized_converter,
      TransactionQueue(clock=clock),
      clock=clock,
      audit_log=self._audit_log,
      risk_analyzer=risk_analyzer,
    )

  @property
  def audit_log(self) -> AuditLogView:
    # Read-only: writing is reserved for the bank and its processor.
    return AuditLogView(self._audit_log)

  @property
  def converter(self) -> CurrencyConverter:
    # Safe to share: the converter has no setters and returns copies of its rates.
    return self._converter

  @property
  def transactions(self) -> tuple[Transaction, ...]:
    # A tuple: callers read the registry, only the bank adds to it.
    return tuple(self._transactions.values())

  @property
  def suspicious_events(self) -> list[SuspiciousActivity]:
    return [
      SuspiciousActivity.from_audit_event(e)
      for e in self._audit_log.filter(category=AuditCategory.SECURITY)
    ]

  @property
  def processing_failures(self) -> list[ProcessingFailure]:
    return self._processor.error_log

  def _is_night_window(self, current_time: datetime) -> bool:
    return self.NIGHT_START_HOUR <= current_time.hour < self.NIGHT_END_HOUR

  def _flag_suspicious(
    self,
    *,
    action: str,
    reason: str,
    client_id: str | None = None,
    account_id: str | None = None,
  ) -> None:
    self._audit_log.log(
      AuditLevel.WARNING,
      AuditCategory.SECURITY,
      action,
      reason,
      client_id=client_id,
      account_id=account_id,
    )

  def ensure_operating_hours(
    self,
    *,
    action: str,
    client_id: str | None = None,
    account_id: str | None = None,
  ) -> None:
    now = self._clock()
    if self._is_night_window(now):
      self._flag_suspicious(
        action=action,
        reason="Operation attempted during night restriction window (00:00-05:00).",
        client_id=client_id,
        account_id=account_id,
      )
      raise InvalidOperationError("Operations are prohibited between 00:00 and 05:00.")

  def add_client(self, client: Client, pin: str) -> Client:
    if not isinstance(client, Client):
      raise InvalidOperationError(f"Invalid client: expected Client, got {type(client).__name__}.")
    if client.client_id in self._clients:
      raise InvalidOperationError(f"Client '{client.client_id}' is already registered.")

    normalized_pin = _normalize_pin(pin)

    self._clients[client.client_id] = client
    self._client_pins[client.client_id] = normalized_pin
    self._failed_login_attempts[client.client_id] = 0
    return client

  def get_client(self, client_id: str) -> Client:
    client = self._clients.get(client_id)
    if client is None:
      raise InvalidOperationError(f"Client '{client_id}' not found.")
    return client

  def get_account(self, account_id: str) -> BankAccount:
    account = self._accounts.get(account_id)
    if account is None:
      raise InvalidOperationError(f"Account '{account_id}' not found.")
    return account

  def has_account(self, account_id: str) -> bool:
    return account_id in self._accounts

  def open_account(self, account: AccountT) -> AccountT:
    if not isinstance(account, BankAccount):
      raise InvalidOperationError(
        f"Invalid account: expected BankAccount, got {type(account).__name__}."
      )
    self.ensure_operating_hours(
      action="open_account",
      client_id=account.owner.client_id,
      account_id=account.account_id,
    )
    if account.account_id in self._accounts:
      raise InvalidOperationError(f"Account '{account.account_id}' is already opened.")

    client = self.get_client(account.owner.client_id)
    if client.status == ClientStatus.BLOCKED:
      raise InvalidOperationError(f"Cannot open account for blocked client '{client.client_id}'.")

    self._accounts[account.account_id] = account
    client._add_account_id(account.account_id)
    account._mark_managed(self._clock())
    self._record_balance(account.account_id, self._clock())
    return account

  def close_account(self, account_id: str) -> BankAccount:
    self.ensure_operating_hours(action="close_account", account_id=account_id)
    account = self.get_account(account_id)
    if account.status == Status.CLOSED:
      raise InvalidOperationError(f"Account '{account_id}' is already closed.")

    account._set_status(Status.CLOSED)
    return account

  def freeze_account(self, account_id: str) -> BankAccount:
    self.ensure_operating_hours(action="freeze_account", account_id=account_id)
    account = self.get_account(account_id)
    if account.status == Status.CLOSED:
      raise InvalidOperationError(f"Cannot freeze closed account '{account_id}'.")
    if account.status == Status.FROZEN:
      raise InvalidOperationError(f"Account '{account_id}' is already frozen.")
    account._set_status(Status.FROZEN)
    return account

  def unfreeze_account(self, account_id: str) -> BankAccount:
    self.ensure_operating_hours(action="unfreeze_account", account_id=account_id)
    account = self.get_account(account_id)
    if account.status != Status.FROZEN:
      raise InvalidOperationError(
        f"Cannot unfreeze account '{account_id}' with status '{account.status.value}'."
      )
    account._set_status(Status.ACTIVE)
    return account

  def get_operable_account(self, account_id: str, action: str) -> BankAccount:
    account = self.get_account(account_id)
    client = self.get_client(account.owner.client_id)
    if client.status == ClientStatus.BLOCKED:
      raise InvalidOperationError(
        f"Client '{client.client_id}' is blocked; {action} is not allowed."
      )
    return account

  def deposit(self, account_id: str, amount: float) -> BankAccount:
    normalized_account_id = _normalize_non_empty_str(account_id, "account_id")

    self._process(
      Transaction(
        TransactionType.DEPOSIT,
        amount,
        self._currency_for(normalized_account_id),
        to_account_id=normalized_account_id,
        clock=self._clock,
      )
    )
    return self.get_account(normalized_account_id)

  def withdraw(self, account_id: str, amount: float) -> BankAccount:
    normalized_account_id = _normalize_non_empty_str(account_id, "account_id")

    self._process(
      Transaction(
        TransactionType.WITHDRAWAL,
        amount,
        self._currency_for(normalized_account_id),
        from_account_id=normalized_account_id,
        clock=self._clock,
      )
    )
    return self.get_account(normalized_account_id)

  def transfer(
    self,
    from_account_id: str,
    to_account_id: str,
    amount: float,
  ) -> tuple[BankAccount, BankAccount]:
    normalized_from_account_id = _normalize_non_empty_str(from_account_id, "from_account_id")
    normalized_to_account_id = _normalize_non_empty_str(to_account_id, "to_account_id")
    self._process(
      Transaction(
        TransactionType.TRANSFER,
        amount,
        self._currency_for(normalized_from_account_id),
        from_account_id=normalized_from_account_id,
        to_account_id=normalized_to_account_id,
        clock=self._clock,
      )
    )
    from_account = self.get_account(normalized_from_account_id)
    to_account = self.get_account(normalized_to_account_id)
    return from_account, to_account

  def external_transfer(
    self,
    from_account_id: str,
    external_account_id: str,
    amount: float,
  ) -> Transaction:
    normalized_from_account_id = _normalize_non_empty_str(from_account_id, "from_account_id")
    normalized_external_account_id = _normalize_non_empty_str(
      external_account_id, "external_account_id"
    )

    return self._process(
      Transaction(
        TransactionType.EXTERNAL_TRANSFER,
        amount,
        self._currency_for(normalized_from_account_id),
        normalized_from_account_id,
        normalized_external_account_id,
        clock=self._clock,
      )
    )

  def schedule(
    self,
    transaction: Transaction,
    priority: TransactionPriority | str = TransactionPriority.MEDIUM,
    scheduled_at: datetime | str | None = None,
  ) -> Transaction:
    self._ensure_not_registered_elsewhere(transaction)
    self._processor.schedule(transaction, priority, scheduled_at)
    self._transactions[transaction.transaction_id] = transaction
    return transaction

  def cancel_scheduled(self, transaction_id: str) -> None:
    self._processor.cancel(transaction_id)

  def process_scheduled(self) -> list[Transaction]:
    finished = self._processor.process_scheduled()
    for transaction in finished:
      self._record_transaction_balances(transaction)
    return finished

  def _process(self, transaction: Transaction) -> Transaction:
    # Registered before processing: a rejected transaction is history too.
    self._transactions[transaction.transaction_id] = transaction
    self._processor.process(transaction)
    self._record_transaction_balances(transaction)
    return transaction

  def get_balance_history(self, account_id: str) -> list[BalancePoint]:
    """Balance of the account after opening and after every change, oldest first."""
    account = self.get_account(_normalize_non_empty_str(account_id, "account_id"))
    return list(self._balance_history.get(account.account_id, ()))

  def _record_transaction_balances(self, transaction: Transaction) -> None:
    if transaction.status != TransactionStatus.COMPLETED or transaction.processed_at is None:
      return
    for account_id in (transaction.from_account_id, transaction.to_account_id):
      # The receiver of an external transfer is not in this bank.
      if account_id is not None and account_id in self._accounts:
        self._record_balance(account_id, transaction.processed_at)

  def _record_balance(self, account_id: str, timestamp: datetime) -> None:
    balance = self._accounts[account_id].balance
    self._balance_history.setdefault(account_id, []).append(BalancePoint(timestamp, balance))

  def _ensure_not_registered_elsewhere(self, transaction: Transaction) -> None:
    _ensure_instance(transaction, Transaction, "transaction")
    known = self._transactions.get(transaction.transaction_id)
    if known is not None and known is not transaction:
      raise InvalidOperationError(
        f"Another transaction with id '{transaction.transaction_id}' is already registered."
      )

  def get_account_history(self, account_id: str) -> list[Transaction]:
    """Transactions where the account is the sender or the receiver, oldest first.
    Includes rejected and cancelled ones."""
    account = self.get_account(_normalize_non_empty_str(account_id, "account_id"))
    return self._history_for({account.account_id})

  def get_client_history(self, client_id: str) -> list[Transaction]:
    """Transactions touching any account of the client, oldest first.
    A transfer between two own accounts appears once."""
    client = self.get_client(_normalize_non_empty_str(client_id, "client_id"))
    return self._history_for(set(client.account_ids))

  def _history_for(self, account_ids: set[str]) -> list[Transaction]:
    history = [
      tx
      for tx in self._transactions.values()
      if tx.from_account_id in account_ids or tx.to_account_id in account_ids
    ]
    # sorted() is stable: equal timestamps keep the registration order.
    return sorted(history, key=lambda tx: tx.created_at)

  def _get_investment_account(self, account_id: str, action: str) -> InvestmentAccount:
    account = self.get_operable_account(account_id, action)
    if not isinstance(account, InvestmentAccount):
      raise InvalidOperationError(
        f"Account '{account_id}' is {type(account).__name__}; "
        f"{action} is only available for InvestmentAccount."
      )
    return account

  def buy_asset(self, account_id: str, asset_type: str, amount: float) -> InvestmentAccount:
    account = self._get_investment_account(account_id, "buy_asset")
    self.ensure_operating_hours(
      action="buy_asset",
      client_id=account.owner.client_id,
      account_id=account_id,
    )
    account._apply_buy(asset_type, amount)
    return account

  def sell_asset(self, account_id: str, asset_type: str, amount: float) -> InvestmentAccount:
    account = self._get_investment_account(account_id, "sell_asset")
    self.ensure_operating_hours(
      action="sell_asset",
      client_id=account.owner.client_id,
      account_id=account_id,
    )
    account._apply_sell(asset_type, amount)
    return account

  def _get_savings_account(self, account_id: str, action: str) -> SavingsAccount:
    account = self.get_account(account_id)
    if not isinstance(account, SavingsAccount):
      raise InvalidOperationError(
        f"Account '{account_id}' is {type(account).__name__}; "
        f"{action} is only available for SavingsAccount."
      )
    return account

  def apply_monthly_interest(self, account_id: str) -> float:
    account = self._get_savings_account(account_id, "apply_monthly_interest")
    interest = account._apply_monthly_interest()
    self._record_balance(account.account_id, self._clock())
    return interest

  def authenticate_client(self, client_id: str, pin: str) -> Client:
    client = self.get_client(client_id)
    cid = client.client_id

    if client.status == ClientStatus.BLOCKED:
      raise InvalidOperationError(f"Client '{cid}' is blocked.")

    try:
      normalized_pin = _normalize_pin(pin)
      is_match = self._client_pins.get(cid) is not None and normalized_pin == self._client_pins[cid]
    except InvalidOperationError:
      is_match = False

    if is_match:
      self._failed_login_attempts[cid] = 0
      return client

    attempts = self._failed_login_attempts.get(cid, 0) + 1
    self._failed_login_attempts[cid] = attempts

    if attempts >= self.MAX_FAILED_ATTEMPTS:
      client._set_status(ClientStatus.BLOCKED)
      self._flag_suspicious(
        action="authenticate_client",
        reason="Client blocked after max failed PIN attempts.",
        client_id=cid,
      )
      raise InvalidOperationError(f"Client '{cid}' blocked after {attempts} failed login attempts.")

    remaining = self.MAX_FAILED_ATTEMPTS - attempts
    raise InvalidOperationError(
      f"Authentication failed for client '{cid}'. Remaining attempts: {remaining}."
    )

  def _resolve_account_type(self, account_type: type[BankAccount] | str | None):
    if account_type is None:
      return None

    if isinstance(account_type, type):
      if not issubclass(account_type, BankAccount):
        raise InvalidOperationError("account_type must be a subclass of BankAccount.")
      return account_type

    if isinstance(account_type, str):
      key = account_type.strip().lower()
      if not key:
        raise InvalidOperationError("account_type cannot be empty or whitespace.")
      resolved = self.ACCOUNT_TYPE_MAP.get(key)
      if resolved is None:
        raise InvalidOperationError(f"Unknown account type: '{account_type}'.")
      return resolved

    raise InvalidOperationError("account_type must be a BankAccount subclass, a str, or None.")

  def _currency_for(self, account_id: str) -> Currency:
    # Unknown account: the transaction is still created so the processor
    # rejects and logs it; its currency does not matter, use the base one.
    account = self._accounts.get(account_id)
    return self._converter.base_currency if account is None else account.currency

  def search_accounts(
    self,
    client_id: str | None,
    account_type: type[BankAccount] | str | None,
    status: Status | str | None,
  ) -> list[BankAccount]:

    target_account_type = self._resolve_account_type(account_type)
    target_status = None if status is None else _coerce_enum(status, Status, "account status")

    if client_id is not None:
      client = self.get_client(client_id)
      candidates = [
        self._accounts[acc_id] for acc_id in client.account_ids if acc_id in self._accounts
      ]
    else:
      candidates = list(self._accounts.values())

    return [
      acc
      for acc in candidates
      if (target_account_type is None or isinstance(acc, target_account_type))
      and (target_status is None or acc.status == target_status)
    ]

  @staticmethod
  def _sum_by_currency(accounts: list[BankAccount]) -> dict[Currency, float]:
    totals: dict[Currency, float] = {}
    for acc in accounts:
      if acc.status == Status.CLOSED:
        continue
      totals[acc.currency] = round(totals.get(acc.currency, 0.0) + acc.balance, 2)
    return totals

  def _client_totals(self, client: Client) -> dict[Currency, float]:
    return self._sum_by_currency(
      [self._accounts[acc_id] for acc_id in client.account_ids if acc_id in self._accounts]
    )

  def get_total_balance(self) -> dict[Currency, float]:
    return self._sum_by_currency(list(self._accounts.values()))

  def get_total_balance_in(self, currency: Currency | str = Currency.USD) -> float:
    """All open and frozen balances converted to one currency."""
    target_currency = _coerce_enum(currency, Currency, "currency")
    return self._convert_totals(self.get_total_balance(), target_currency)

  def get_clients_ranking(
    self,
    currency: Currency | str = Currency.USD,
    limit: int | None = None,
  ) -> list[tuple[Client, float]]:
    """Ranking by the accounts held in this currency only."""
    target_currency = _coerce_enum(currency, Currency, "currency")
    return self._rank_clients(
      lambda client: self._client_totals(client).get(target_currency, 0.0), limit
    )

  def get_clients_ranking_in(
    self,
    currency: Currency | str = Currency.USD,
    limit: int | None = None,
  ) -> list[tuple[Client, float]]:
    """Ranking by all accounts of each client converted to one currency."""
    target_currency = _coerce_enum(currency, Currency, "currency")
    return self._rank_clients(
      lambda client: self._convert_totals(self._client_totals(client), target_currency), limit
    )

  def _rank_clients(
    self, total_of: Callable[[Client], float], limit: int | None
  ) -> list[tuple[Client, float]]:
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0):
      raise InvalidOperationError("limit must be a positive int or None.")

    ranking = [(client, total_of(client)) for client in self._clients.values()]
    ranking.sort(key=lambda item: (-item[1], item[0].full_name))
    return ranking if limit is None else ranking[:limit]

  def _convert_totals(self, totals: dict[Currency, float], currency: Currency) -> float:
    # convert() rejects negative amounts, but a premium overdraft makes a total
    # negative: convert the absolute value and put the sign back.
    return round(
      sum(
        math.copysign(self._converter.convert(abs(amount), source, currency), amount)
        for source, amount in totals.items()
      ),
      2,
    )
