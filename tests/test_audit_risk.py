"""Tests for the audit and risk-analysis stage: AuditLog, RiskAnalyzer and its
rules, blocking in the bank, audit reports, plus regression tests for the
bypasses and bugs found along the way.

Run alone with `python3 -m tests.test_audit_risk`; tests.test_main runs it too.
"""

import json
import operator
import tempfile
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.models import (
  DEFAULT_RULES,
  AuditCategory,
  AuditLevel,
  AuditLog,
  AuditReporter,
  Bank,
  BankAccount,
  Client,
  ClientStatus,
  CurrencyConverter,
  HighFrequencyRule,
  InsufficientFundsError,
  InvalidOperationError,
  JsonlFileSink,
  LargeAmountRule,
  NewAccountTransferRule,
  NightTimeRule,
  ProcessingFailure,
  RiskAnalyzer,
  RiskAssessment,
  RiskBlockedError,
  RiskConfig,
  RiskContext,
  RiskLevel,
  RiskSignal,
  SavingsAccount,
  Transaction,
  TransactionStatus,
)
from tests.test_main import (
  _assert_raises,
  _assert_unchanged,
  _colorize,
  _FakeClock,
  _FlakyAccount,
  _info,
  _make_client,
  _section,
)

NOON = datetime(2026, 6, 15, 12, 0)
LONG_AGO = datetime(2026, 5, 1, 12, 0)


# ----------------------------------------------------------------------------
# AuditLog
# ----------------------------------------------------------------------------


def run_audit_log_tests() -> None:
  _section("AuditLog: events are kept in memory and filtered")
  clock = _FakeClock(NOON)
  log = AuditLog(clock=clock)
  info = log.log(AuditLevel.INFO, AuditCategory.TRANSACTION, "deposit", "ok", client_id="c1")
  clock.current = NOON + timedelta(minutes=5)
  warning = log.log("warning", "risk", " transfer ", "risky", client_id="c1", account_id="a1")
  clock.current = NOON + timedelta(minutes=10)
  critical = log.log(
    AuditLevel.CRITICAL, AuditCategory.RISK, "transfer", "blocked", transaction_id="t1"
  )

  assert info.timestamp == NOON, "timestamp comes from the log clock"
  assert warning.level == AuditLevel.WARNING and warning.category == AuditCategory.RISK
  assert warning.action == "transfer", "action is stripped"
  assert log.filter() == [info, warning, critical]
  assert log.filter(min_level=AuditLevel.WARNING) == [warning, critical]
  assert log.filter(min_level="CRITICAL") == [critical]
  assert log.filter(category=AuditCategory.RISK) == [warning, critical]
  assert log.filter(action="deposit") == [info]
  assert log.filter(client_id="c1") == [info, warning]
  assert log.filter(account_id="a1") == [warning]
  assert log.filter(transaction_id="t1") == [critical]
  assert log.filter(category="RISK", client_id="c1") == [warning]
  _info("[OK] Every filter and a combination of filters")

  _section("AuditLog: since/until bounds are inclusive")
  assert log.filter(since=NOON + timedelta(minutes=5)) == [warning, critical]
  assert log.filter(until=NOON + timedelta(minutes=5)) == [info, warning]
  assert log.filter(
    since=NOON + timedelta(minutes=5), until=NOON + timedelta(minutes=5)
  ) == [warning]
  _assert_raises(
    InvalidOperationError,
    lambda: log.filter(since=datetime(2026, 6, 15, 12, tzinfo=timezone.utc)),
    "since with a timezone",
  )

  _section("AuditLog: event fields are validated")
  for label, kwargs in [
    ("blank action", {"action": "  "}),
    ("empty message", {"message": ""}),
    ("int client_id", {"client_id": 123}),
    ("non-str details key", {"details": {1: "x"}}),
    ("details not a mapping", {"details": [1]}),
    ("unknown level", {"level": "LOUD"}),
  ]:
    arguments = {"level": "INFO", "category": "RISK", "action": "a", "message": "m", **kwargs}
    _assert_raises(InvalidOperationError, lambda a=arguments: log.log(**a), label)
  assert len(log.filter()) == 3, "rejected events are not stored"

  _section("AuditLog: events cannot be changed, even nested details")
  nested = log.log("INFO", "RISK", "a", "m", details={"rules": ["night_time"], "meta": {"k": [1]}})
  _assert_raises(TypeError, lambda: operator.setitem(nested.details, "x", 1), "set a details key")
  _assert_raises(
    AttributeError, lambda: nested.details["rules"].append("forged"), "append to nested list"
  )
  _assert_raises(
    TypeError, lambda: operator.setitem(nested.details["meta"], "k", 2), "set a nested dict key"
  )
  _assert_raises(AttributeError, lambda: setattr(nested, "message", "x"), "set a field")
  assert hash(nested) is not None, "frozen events stay hashable"
  _info(f"[OK] {nested.details}")

  _section("AuditLog: JSONL file mirrors memory")
  with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / "audit.jsonl"
    file_log = AuditLog(clock=_FakeClock(NOON), file_path=path)
    first = file_log.log(
      "INFO", "TRANSACTION", "deposit", "Пополнение", details={"amount": 10.0}
    )
    second = file_log.log("WARNING", "RISK", "transfer", "m", details={"rules": ["a", "b"]})
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2 and "Пополнение" in lines[0], "one JSON line per event, UTF-8"
    assert json.loads(lines[1])["details"]["rules"] == ["a", "b"]
    assert JsonlFileSink(path).read_all() == [first, second] == file_log.filter()
    _info("[OK] Read back equals memory, including nested tuples")

  _section("AuditLog: a failed file write warns but keeps the event")
  broken = AuditLog(clock=_FakeClock(NOON), file_path="/nonexistent-dir/audit.jsonl")
  with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    broken.log("INFO", "RISK", "a", "m")
  assert len(broken.filter()) == 1
  assert any(issubclass(w.category, RuntimeWarning) for w in caught), caught
  _info(f"[OK] Warning: {caught[0].message}")

  _section("AuditLog: without file_path no file is created")
  with tempfile.TemporaryDirectory() as directory:
    AuditLog().log("INFO", "RISK", "a", "m")
    assert list(Path(directory).iterdir()) == []
  _assert_raises(InvalidOperationError, lambda: AuditLog(file_path=123), "file_path=123")


# ----------------------------------------------------------------------------
# Risk: config, assessment, rules, analyzer
# ----------------------------------------------------------------------------


def _signal(points: int, rule: str = "r") -> RiskSignal:
  return RiskSignal(rule=rule, points=points, reason=f"{rule} fired")


def run_risk_config_tests() -> None:
  _section("RiskConfig: defaults and validation")
  config = RiskConfig()
  assert (config.signal_points, config.medium_threshold, config.high_threshold) == (40, 30, 70)
  for label, kwargs in [
    ("night start == end", {"night_start_hour": 5, "night_end_hour": 5}),
    ("night hour 24", {"night_end_hour": 24}),
    ("fractional operations", {"frequency_max_operations": 2.7}),
    ("zero operations", {"frequency_max_operations": 0}),
    ("window as string", {"frequency_window": "10m"}),
    ("zero window", {"frequency_window": timedelta(0)}),
    ("negative account age", {"new_account_max_age": timedelta(days=-1)}),
    ("medium == high", {"medium_threshold": 70}),
    ("bool points", {"signal_points": True}),
    ("zero threshold", {"large_amount_threshold": 0}),
  ]:
    _assert_raises(InvalidOperationError, lambda k=kwargs: RiskConfig(**k), label)

  _section("RiskAssessment: score and level from signals")
  for points, expected in [
    ((), RiskLevel.LOW),
    ((29,), RiskLevel.LOW),
    ((30,), RiskLevel.MEDIUM),
    ((69,), RiskLevel.MEDIUM),
    ((70,), RiskLevel.HIGH),
    ((40, 40), RiskLevel.HIGH),
  ]:
    assessment = RiskAssessment.from_signals([_signal(p) for p in points], config)
    assert assessment.level == expected and assessment.score == sum(points), (points, assessment)
  two = RiskAssessment.from_signals([_signal(40, "a"), _signal(40, "b")], config)
  assert two.reasons == ("a fired", "b fired") and isinstance(two.signals, tuple)
  _info("[OK] 0 → LOW, 30 → MEDIUM, 70 → HIGH; boundaries included")
  _assert_raises(
    InvalidOperationError, lambda: RiskAssessment(RiskLevel.LOW, -1), "negative score"
  )
  _assert_raises(InvalidOperationError, lambda: _signal(0), "signal with 0 points")


def _context(
  *,
  now: datetime = NOON,
  amount_in_base: float = 100.0,
  recent: int = 0,
  receiver: BankAccount | None = None,
  config: RiskConfig | None = None,
) -> RiskContext:
  return RiskContext(
    now=now,
    config=config or RiskConfig(),
    amount_in_base=amount_in_base,
    recent_operations=tuple(now - timedelta(minutes=1) for _ in range(recent)),
    receiver=receiver,
  )


def _opened_account(opened_at: datetime) -> BankAccount:
  account = BankAccount(owner=_make_client("Rita", "Rule", "+79000000041"))
  account._mark_managed(opened_at)
  return account


def run_risk_rule_tests() -> None:
  transfer = Transaction("transfer", 100, "USD", "from-1", "to-1", clock=_FakeClock(NOON))
  deposit = Transaction("deposit", 100, "USD", to_account_id="to-1", clock=_FakeClock(NOON))
  external = Transaction(
    "external_transfer", 100, "USD", "from-1", "EXT", clock=_FakeClock(NOON)
  )

  _section("LargeAmountRule: threshold in base currency, inclusive")
  rule = LargeAmountRule()
  assert rule.evaluate(transfer, _context(amount_in_base=9999.99)) is None
  signal = rule.evaluate(transfer, _context(amount_in_base=10_000.0))
  assert signal is not None and signal.rule == "large_amount" and signal.points == 40
  assert rule.evaluate(deposit, _context(amount_in_base=50_000.0)) is not None, "any type"
  custom = RiskConfig(large_amount_threshold=500.0, signal_points=10)
  custom_signal = rule.evaluate(transfer, _context(amount_in_base=500.0, config=custom))
  assert custom_signal is not None and custom_signal.points == 10
  assert "threshold 500.0" in custom_signal.reason, custom_signal.reason
  _info(f"[OK] {signal.reason}")

  _section("HighFrequencyRule: the operation after the limit is flagged")
  rule = HighFrequencyRule()
  assert rule.evaluate(transfer, _context(recent=4)) is None
  signal = rule.evaluate(transfer, _context(recent=5))
  assert signal is not None and signal.rule == "high_frequency"
  _info(f"[OK] {signal.reason}")

  _section("NewAccountTransferRule: only transfers to recently opened accounts")
  rule = NewAccountTransferRule()
  fresh = _opened_account(NOON - timedelta(hours=3))
  week_old = _opened_account(NOON - timedelta(days=7))
  signal = rule.evaluate(transfer, _context(receiver=fresh))
  assert signal is not None and "3 hour(s) ago" in signal.reason, signal
  assert rule.evaluate(transfer, _context(receiver=_opened_account(NOON - timedelta(days=2))))
  assert rule.evaluate(transfer, _context(receiver=week_old)) is None, "7 days is no longer new"
  assert rule.evaluate(deposit, _context(receiver=fresh)) is None, "deposit is not a transfer"
  assert rule.evaluate(external, _context(receiver=None)) is None, "external has no receiver"
  _info(f"[OK] {signal.reason}")

  _section("NightTimeRule: 00:00 to 04:59 is night")
  rule = NightTimeRule()
  for hour, minute, flagged in [(0, 0, True), (4, 59, True), (5, 0, False), (23, 59, False)]:
    now = NOON.replace(hour=hour, minute=minute)
    assert (rule.evaluate(transfer, _context(now=now)) is not None) is flagged, (hour, minute)
  signal = rule.evaluate(transfer, _context(now=NOON.replace(hour=3)))
  assert signal is not None and "03:00" in signal.reason
  _info(f"[OK] {signal.reason}")
  assert [type(r) for r in DEFAULT_RULES] == [
    LargeAmountRule, HighFrequencyRule, NewAccountTransferRule, NightTimeRule
  ]


class _AlwaysRule:
  def __init__(self, code: str) -> None:
    self.code = code

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal:
    return RiskSignal(rule=self.code, points=context.config.signal_points, reason=self.code)


class _BrokenRule:
  code = "broken"

  def evaluate(self, transaction: Transaction, context: RiskContext) -> RiskSignal | None:
    raise RuntimeError("rule bug")


def run_risk_analyzer_tests() -> None:
  clock = _FakeClock(NOON)
  bank = Bank("Analyzer Bank", clock=clock, risk_rules=())
  owner = bank.add_client(_make_client("Alex", "Count", "+79000000042"), "1111")
  first = bank.open_account(BankAccount(owner=owner, balance=100.0))
  second = bank.open_account(BankAccount(owner=owner, currency="EUR"))
  lookup = bank.get_account  # only known ids are used below

  def transfer() -> Transaction:
    return Transaction("transfer", 10, "USD", first.account_id, second.account_id, clock=clock)

  _section("RiskAnalyzer: level from the number of signals")
  for rules, expected in [
    ((), RiskLevel.LOW),
    ((_AlwaysRule("a"),), RiskLevel.MEDIUM),
    ((_AlwaysRule("a"), _AlwaysRule("b")), RiskLevel.HIGH),
  ]:
    analyzer = RiskAnalyzer(CurrencyConverter(), rules=rules, clock=clock, account_lookup=lookup)
    assert analyzer.assess(transfer()).level == expected, (rules, expected)
  _info("[OK] no rules → LOW, one signal → MEDIUM, two → HIGH")

  _section("RiskAnalyzer: assess is read-only, record counts per client")
  analyzer = RiskAnalyzer(
    CurrencyConverter(), rules=[HighFrequencyRule()], clock=clock, account_lookup=lookup
  )
  for _ in range(3):
    assert analyzer.assess(transfer()).level == RiskLevel.LOW
  for _ in range(4):
    analyzer.record(transfer())
  # A deposit to the client's other account counts towards the same client.
  analyzer.record(Transaction("deposit", 5, "EUR", to_account_id=second.account_id, clock=clock))
  assessment = analyzer.assess(transfer())
  assert assessment.level == RiskLevel.MEDIUM, assessment
  _info(f"[OK] {assessment.reasons[0]}")

  _section("RiskAnalyzer: history older than the window is dropped")
  clock.current = NOON + timedelta(minutes=10)
  assert analyzer.assess(transfer()).level == RiskLevel.LOW
  clock.current = NOON

  _section("RiskAnalyzer: amount is converted to the base currency")
  seen: list[float] = []

  class _Spy:
    code = "spy"

    def evaluate(self, transaction: Transaction, context: RiskContext) -> None:
      seen.append(context.amount_in_base)

  spy_analyzer = RiskAnalyzer(CurrencyConverter(), rules=[_Spy()], clock=clock)
  spy_analyzer.assess(Transaction("deposit", 100, "EUR", to_account_id="x", clock=clock))
  spy_analyzer.assess(Transaction("deposit", 100, "USD", to_account_id="x", clock=clock))
  assert seen == [CurrencyConverter().convert(100, "EUR", "USD"), 100], seen
  _info(f"[OK] 100 EUR → {seen[0]} USD")

  _section("RiskAnalyzer: a failing rule is not treated as safe")
  broken = RiskAnalyzer(CurrencyConverter(), rules=[_BrokenRule()], clock=clock)
  _assert_raises(RuntimeError, lambda: broken.assess(transfer()), "rule raises")
  _assert_raises(
    InvalidOperationError,
    lambda: RiskAnalyzer(CurrencyConverter(), rules=[object()]),
    "object without code/evaluate",
  )


# ----------------------------------------------------------------------------
# Bank: normal and suspicious transactions
# ----------------------------------------------------------------------------


def _risk_bank() -> tuple[Bank, _FakeClock, Client, BankAccount, BankAccount]:
  """Bank with default risk rules and two accounts opened long ago."""
  clock = _FakeClock(LONG_AGO)
  bank = Bank("Risk Bank", clock=clock)
  client = bank.add_client(_make_client("Vera", "Normal", "+79000000043"), "2222")
  main = bank.open_account(BankAccount(owner=client, balance=100_000.0))
  savings = bank.open_account(BankAccount(owner=client, balance=0.0))
  clock.current = NOON
  return bank, clock, client, main, savings


def _risk_levels(bank: Bank) -> list[str]:
  return [e.details["risk_level"] for e in bank.audit_log.filter(category=AuditCategory.RISK)]


def run_normal_transactions_tests() -> None:
  _section("Normal transactions: day, small amounts, old accounts, spread in time")
  bank, clock, _client, main, savings = _risk_bank()
  for step, operation in enumerate(
    [
      lambda: bank.deposit(main.account_id, 500.0),
      lambda: bank.withdraw(main.account_id, 200.0),
      lambda: bank.transfer(main.account_id, savings.account_id, 1_000.0),
      lambda: bank.transfer(savings.account_id, main.account_id, 300.0),
      lambda: bank.external_transfer(main.account_id, "EXT-1", 50.0),
      lambda: bank.deposit(savings.account_id, 9_999.99),
    ]
  ):
    clock.current = NOON + timedelta(minutes=5 * step)
    operation()
  assert _risk_levels(bank) == [], "normal operations are LOW and not logged as risk"
  completed = bank.audit_log.filter(category=AuditCategory.TRANSACTION, min_level="INFO")
  assert len(completed) == 6 and bank.processing_failures == []
  _info(f"[OK] 6 normal operations, no risk events, balance={main.balance}")


def run_suspicious_transactions_tests() -> None:
  _section("Suspicious transactions: each signal alone is MEDIUM and allowed")
  bank, clock, client, main, savings = _risk_bank()
  clock.current = datetime(2026, 6, 14, 12, 0)
  fresh = bank.open_account(BankAccount(owner=client, balance=0.0))

  clock.current = NOON
  bank.transfer(main.account_id, savings.account_id, 15_000.0)              # large amount
  clock.current = NOON + timedelta(hours=1)
  bank.transfer(main.account_id, fresh.account_id, 10.0)                    # new account
  clock.current = datetime(2026, 6, 16, 3, 0)
  bank.deposit(main.account_id, 10.0)                                       # night
  clock.current = datetime(2026, 6, 16, 12, 0)
  for _ in range(5):
    bank.deposit(savings.account_id, 1.0)
  bank.deposit(savings.account_id, 1.0)                                     # 6th in window

  operations = AuditReporter(bank.audit_log).suspicious_operations()
  assert [(op.risk_level, op.rules, op.blocked) for op in operations] == [
    (RiskLevel.MEDIUM, ("large_amount",), False),
    (RiskLevel.MEDIUM, ("new_account_transfer",), False),
    (RiskLevel.MEDIUM, ("night_time",), False),
    (RiskLevel.MEDIUM, ("high_frequency",), False),
  ], operations
  assert bank.processing_failures == [], "MEDIUM operations are not rejected"
  _info(f"[OK] {len(operations)} operations flagged MEDIUM and completed")

  _section("Suspicious transactions: two signals are HIGH and blocked")
  clock.current = datetime(2026, 6, 17, 3, 0)
  for label, operation, accounts in [
    (
      "night + large amount",
      lambda: bank.transfer(main.account_id, savings.account_id, 20_000.0),
      (main, savings),
    ),
    (
      "night + new account",
      lambda: bank.transfer(main.account_id, fresh.account_id, 5.0),
      (main, fresh),
    ),
  ]:
    _assert_unchanged(RiskBlockedError, operation, label, *accounts)
  blocked = AuditReporter(bank.audit_log).suspicious_operations(min_level=RiskLevel.HIGH)
  assert [op.rules for op in blocked] == [
    ("large_amount", "night_time"), ("new_account_transfer", "night_time")
  ], blocked
  failures = bank.processing_failures
  assert [f.error_type for f in failures] == ["RiskBlockedError"] * 2
  assert all(not f.will_retry for f in failures), "blocked operations are not retried"
  assert all(f.message.startswith("Operation blocked: risk HIGH") for f in failures), failures
  _info(f"[OK] {failures[0].message}")

  _section("Suspicious transactions: rejected operations do not count as frequency")
  bank, clock, _client, main, _savings = _risk_bank()
  poor = bank.open_account(BankAccount(owner=_client, balance=0.0))
  for _ in range(6):
    _assert_raises(
      InsufficientFundsError, lambda: bank.withdraw(poor.account_id, 10.0), "no money"
    )
  bank.deposit(main.account_id, 1.0)
  assert _risk_levels(bank) == [], "failed attempts are not in the frequency history"
  _info("[OK] 6 rejected withdrawals did not trigger high_frequency")

  _section("Suspicious transactions: the risk check also runs for the queue")
  bank, clock, client, main, savings = _risk_bank()
  clock.current = datetime(2026, 6, 16, 3, 0)
  queued = bank.schedule(
    Transaction("transfer", 20_000, "USD", main.account_id, savings.account_id, clock=clock)
  )
  assert bank.process_scheduled() == [queued]
  assert queued.status == TransactionStatus.REJECTED
  assert queued.failure_reason.startswith("Operation blocked"), queued.failure_reason
  _info(f"[OK] {queued}")


# ----------------------------------------------------------------------------
# Reports
# ----------------------------------------------------------------------------


def run_report_tests() -> None:
  _section("Reports: built from a mixed history")
  clock = _FakeClock(LONG_AGO)
  bank = Bank("Report Bank", clock=clock)
  ann = bank.add_client(_make_client("Ann", "Report", "+79000000044"), "3333")
  bob = bank.add_client(_make_client("Bob", "Report", "+79000000045"), "4444")
  ann_main = bank.open_account(BankAccount(owner=ann, balance=50_000.0))
  ann_other = bank.open_account(BankAccount(owner=ann))
  bob_main = bank.open_account(BankAccount(owner=bob, balance=100.0))
  bob_flaky = bank.open_account(_FlakyAccount(owner=bob, failures=1))
  clock.current = datetime(2026, 6, 14, 12, 0)
  bob_fresh = bank.open_account(BankAccount(owner=bob))

  clock.current = NOON
  bank.deposit(ann_main.account_id, 100.0)
  bank.transfer(ann_main.account_id, ann_other.account_id, 15_000.0)        # MEDIUM
  _assert_raises(
    InsufficientFundsError, lambda: bank.withdraw(bob_main.account_id, 1_000.0), "no money"
  )
  _assert_raises(
    InvalidOperationError, lambda: bank.deposit("missing", 5.0), "unknown account"
  )
  bank.schedule(
    Transaction("transfer", 10, "USD", bob_main.account_id, bob_flaky.account_id, clock=clock)
  )
  bank.process_scheduled()                                                  # attempt 1 fails
  clock.current = NOON + timedelta(minutes=1)
  bank.process_scheduled()                                                  # retry succeeds
  clock.current = datetime(2026, 6, 16, 3, 0)
  bank.deposit(bob_main.account_id, 1.0)                                    # MEDIUM night
  _assert_raises(
    RiskBlockedError,
    lambda: bank.transfer(bob_main.account_id, bob_fresh.account_id, 5.0),  # HIGH
    "night transfer to a new account",
  )
  for _ in range(3):
    _assert_raises(
      InvalidOperationError, lambda: bank.authenticate_client(bob.client_id, "0000"), "wrong PIN"
    )

  reporter = AuditReporter(bank.audit_log)

  _section("Reports: suspicious operations")
  suspicious = reporter.suspicious_operations()
  assert [(op.operation, op.risk_level, op.blocked) for op in suspicious] == [
    ("transfer", RiskLevel.MEDIUM, False),
    ("deposit", RiskLevel.MEDIUM, False),
    ("transfer", RiskLevel.HIGH, True),
  ], suspicious
  assert suspicious[0].amount == 15_000.0 and suspicious[0].currency == "USD"
  assert suspicious[0].client_id == ann.client_id
  assert [op.operation for op in reporter.suspicious_operations(min_level="HIGH")] == ["transfer"]
  assert len(reporter.suspicious_operations(since=datetime(2026, 6, 16))) == 2
  for operation in suspicious:
    _info(operation.to_text())

  _section("Reports: client risk profile")
  bob_profile = reporter.client_risk_profile(bob.client_id)
  assert (bob_profile.completed, bob_profile.rejected, bob_profile.total_operations) == (2, 2, 4)
  assert (bob_profile.flagged, bob_profile.blocked) == (1, 1)
  assert bob_profile.security_incidents == 1, "PIN lockout"
  assert bob_profile.top_rules == (("night_time", 2), ("new_account_transfer", 1))
  assert bob_profile.risk_level == RiskLevel.HIGH
  ann_profile = reporter.client_risk_profile(ann.client_id)
  assert (ann_profile.completed, ann_profile.rejected, ann_profile.risk_level) == (
    2, 0, RiskLevel.MEDIUM
  )
  nobody = reporter.client_risk_profile("nobody")
  assert (nobody.total_operations, nobody.risk_level, nobody.top_rules) == (0, RiskLevel.LOW, ())
  _info(bob_profile.to_text())

  _section("Reports: error statistics")
  stats = reporter.error_stats()
  assert (stats.completed, stats.rejected, stats.finished) == (4, 3, 7), stats
  assert stats.retried_attempts == 1, "the retried transfer is not a rejection"
  assert stats.blocked_by_risk == 1
  assert stats.failure_rate == round(3 / 7, 4)
  assert stats.by_error_type == (
    ("InsufficientFundsError", 1), ("InvalidOperationError", 1), ("RiskBlockedError", 1)
  ), "ties are sorted by name"
  assert stats.by_operation == (("deposit", 1), ("transfer", 1), ("withdrawal", 1))
  _info(stats.to_text())

  _section("Reports: empty log and bad input")
  empty = AuditReporter(AuditLog()).error_stats()
  assert (empty.finished, empty.failure_rate) == (0, 0.0), "no division by zero"
  _assert_raises(InvalidOperationError, lambda: AuditReporter(object()), "reader without filter")
  _assert_raises(InvalidOperationError, lambda: reporter.client_risk_profile(" "), "blank id")
  _assert_raises(
    InvalidOperationError, lambda: reporter.suspicious_operations(min_level="EXTREME"), "level"
  )


# ----------------------------------------------------------------------------
# Regressions: bypasses and bugs found during the stage
# ----------------------------------------------------------------------------


def run_regression_tests() -> None:
  clock = _FakeClock(NOON)
  bank = Bank("Regression Bank", clock=clock, risk_rules=())
  owner = bank.add_client(_make_client("Reg", "Ression", "+79000000046"), "5555")
  other = bank.add_client(_make_client("Oth", "Er", "+79000000047"), "6666")
  account = bank.open_account(BankAccount(owner=owner, balance=100.0))
  eur = bank.open_account(BankAccount(owner=owner, balance=0.0, currency="EUR"))

  _section("Regression: direct money operations on a bank account at 03:00")
  clock.current = datetime(2026, 6, 16, 3, 0)
  for label, operation in [
    ("account.deposit", lambda: account.deposit(50.0)),
    ("account.withdraw", lambda: account.withdraw(10.0)),
  ]:
    _assert_unchanged(InvalidOperationError, operation, label, account)
  clock.current = NOON

  _section("Regression: identity and state cannot be changed from outside")
  transaction = Transaction("deposit", 5, "USD", to_account_id=account.account_id, clock=clock)
  for label, attempt in [
    ("client.status = ACTIVE", lambda: setattr(owner, "status", ClientStatus.ACTIVE)),
    ("client.client_id = x", lambda: setattr(owner, "client_id", "x")),
    ("client.account_ids.append", lambda: owner.account_ids.append("x")),
    ("account.owner = other", lambda: setattr(account, "owner", other)),
    ("account.account_id = x", lambda: setattr(account, "account_id", "x")),
    ("account.status = CLOSED", lambda: setattr(account, "status", "CLOSED")),
    ("account.opened_at = None", lambda: setattr(account, "opened_at", None)),
    ("transaction.complete()", lambda: transaction.complete()),
    ("bank.audit_log.log(...)", lambda: bank.audit_log.log("ERROR", "RISK", "x", "fake")),
  ]:
    _assert_raises(AttributeError, attempt, label)
  assert transaction.status == TransactionStatus.PENDING

  _section("Regression: PIN lockout cannot be undone by the client object")
  for _ in range(3):
    _assert_raises(
      InvalidOperationError, lambda: bank.authenticate_client(owner.client_id, "0000"), "wrong PIN"
    )
  assert owner.status == ClientStatus.BLOCKED
  _assert_unchanged(
    InvalidOperationError, lambda: bank.withdraw(account.account_id, 10.0), "blocked", account
  )

  _section("Regression: ids with spaces credit the account currency")
  bank2 = Bank("Spaces Bank", clock=clock, risk_rules=())
  client = bank2.add_client(_make_client("Spa", "Ce", "+79000000048"), "7777")
  eur2 = bank2.open_account(BankAccount(owner=client, balance=0.0, currency="EUR"))
  returned = bank2.deposit(f" {eur2.account_id} ", 10.0)
  assert returned is eur2 and eur2.balance == 10.0, eur2.balance
  _info(f"[OK] 10 EUR credited, balance={eur2.balance}")

  _section("Regression: an unknown account is logged as a rejected transaction")
  _assert_raises(InvalidOperationError, lambda: bank2.deposit("missing", 5.0), "unknown account")
  failure = bank2.processing_failures[-1]
  event = bank2.audit_log.filter(transaction_id=failure.transaction_id)[-1]
  assert (event.account_id, event.client_id, failure.will_retry) == ("missing", None, False)

  _section("Regression: foreign TRANSACTION events do not break processing_failures")
  log = AuditLog(clock=clock)
  log.log("ERROR", "TRANSACTION", "withdrawal", "not a failure", details={"risk": "HIGH"})
  processor_bank = Bank("Foreign Bank", clock=clock, audit_log=log, risk_rules=())
  assert processor_bank.processing_failures == []
  _assert_raises(
    InvalidOperationError,
    lambda: ProcessingFailure.from_audit_event(log.filter()[0]),
    "convert a foreign event",
  )

  _section("Regression: monthly interest keeps cents and ignores client blocking")
  bank3 = Bank("Interest Bank", clock=clock, risk_rules=())
  saver = bank3.add_client(_make_client("Sav", "Er", "+79000000049"), "8888")
  savings = bank3.open_account(SavingsAccount(owner=saver, balance=1234.56))
  saver._set_status(ClientStatus.BLOCKED)
  assert bank3.apply_monthly_interest(savings.account_id) == 6.17
  assert savings.balance == 1240.73
  _assert_raises(
    InvalidOperationError, lambda: savings.apply_monthly_interest(), "direct interest"
  )
  _info(f"[OK] interest 6.17, balance={savings.balance}")
  assert eur.balance == 0.0


def run_audit_risk_tests() -> None:
  run_audit_log_tests()
  run_risk_config_tests()
  run_risk_rule_tests()
  run_risk_analyzer_tests()
  run_normal_transactions_tests()
  run_suspicious_transactions_tests()
  run_report_tests()
  run_regression_tests()


if __name__ == "__main__":
  run_audit_risk_tests()
  print(_colorize("\nAll audit and risk checks passed!", "green", "bold"))
