"""Tests for the reporting stage: balance history in the bank, ReportBuilder
(client, bank and risk reports), text/JSON/CSV export and saved charts.

Needs matplotlib. Run alone with `.venv/bin/python -m tests.test_reports`;
tests.test_main runs it too.
"""

import csv
import json
import tempfile
from dataclasses import fields
from datetime import datetime, timedelta
from pathlib import Path

from src.models import (
  BalancePoint,
  Bank,
  BankAccount,
  Currency,
  InsufficientFundsError,
  InvalidOperationError,
  PremiumAccount,
  RiskLevel,
  SavingsAccount,
  Transaction,
  TransactionPriority,
  TransactionType,
)
from src.reports import (
  BalanceLine,
  BankReport,
  ClientReport,
  ReportBuilder,
  RiskReport,
  TransactionLine,
)
from src.reports.charts import _total_over_time
from tests.test_main import _assert_raises, _colorize, _FakeClock, _info, _make_client, _section

OPENED = datetime(2026, 6, 1, 10, 0)
DAY = datetime(2026, 6, 11, 10, 0)
NIGHT = datetime(2026, 6, 12, 2, 0)
MORNING = datetime(2026, 6, 12, 9, 0)
REPORT_TIME = datetime(2026, 6, 12, 10, 0)
STEP = timedelta(minutes=5)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _scenario() -> tuple[Bank, _FakeClock]:
  """Anna: USD, EUR and savings accounts; Boris: a premium account in overdraft
  and an empty account opened on the last morning.

  Expected balances at REPORT_TIME:
    A-USD 1000 + 200 - 100 - 100                  = 1000.00 USD
    A-EUR 500 + 100 USD * 0.86                    =  586.00 EUR (681.40 USD)
    A-SAV (2000 + 15000) + 0.5% interest          = 17085.00 USD
    B-PRE 300 + 100 - (700 + 1.5 fee) + 50        = -251.50 USD
    B-NEW                                         =    0.00 USD
  Rejected: a withdrawal without funds, a night withdrawal (night ban) and a
  large transfer to B-NEW (large amount + new account = HIGH risk).
  """
  clock = _FakeClock(OPENED)
  bank = Bank("Report Bank", clock=clock)
  anna = bank.add_client(_make_client("Anna", "Smirnova", "+79000000051"), "1111")
  boris = bank.add_client(_make_client("Boris", "Volkov", "+79000000052"), "2222")
  bank.open_account(BankAccount(anna, "A-USD", balance=1000.0))
  bank.open_account(BankAccount(anna, "A-EUR", balance=500.0, currency=Currency.EUR))
  bank.open_account(SavingsAccount(anna, "A-SAV", balance=2000.0))
  bank.open_account(PremiumAccount(boris, "B-PRE", balance=300.0, overdraft_limit=500.0))

  clock.current = DAY

  def step(operation) -> None:
    # Rejections are part of the scenario; anything else is a bug.
    try:
      operation()
    except (InvalidOperationError, InsufficientFundsError):
      pass
    clock.current += STEP

  step(lambda: bank.deposit("A-USD", 200.0))
  step(lambda: bank.transfer("A-USD", "B-PRE", 100.0))
  step(lambda: bank.transfer("A-USD", "A-EUR", 100.0))
  step(lambda: bank.withdraw("B-PRE", 700.0))
  step(lambda: bank.withdraw("A-USD", 10_000.0))  # large amount (MEDIUM), then no funds
  step(lambda: bank.deposit("A-SAV", 15_000.0))  # large amount (MEDIUM), allowed
  step(lambda: bank.apply_monthly_interest("A-SAV"))

  clock.current = NIGHT
  step(lambda: bank.withdraw("A-USD", 10.0))  # night ban: rejected, not risk-assessed

  clock.current = MORNING
  bank.open_account(BankAccount(boris, "B-NEW"))
  bank.schedule(
    Transaction(TransactionType.DEPOSIT, 50.0, Currency.USD, to_account_id="B-PRE", clock=clock),
    TransactionPriority.HIGH,
  )
  bank.process_scheduled()
  for pin in ("0000", "0001", "0002"):
    step(lambda pin=pin: bank.authenticate_client(boris.client_id, pin))
  step(lambda: bank.transfer("A-SAV", "B-NEW", 12_000.0))  # large + new account: HIGH

  clock.current = REPORT_TIME
  return bank, clock


def _balances(bank: Bank, account_id: str) -> list[float]:
  return [point.balance for point in bank.get_balance_history(account_id)]


# ----------------------------------------------------------------------------


def run_balance_history_tests() -> None:
  _section("Bank: balance history")
  bank, _ = _scenario()

  history = bank.get_balance_history("A-USD")
  assert history[0] == BalancePoint(OPENED, 1000.0), history[0]
  assert _balances(bank, "A-USD") == [1000.0, 1200.0, 1100.0, 1000.0], history
  _info("[OK] opening point plus one point per completed operation; rejected ones add none")

  assert _balances(bank, "A-EUR") == [500.0, 586.0]
  assert _balances(bank, "B-PRE") == [300.0, 400.0, -301.5, -251.5]
  _info("[OK] both sides of a transfer; receiver gets the converted amount; overdraft kept")

  assert _balances(bank, "A-SAV") == [2000.0, 17000.0, 17085.0]
  assert bank.get_balance_history("A-SAV")[-1].timestamp == DAY + 6 * STEP
  _info("[OK] interest is recorded although it is not a transaction")

  assert bank.get_balance_history("B-PRE")[-1].timestamp == MORNING
  _info("[OK] completed queued transaction is recorded at its processing time")

  copy = bank.get_balance_history(" A-USD ")
  copy.clear()
  assert len(bank.get_balance_history("A-USD")) == 4
  _info("[OK] id normalized; the returned list is a copy")

  _assert_raises(
    InvalidOperationError, lambda: bank.get_balance_history("NOPE"), "history of unknown account"
  )

  clock = _FakeClock(DAY)
  plain = Bank("Plain", clock=clock, risk_rules=())
  owner = plain.add_client(_make_client("Ext", "Sender", "+79000000053"), "3333")
  plain.open_account(BankAccount(owner, "S-1", balance=100.0))
  plain.external_transfer("S-1", "OTHER-BANK-1", 10.0)
  assert _balances(plain, "S-1") == [100.0, 85.0], plain.get_balance_history("S-1")
  _info("[OK] external transfer: only the sender is recorded (amount + 5 fee)")


def run_report_content_tests() -> None:
  _section("ReportBuilder: report content")
  bank, clock = _scenario()
  builder = ReportBuilder(bank, clock=clock)
  anna_id = bank.get_account("A-USD").owner.client_id

  client = builder.client_report(f" {anna_id} ")
  assert isinstance(client, ClientReport)
  assert client.generated_at == REPORT_TIME
  assert client.total_balance == 18766.4, client.total_balance
  assert [a.account_id for a in client.accounts] == ["A-USD", "A-EUR", "A-SAV"]
  eur = client.accounts[1]
  assert (eur.balance, eur.currency, eur.balance_converted) == (586.0, "EUR", 681.4), eur
  assert len(client.transactions) == 7, client.transactions
  assert [tx.status for tx in client.transactions].count("REJECTED") == 3
  assert len(client.balance_history) == 4 + 2 + 3
  assert client.risk.risk_level == RiskLevel.HIGH
  assert (client.risk.flagged, client.risk.blocked) == (2, 1), client.risk
  _info("[OK] client report: total in USD, accounts, history with rejections, risk")

  boris_id = bank.get_account("B-PRE").owner.client_id
  boris = builder.client_report(boris_id)
  assert boris.total_balance == -251.5
  assert boris.accounts[0].balance_converted == -251.5
  assert [line.balance_converted for line in boris.balance_history] == [
    300.0,
    400.0,
    -301.5,
    -251.5,
    0.0,
  ]
  assert [tx.to_account_id for tx in boris.transactions] == ["B-PRE", None, "B-PRE", "B-NEW"]
  _info("[OK] incoming transfers and the queued deposit are in the receiver's report")

  bank_report = builder.bank_report(top=1)
  assert isinstance(bank_report, BankReport)
  assert bank_report.total_balance == 18514.9, bank_report.total_balance
  assert bank_report.clients_count == 2 and len(bank_report.accounts) == 5
  assert [(line.full_name, line.total) for line in bank_report.top_clients] == [
    ("Smirnova Anna", 18766.4)
  ]
  assert [
    (line.currency, line.balance, line.balance_converted)
    for line in bank_report.balance_by_currency
  ] == [
    ("EUR", 586.0, 681.4),
    ("USD", 17833.5, 17833.5),
  ], bank_report.balance_by_currency
  assert bank_report.transactions_by_status == (("COMPLETED", 6), ("REJECTED", 3))
  assert bank_report.errors.rejected == 3 and bank_report.errors.blocked_by_risk == 1
  _info("[OK] bank report: totals, top clients, by currency, statuses, error stats")

  for bad_top in [0, -1, 1.5, True]:
    _assert_raises(
      InvalidOperationError,
      lambda t=bad_top: builder.bank_report(top=t),
      f"bank_report top={bad_top!r}",
    )

  risk = builder.risk_report()
  assert isinstance(risk, RiskReport)
  assert len(risk.operations) == 3 and risk.blocked == 1
  assert risk.by_level == (("MEDIUM", 2), ("HIGH", 1)), risk.by_level
  assert risk.by_rule == (("large_amount", 3), ("new_account_transfer", 1)), risk.by_rule
  assert [profile.client_id for profile in risk.clients] == [anna_id]
  assert [incident.action for incident in risk.security_incidents] == [
    "withdrawal",  # the night ban
    "authenticate_client",  # PIN lockout
  ]
  _info("[OK] risk report: operations, levels, rules, risky clients, incidents")

  night_only = builder.risk_report(since=NIGHT - timedelta(hours=1))
  assert [op.operation for op in night_only.operations] == ["transfer"]
  assert len(night_only.security_incidents) == 2
  _info("[OK] risk report period filter")

  text = client.to_text()
  assert "Total balance: 18,766.40 USD" in text and "Insufficient funds" in text, text
  assert "Top 1 clients:" in bank_report.to_text()
  assert "blocked: 1" in risk.to_text()
  _info("[OK] text reports")

  _assert_raises(InvalidOperationError, lambda: ReportBuilder("bank"), "builder without a bank")
  _assert_raises(
    InvalidOperationError, lambda: builder.client_report("nobody"), "report of unknown client"
  )
  _assert_raises(
    InvalidOperationError, lambda: ReportBuilder(bank, currency="GBP"), "unsupported currency"
  )


def run_export_tests() -> None:
  _section("ReportBuilder: JSON and CSV export")
  bank, clock = _scenario()
  builder = ReportBuilder(bank, clock=clock)
  anna_id = bank.get_account("A-USD").owner.client_id
  client = builder.client_report(anna_id)
  risk = builder.risk_report()

  with tempfile.TemporaryDirectory() as tmp:
    json_path = builder.export_to_json(client, Path(tmp) / "nested" / "client.json")
    assert json_path.exists()
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["report_type"] == "client"
    assert data["generated_at"] == REPORT_TIME.isoformat()
    assert data["total_balance"] == 18766.4
    assert data["risk"]["risk_level"] == "HIGH"
    assert len(data["balance_history"]) == 9
    first_point = data["balance_history"][0]
    assert datetime.fromisoformat(first_point["timestamp"]) == OPENED
    assert set(first_point) == {f.name for f in fields(BalanceLine)}
    _info("[OK] client JSON: type, ISO dates, enum names, nested tables; folders created")

    risk_data = json.loads(builder.export_to_json(risk, f"{tmp}/risk.json").read_text("utf-8"))
    assert risk_data["operations"][-1]["rules"] == ["large_amount", "new_account_transfer"]
    assert risk_data["since"] is None
    _info("[OK] risk JSON keeps lists as lists")

    with builder.export_to_csv(client, Path(tmp) / "client.csv").open(encoding="utf-8") as file:
      reader = csv.DictReader(file)
      rows = list(reader)
    assert reader.fieldnames == [f.name for f in fields(TransactionLine)]
    assert len(rows) == 7
    assert rows[0]["transaction_type"] == "DEPOSIT" and rows[0]["from_account_id"] == ""
    assert rows[0]["failure_reason"] == ""
    _info("[OK] client CSV: transactions table, empty cells for None")

    with builder.export_to_csv(risk, Path(tmp) / "risk.csv").open(encoding="utf-8") as file:
      risk_rows = list(csv.DictReader(file))
    assert risk_rows[-1]["rules"] == "large_amount; new_account_transfer"
    assert risk_rows[-1]["risk_level"] == "HIGH"
    _info("[OK] risk CSV: lists joined with '; '")

    bank_csv = builder.export_to_csv(builder.bank_report(), Path(tmp) / "bank.csv")
    with bank_csv.open(encoding="utf-8") as file:
      assert [row["account_id"] for row in csv.DictReader(file)] == [
        "A-USD",
        "A-EUR",
        "A-SAV",
        "B-PRE",
        "B-NEW",
      ]
    _info("[OK] bank CSV: accounts table")

    _assert_raises(
      InvalidOperationError,
      lambda: builder.export_to_json({"not": "a report"}, Path(tmp) / "x.json"),
      "export_to_json of a dict",
    )
    _assert_raises(
      InvalidOperationError,
      lambda: builder.export_to_csv(None, Path(tmp) / "x.csv"),
      "export_to_csv of None",
    )
    assert not (Path(tmp) / "x.json").exists() and not (Path(tmp) / "x.csv").exists()


def run_chart_tests() -> None:
  _section("ReportBuilder: charts")
  bank, clock = _scenario()
  builder = ReportBuilder(bank, clock=clock)
  anna_id = bank.get_account("A-USD").owner.client_id

  with tempfile.TemporaryDirectory() as tmp:
    saved = builder.save_charts(Path(tmp) / "charts")
    assert [path.name for path in saved] == [
      "bank_balance_by_currency.png",
      "bank_transaction_statuses.png",
      "bank_top_clients.png",
      "bank_rejections_by_error.png",
      "risk_by_level.png",
      "risk_by_rule.png",
    ], saved
    for path in saved:
      assert path.read_bytes()[:8] == PNG_SIGNATURE, path
      assert path.stat().st_size > 1000, path
    _info(f"[OK] default charts: {len(saved)} PNG files (bank and risk)")

    client_charts = builder.save_charts(tmp, [builder.client_report(anna_id)])
    assert [path.name for path in client_charts] == [
      f"client_{anna_id}_accounts.png",
      f"client_{anna_id}_balance.png",
    ]
    assert all(path.read_bytes()[:8] == PNG_SIGNATURE for path in client_charts)
    _info("[OK] client charts: accounts pie and balance line")

    empty = ReportBuilder(Bank("Empty", clock=clock), clock=clock)
    empty_charts = empty.save_charts(Path(tmp) / "empty")
    assert len(empty_charts) == 6 and all(path.exists() for path in empty_charts)
    _info("[OK] a bank without data still gets charts (with 'No data')")

    _assert_raises(
      InvalidOperationError, lambda: builder.save_charts(tmp, ["report"]), "chart of a non-report"
    )

  t0, t1 = DAY, DAY + STEP
  times, totals = _total_over_time(
    {
      "A": [BalanceLine("A", t0, 100.0, "USD", 100.0), BalanceLine("A", t1, 50.0, "USD", 50.0)],
      "B": [BalanceLine("B", t0, 10.0, "USD", 10.0), BalanceLine("B", t1, 60.0, "USD", 60.0)],
    }
  )
  assert (times, totals) == ([t0, t1], [110.0, 110.0]), (times, totals)
  _info("[OK] total line: one point per moment; a transfer keeps the total")


def run_report_builder_tests() -> None:
  run_balance_history_tests()
  run_report_content_tests()
  run_export_tests()
  run_chart_tests()


if __name__ == "__main__":
  run_report_builder_tests()
  print(_colorize("\nAll report checks passed!", "green", "bold"))
