"""ReportBuilder: collects client, bank and risk reports and exports them."""

import csv
import json
import math
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, fields
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any

from ..models import (
  AuditCategory,
  AuditReporter,
  Bank,
  BankAccount,
  Currency,
  InvalidOperationError,
  Transaction,
)
from ..models.validators import _coerce_enum, _ensure_instance, _normalize_non_empty_str
from .report_types import (
  AccountLine,
  BalanceLine,
  BankReport,
  ClientReport,
  ClientTotalLine,
  Counts,
  CurrencyTotalLine,
  IncidentLine,
  Report,
  RiskReport,
  TransactionLine,
)

REPORT_TYPES = (ClientReport, BankReport, RiskReport)


def _ranked(values: Iterable[str]) -> Counts:
  # Most frequent first, ties by name, so the order never depends on the input.
  return tuple(sorted(Counter(values).items(), key=lambda item: (-item[1], item[0])))


def _to_json_value(value: Any) -> Any:
  if isinstance(value, datetime):
    return value.isoformat()
  if isinstance(value, Enum):
    return value.name
  if isinstance(value, dict):
    return {str(key): _to_json_value(item) for key, item in value.items()}
  if isinstance(value, (list, tuple)):
    return [_to_json_value(item) for item in value]
  return value


def _to_csv_value(value: Any) -> Any:
  if value is None:
    return ""
  if isinstance(value, (list, tuple)):
    return "; ".join(str(_to_csv_value(item)) for item in value)
  return _to_json_value(value)


def _prepare_file(path: str | Path) -> Path:
  target = Path(path)
  target.parent.mkdir(parents=True, exist_ok=True)
  return target


class ReportBuilder:
  def __init__(
    self,
    bank: Bank,
    *,
    currency: Currency | str = Currency.USD,
    clock: Callable[[], datetime] = datetime.now,
  ) -> None:
    self._bank = _ensure_instance(bank, Bank, "bank")
    self._currency = _coerce_enum(currency, Currency, "currency")
    self._clock = clock
    self._audit = AuditReporter(bank.audit_log)

  # --- Reports ---

  def client_report(self, client_id: str) -> ClientReport:
    client = self._bank.get_client(_normalize_non_empty_str(client_id, "client_id"))
    accounts = self._bank.search_accounts(client.client_id, None, None)
    totals = dict(self._bank.get_clients_ranking_in(self._currency))
    return ClientReport(
      generated_at=self._clock(),
      currency=self._currency.value,
      client_id=client.client_id,
      full_name=client.full_name,
      status=client.status.value,
      total_balance=totals[client],
      accounts=tuple(self._account_line(account) for account in accounts),
      transactions=tuple(
        self._transaction_line(tx) for tx in self._bank.get_client_history(client.client_id)
      ),
      balance_history=tuple(
        BalanceLine(
          account_id=account.account_id,
          timestamp=point.timestamp,
          balance=point.balance,
          currency=account.currency.value,
          balance_converted=self._convert(point.balance, account.currency),
        )
        for account in accounts
        for point in self._bank.get_balance_history(account.account_id)
      ),
      risk=self._audit.client_risk_profile(client.client_id),
    )

  def bank_report(self, *, top: int = 3) -> BankReport:
    if isinstance(top, bool) or not isinstance(top, int) or top <= 0:
      raise InvalidOperationError("top must be a positive int.")
    ranking = self._bank.get_clients_ranking_in(self._currency)
    transactions = self._bank.transactions
    by_currency = sorted(self._bank.get_total_balance().items(), key=lambda item: item[0].value)
    return BankReport(
      generated_at=self._clock(),
      currency=self._currency.value,
      bank_name=self._bank.name,
      clients_count=len(ranking),
      total_balance=self._bank.get_total_balance_in(self._currency),
      balance_by_currency=tuple(
        CurrencyTotalLine(currency.value, total, self._convert(total, currency))
        for currency, total in by_currency
      ),
      accounts=tuple(
        self._account_line(account) for account in self._bank.search_accounts(None, None, None)
      ),
      top_clients=tuple(
        ClientTotalLine(client.client_id, client.full_name, total)
        for client, total in ranking[:top]
      ),
      transactions_by_status=_ranked(tx.status.value for tx in transactions),
      transactions_by_type=_ranked(tx.transaction_type.value for tx in transactions),
      errors=self._audit.error_stats(),
    )

  def risk_report(
    self, *, since: datetime | None = None, until: datetime | None = None
  ) -> RiskReport:
    operations = tuple(self._audit.suspicious_operations(since=since, until=until))
    client_ids = sorted({op.client_id for op in operations if op.client_id is not None})
    incidents = self._bank.audit_log.filter(
      category=AuditCategory.SECURITY, since=since, until=until
    )
    return RiskReport(
      generated_at=self._clock(),
      since=since,
      until=until,
      operations=operations,
      by_level=_ranked(op.risk_level.name for op in operations),
      by_rule=_ranked(rule for op in operations for rule in op.rules),
      # Profiles cover the client's whole history, not only the period.
      clients=tuple(self._audit.client_risk_profile(client_id) for client_id in client_ids),
      security_incidents=tuple(
        IncidentLine(e.timestamp, e.action, e.client_id, e.account_id, e.message) for e in incidents
      ),
    )

  # --- Export ---

  def export_to_json(self, report: Report, path: str | Path) -> Path:
    self._ensure_report(report)
    target = _prepare_file(path)
    data = {"report_type": report.KIND, **_to_json_value(asdict(report))}
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return target

  def export_to_csv(self, report: Report, path: str | Path) -> Path:
    """Writes the report's main table: client — transactions, bank — accounts,
    risk — suspicious operations. The whole report is in JSON."""
    self._ensure_report(report)
    target = _prepare_file(path)
    columns = [field.name for field in fields(report.ROW_TYPE)]
    with target.open("w", newline="", encoding="utf-8") as file:
      writer = csv.DictWriter(file, fieldnames=columns)
      writer.writeheader()
      for row in getattr(report, report.MAIN_TABLE):
        writer.writerow({name: _to_csv_value(getattr(row, name)) for name in columns})
    return target

  def save_charts(
    self, directory: str | Path, reports: Sequence[Report] | None = None
  ) -> list[Path]:
    """Saves PNG charts for the given reports (by default: bank and risk)."""
    # Imported here: text, JSON and CSV reports must work without matplotlib.
    from .charts import build_charts

    if reports is None:
      reports = (self.bank_report(), self.risk_report())
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)

    saved: list[Path] = []
    for report in reports:
      self._ensure_report(report)
      for name, figure in build_charts(report).items():
        path = target / f"{name}.png"
        figure.savefig(path, dpi=100, bbox_inches="tight")
        saved.append(path)
    return saved

  # --- Helpers ---

  def _convert(self, amount: float, currency: Currency) -> float:
    # convert() rejects negative amounts; an overdraft balance is negative.
    converted = self._bank.converter.convert(abs(amount), currency, self._currency)
    return math.copysign(converted, amount)

  def _account_line(self, account: BankAccount) -> AccountLine:
    return AccountLine(
      account_id=account.account_id,
      client_id=account.owner.client_id,
      account_type=type(account).__name__,
      currency=account.currency.value,
      balance=account.balance,
      balance_converted=self._convert(account.balance, account.currency),
      status=account.status.value,
    )

  @staticmethod
  def _transaction_line(tx: Transaction) -> TransactionLine:
    return TransactionLine(
      transaction_id=tx.transaction_id,
      created_at=tx.created_at,
      processed_at=tx.processed_at,
      transaction_type=tx.transaction_type.value,
      amount=tx.amount,
      currency=tx.currency.value,
      from_account_id=tx.from_account_id,
      to_account_id=tx.to_account_id,
      status=tx.status.value,
      fee=tx.fee,
      failure_reason=tx.failure_reason,
    )

  @staticmethod
  def _ensure_report(report: object) -> None:
    if not isinstance(report, REPORT_TYPES):
      raise InvalidOperationError(
        f"Invalid report: expected ClientReport, BankReport or RiskReport, "
        f"got {type(report).__name__}."
      )
