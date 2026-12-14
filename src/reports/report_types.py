"""Report data. Only data and to_text(); files and charts are built from it."""

from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar

from ..models import ClientRiskProfile, ErrorStatistics, SuspiciousOperation

Counts = tuple[tuple[str, int], ...]


def _format_counts(counts: Counts) -> str:
  return ", ".join(f"{name}: {count}" for name, count in counts) or "none"


def _money(amount: float, currency: str) -> str:
  return f"{amount:,.2f} {currency}"


# --- Table rows: flat, so the same row goes to JSON and to CSV ---------------


@dataclass(frozen=True)
class AccountLine:
  account_id: str
  client_id: str
  account_type: str
  currency: str
  balance: float
  balance_converted: float
  status: str


@dataclass(frozen=True)
class TransactionLine:
  transaction_id: str
  created_at: datetime
  processed_at: datetime | None
  transaction_type: str
  amount: float
  currency: str
  from_account_id: str | None
  to_account_id: str | None
  status: str
  fee: float
  failure_reason: str | None


@dataclass(frozen=True)
class BalanceLine:
  account_id: str
  timestamp: datetime
  balance: float
  currency: str
  balance_converted: float


@dataclass(frozen=True)
class CurrencyTotalLine:
  currency: str
  balance: float
  balance_converted: float


@dataclass(frozen=True)
class ClientTotalLine:
  client_id: str
  full_name: str
  total: float


@dataclass(frozen=True)
class IncidentLine:
  timestamp: datetime
  action: str
  client_id: str | None
  account_id: str | None
  message: str


# --- Reports ----------------------------------------------------------------
# KIND names the report in JSON; MAIN_TABLE and ROW_TYPE say what goes to CSV.


@dataclass(frozen=True)
class ClientReport:
  KIND: ClassVar[str] = "client"
  MAIN_TABLE: ClassVar[str] = "transactions"
  ROW_TYPE: ClassVar[type] = TransactionLine

  generated_at: datetime
  currency: str
  client_id: str
  full_name: str
  status: str
  total_balance: float
  accounts: tuple[AccountLine, ...]
  transactions: tuple[TransactionLine, ...]
  balance_history: tuple[BalanceLine, ...]
  risk: ClientRiskProfile

  def to_text(self) -> str:
    lines = [
      f"Client report: {self.full_name} ({self.client_id}), status {self.status}",
      f"Generated at {self.generated_at:%Y-%m-%d %H:%M}",
      f"Total balance: {_money(self.total_balance, self.currency)}",
      "",
      "Accounts:",
    ]
    lines += [
      f"  {a.account_id:<10} {a.account_type:<18} {_money(a.balance, a.currency):>20}  {a.status}"
      for a in self.accounts
    ]
    lines += ["", f"Transactions ({len(self.transactions)}):"]
    for tx in self.transactions:
      route = f"{tx.from_account_id or '-'} -> {tx.to_account_id or '-'}"
      line = (
        f"  {tx.created_at:%Y-%m-%d %H:%M} {tx.transaction_type:<17} "
        f"{_money(tx.amount, tx.currency):>16}  {route:<22} {tx.status}"
      )
      if tx.failure_reason:
        line += f" ({tx.failure_reason})"
      lines.append(line)
    lines += ["", self.risk.to_text()]
    return "\n".join(lines)


@dataclass(frozen=True)
class BankReport:
  KIND: ClassVar[str] = "bank"
  MAIN_TABLE: ClassVar[str] = "accounts"
  ROW_TYPE: ClassVar[type] = AccountLine

  generated_at: datetime
  currency: str
  bank_name: str
  clients_count: int
  total_balance: float
  balance_by_currency: tuple[CurrencyTotalLine, ...]
  accounts: tuple[AccountLine, ...]
  top_clients: tuple[ClientTotalLine, ...]
  transactions_by_status: Counts
  transactions_by_type: Counts
  errors: ErrorStatistics

  def to_text(self) -> str:
    lines = [
      f"Bank report: {self.bank_name}",
      f"Generated at {self.generated_at:%Y-%m-%d %H:%M}",
      f"Clients: {self.clients_count}, accounts: {len(self.accounts)}",
      f"Total balance: {_money(self.total_balance, self.currency)}",
      "",
      "Balance by currency:",
    ]
    lines += [
      f"  {line.currency}: {_money(line.balance, line.currency):>22}"
      f"  = {_money(line.balance_converted, self.currency)}"
      for line in self.balance_by_currency
    ]
    lines += ["", f"Top {len(self.top_clients)} clients:"]
    lines += [
      f"  {place}. {line.full_name:<24} {_money(line.total, self.currency):>18}"
      for place, line in enumerate(self.top_clients, start=1)
    ]
    lines += [
      "",
      f"Transactions by status: {_format_counts(self.transactions_by_status)}",
      f"Transactions by type: {_format_counts(self.transactions_by_type)}",
      "",
      self.errors.to_text(),
    ]
    return "\n".join(lines)


@dataclass(frozen=True)
class RiskReport:
  KIND: ClassVar[str] = "risk"
  MAIN_TABLE: ClassVar[str] = "operations"
  ROW_TYPE: ClassVar[type] = SuspiciousOperation

  generated_at: datetime
  since: datetime | None
  until: datetime | None
  operations: tuple[SuspiciousOperation, ...]
  by_level: Counts
  by_rule: Counts
  clients: tuple[ClientRiskProfile, ...]
  security_incidents: tuple[IncidentLine, ...]

  @property
  def blocked(self) -> int:
    return sum(1 for operation in self.operations if operation.blocked)

  def to_text(self) -> str:
    since = "beginning" if self.since is None else f"{self.since:%Y-%m-%d %H:%M}"
    until = "now" if self.until is None else f"{self.until:%Y-%m-%d %H:%M}"
    lines = [
      "Risk report",
      f"Generated at {self.generated_at:%Y-%m-%d %H:%M}, period: {since} .. {until}",
      f"Suspicious operations: {len(self.operations)}, blocked: {self.blocked}",
      f"By level: {_format_counts(self.by_level)}",
      f"By rule: {_format_counts(self.by_rule)}",
      "",
      "Operations:",
    ]
    lines += [f"  {operation.to_text()}" for operation in self.operations] or ["  none"]
    lines += ["", "Clients with risk:"]
    lines += [
      f"  {profile.client_id}: {profile.risk_level.name}, "
      f"{profile.flagged} flagged, {profile.blocked} blocked"
      for profile in self.clients
    ] or ["  none"]
    lines += ["", "Security incidents:"]
    lines += [
      f"  {incident.timestamp:%Y-%m-%d %H:%M} {incident.action}: {incident.message}"
      for incident in self.security_incidents
    ] or ["  none"]
    return "\n".join(lines)


Report = ClientReport | BankReport | RiskReport
