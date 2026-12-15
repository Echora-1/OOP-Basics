import math
import operator
import os
import sys
from datetime import date, datetime, timedelta
from typing import Any, cast

from src.models import (
  DEFAULT_RATES,
  AccountClosedError,
  AccountFrozenError,
  AuditCategory,
  Bank,
  BankAccount,
  Client,
  ClientStatus,
  Currency,
  CurrencyConverter,
  InsufficientFundsError,
  InvalidOperationError,
  InvestmentAccount,
  PremiumAccount,
  ProcessingFailure,
  SavingsAccount,
  Status,
  Transaction,
  TransactionPriority,
  TransactionProcessor,
  TransactionQueue,
  TransactionStatus,
  TransactionType,
  TransientError,
)

_COLORS = {
    "reset": "\033[0m",
    "bold": "\033[1m",
    "dim": "\033[2m",
    "green": "\033[32m",
    "red": "\033[31m",
    "yellow": "\033[33m",
    "cyan": "\033[36m",
}


def _use_color() -> bool:
  if os.getenv("NO_COLOR"):
    return False
  return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _colorize(text: str, *styles: str) -> str:
  if not _use_color() or not styles:
    return text
  prefix = "".join(_COLORS[s] for s in styles if s in _COLORS)
  return f"{prefix}{text}{_COLORS['reset']}"


def _section(title: str) -> None:
  print(_colorize(f"\n-- {title} --", "cyan", "bold"))


def _info(message: str) -> None:
  print(_colorize(message, "dim"))


def _assert_raises(expected_exc: type[BaseException], fn, label: str) -> None:
  try:
    fn()
  except expected_exc as exc:
    print(
        _colorize(
            f"[OK] {label}: raised {type(exc).__name__} ({exc})", "green"
        )
    )
  except Exception as exc:
    raise AssertionError(
        _colorize(
            f"[FAIL] {label}: expected {expected_exc.__name__}, got {type(exc).__name__}: {exc}",
            "red",
            "bold",
        )
    ) from exc
  else:
    raise AssertionError(
        _colorize(
            f"[FAIL] {label}: expected {expected_exc.__name__}, but no exception was raised",
            "red",
            "bold",
        )
    )


def _years_ago(today: date, years: int) -> date:
  try:
    return today.replace(year=today.year - years)
  except ValueError:
    # 29 февраля -> 28 февраля в невисокосный год
    return today.replace(year=today.year - years, day=28)


def run_client_tests() -> tuple[Client, Client]:
  today = date.today()

  _section("Client valid creation & properties")
  owner = Client(
      first_name="  Ivan ",
      last_name=" Ivanov ",
      middle_name=" Petrovich ",
      birth_date=date(1995, 5, 15),
      phone="+7 (999) 123-45-67",
      email="  IVAN.IVANOV@Example.COM ",
  )
  assert owner.first_name == "Ivan"
  assert owner.last_name == "Ivanov"
  assert owner.middle_name == "Petrovich"
  assert owner.full_name == "Ivanov Ivan Petrovich"
  assert owner.email == "ivan.ivanov@example.com"
  assert owner.status == ClientStatus.ACTIVE
  assert owner.account_ids == ()
  assert owner.age >= 30
  _info(f"Created client: {owner} (age={owner.age})")

  frozen_owner = Client(
      first_name="Anna",
      last_name="Smirnova",
      birth_date=date(1998, 10, 20),
      phone="+79001112233",
      status=ClientStatus.BLOCKED,
  )
  assert frozen_owner.middle_name is None
  assert frozen_owner.email is None
  assert frozen_owner.full_name == "Smirnova Anna"
  assert frozen_owner.status == ClientStatus.BLOCKED
  _info(f"Created client without middle_name/email: {frozen_owner}")

  _section("Client age boundary checks (>= 18)")
  exact_18_birth = _years_ago(today, 18)
  adult_today = Client(
      first_name="Petr",
      last_name="Sidorov",
      birth_date=exact_18_birth,
      phone="+79005554433",
  )
  assert (
      adult_today.age == 18
  ), f"Expected exact age 18, got {adult_today.age}"
  _info(
      f"[OK] Exact 18th birthday today allowed (birth_date={exact_18_birth}, age={adult_today.age})"
  )

  almost_18_birth = exact_18_birth + timedelta(days=1)
  _assert_raises(
      InvalidOperationError,
      lambda: Client(
          first_name="Petr",
          last_name="Sidorov",
          birth_date=almost_18_birth,
          phone="+79005554433",
      ),
      f"Client turns 18 tomorrow ({almost_18_birth})",
  )

  _assert_raises(
      InvalidOperationError,
      lambda: Client(
          first_name="Future",
          last_name="User",
          birth_date=today + timedelta(days=1),
          phone="+79005554433",
      ),
      "Client birth_date in the future",
  )

  _assert_raises(
      InvalidOperationError,
      lambda: Client(
          first_name="Ancient",
          last_name="User",
          birth_date=date(1850, 1, 1),
          phone="+79005554433",
      ),
      "Client unrealistic age (> MAX_CLIENT_AGE)",
  )

  _section("Client invalid inputs")
  for bad_name in ["", "   ", 123, None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_name: Client(
            first_name=v,
            last_name="Ivanov",
            birth_date=date(1995, 1, 1),
            phone="+79001112233",
        ),
        f"Client first_name={bad_name!r}",
    )
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_name: Client(
            first_name="Ivan",
            last_name=v,
            birth_date=date(1995, 1, 1),
            phone="+79001112233",
        ),
        f"Client last_name={bad_name!r}",
    )

  for empty_middle in ["", "   "]:
    c = Client(
        first_name="Ivan",
        last_name="Ivanov",
        middle_name=empty_middle,
        birth_date=date(1995, 1, 1),
        phone="+79001112233",
    )
    assert c.middle_name is None

  for bad_middle in [123, True, []]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_middle: Client(
            first_name="Ivan",
            last_name="Ivanov",
            middle_name=v,
            birth_date=date(1995, 1, 1),
            phone="+79001112233",
        ),
        f"Client middle_name={bad_middle!r}",
    )

  for bad_birth in ["not-a-date", "2020-99-99", 19950101, None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_birth: Client(
            first_name="Ivan",
            last_name="Ivanov",
            birth_date=v,
            phone="+79001112233",
        ),
        f"Client birth_date={bad_birth!r}",
    )

  for bad_phone in ["", "   ", "abc", "12345", "1" * 20, "8+9001112233", 1234567]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_phone: Client(
            first_name="Ivan",
            last_name="Ivanov",
            birth_date=date(1995, 1, 1),
            phone=v,
        ),
        f"Client phone={bad_phone!r}",
    )

  for bad_email in ["", "   ", "plainaddress", "user@", "@domain.com", "user@domain", "user@dom..com", 123]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_email: Client(
            first_name="Ivan",
            last_name="Ivanov",
            birth_date=date(1995, 1, 1),
            phone="+79001112233",
            email=v,
        ),
        f"Client email={bad_email!r}",
    )

  _assert_raises(
      InvalidOperationError,
      lambda: Client(
          first_name="Ivan",
          last_name="Ivanov",
          birth_date=date(1995, 1, 1),
          phone="+79001112233",
          status="UNKNOWN_STATUS",
      ),
      "Client invalid status",
  )

  return owner, frozen_owner


def run_tests() -> None:
  owner, frozen_owner = run_client_tests()

  _section("BankAccount owner validation")
  for bad_owner in [{"first_name": "Ivan", "last_name": "Ivanov"}, "Ivan Ivanov", None, 123]:
    _assert_raises(
        InvalidOperationError,
        lambda o=bad_owner: BankAccount(owner=o, balance=100.0),
        f"BankAccount non-Client owner={bad_owner!r}",
    )

  active_account = BankAccount(
      owner=owner,
      balance=500.0,
      status=Status.ACTIVE,
      currency=Currency.USD,
  )
  frozen_account = BankAccount(
      owner=frozen_owner,
      balance=1000.0,
      status=Status.FROZEN,
      currency=Currency.EUR,
  )

  assert active_account.get_account_info()["owner"] == owner.full_name
  assert f"Owner: {owner.full_name}" in str(active_account)

  _section("Initial accounts")
  print(active_account, end="\n\n")
  print(frozen_account, end="\n\n")

  _section("Frozen account operations")
  for action_name, fn in [
      ("deposit", lambda: frozen_account.deposit(100.0)),
      ("withdraw", lambda: frozen_account.withdraw(50.0)),
  ]:
    _assert_raises(AccountFrozenError, fn, f"frozen {action_name}")

  _section("Valid operations on active account")
  active_account.deposit(250.0)
  _info(
      f"After deposit +250.0: {active_account._balance} {active_account.currency.value}"
  )

  active_account.withdraw(150.0)
  _info(
      f"After withdraw -150.0: {active_account._balance} {active_account.currency.value}"
  )

  # ------------------------------------------------------------------
  # 1. SavingsAccount
  # ------------------------------------------------------------------
  _section("SavingsAccount valid flow & apply_monthly_interest")
  savings = SavingsAccount(
      owner=owner,
      balance=1000.0,
      min_balance=100.0,
      interest_monthly_rate=0.01,
      status=Status.ACTIVE,
      currency=Currency.USD,
  )
  savings.deposit(200.0)
  savings.withdraw(100.0)
  savings.apply_monthly_interest()
  assert (
      savings._balance == 1111.0
  ), f"Unexpected savings balance: {savings._balance}"
  _info(f"After monthly interest (+1% on 1100.0): {savings._balance}")

  _assert_raises(
      InsufficientFundsError,
      lambda: savings.withdraw(1050.0),
      "savings withdraw below min_balance",
  )

  low_savings = SavingsAccount(
      owner=owner,
      balance=50.0,
      min_balance=100.0,
      interest_monthly_rate=0.01,
  )
  _assert_raises(
      InvalidOperationError,
      low_savings.apply_monthly_interest,
      "savings interest when balance < min_balance",
  )

  _section("SavingsAccount invalid inputs")
  for bad_val in [-10.0, 0.0, math.inf, -math.inf, math.nan, True, "100"]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_val: SavingsAccount(owner=owner, min_balance=v),
        f"SavingsAccount min_balance={bad_val!r}",
    )
  for bad_rate in [-0.01, math.inf, -math.inf, math.nan, True, "0.01"]:
    _assert_raises(
        InvalidOperationError,
        lambda r=bad_rate: SavingsAccount(owner=owner, interest_monthly_rate=r),
        f"SavingsAccount interest_monthly_rate={bad_rate!r}",
    )
  for bad_amount in [-50.0, math.inf, -math.inf, math.nan, True]:
    _assert_raises(
        InvalidOperationError,
        lambda a=bad_amount: savings.withdraw(a),
        f"SavingsAccount withdraw amount={bad_amount!r}",
    )

  # ------------------------------------------------------------------
  # 2. PremiumAccount
  # ------------------------------------------------------------------
  _section("PremiumAccount valid flow & overdraft/fixed fee")
  premium = PremiumAccount(
      owner=owner,
      balance=200.0,
      withdrawal_limit=1000.0,
      overdraft_limit=300.0,
      fixed_fee=15.0,
      status=Status.ACTIVE,
      currency=Currency.EUR,
  )
  assert premium.available_funds == 500.0, premium.available_funds
  premium.withdraw(200.0)
  assert premium.balance == -15.0, f"Unexpected premium balance: {premium.balance}"
  assert premium.available_funds == 285.0, premium.available_funds
  _info(f"After overdraft withdraw (200 + fixed fee 15): {premium.balance}")
  assert "Fixed fee: 15.0 EUR" in str(premium)

  _assert_raises(
      InsufficientFundsError,
      lambda: premium.withdraw(300.0),
      "premium withdraw exceeding overdraft_limit",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: premium.withdraw(1500.0),
      "premium withdraw exceeding withdrawal_limit",
  )

  _section("PremiumAccount invalid inputs")
  for bad_balance in [-1.0, math.inf, -math.inf, math.nan, True]:
    _assert_raises(
        InvalidOperationError,
        lambda b=bad_balance: PremiumAccount(owner=owner, balance=b),
        f"PremiumAccount initial balance={bad_balance!r}",
    )
  for bad_limit in [-50.0, math.inf, -math.inf, math.nan, True]:
    _assert_raises(
        InvalidOperationError,
        lambda lim=bad_limit: PremiumAccount(owner=owner, overdraft_limit=lim),
        f"PremiumAccount overdraft_limit={bad_limit!r}",
    )
  for bad_fee in [-0.05, math.inf, -math.inf, math.nan, True, "15"]:
    _assert_raises(
        InvalidOperationError,
        lambda f=bad_fee: PremiumAccount(owner=owner, fixed_fee=f),
        f"PremiumAccount fixed_fee={bad_fee!r}",
    )
  no_fee_premium = PremiumAccount(owner=owner, balance=100.0, fixed_fee=0)
  no_fee_premium.withdraw(100.0)
  assert no_fee_premium.balance == 0.0, no_fee_premium.balance
  _info("[OK] PremiumAccount fixed_fee=0 allowed: withdraw without fee")

  _section("PremiumAccount fee is fixed, not percentage")
  fee_premium = PremiumAccount(owner=owner, balance=1000.0, fixed_fee=15.0)
  assert fee_premium.withdrawal_fee(10.0) == fee_premium.withdrawal_fee(1000.0) == 15.0
  fee_premium.withdraw(10.0)
  assert fee_premium.balance == 975.0, fee_premium.balance
  fee_premium.withdraw(100.0)
  assert fee_premium.balance == 860.0, fee_premium.balance
  _info(f"Withdraw 10 and 100 both charged 15.0 fee, balance: {fee_premium.balance}")

  _section("PremiumAccount withdrawal_limit is checked before balance")
  limited = PremiumAccount(
      owner=owner,
      balance=0.0,
      withdrawal_limit=100.0,
      overdraft_limit=0.0,
      fixed_fee=0.0,
  )
  _assert_raises(
      InvalidOperationError,
      lambda: limited.withdraw(150.0),
      "premium over withdrawal_limit with empty balance",
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: limited.withdraw(50.0),
      "premium within withdrawal_limit with empty balance",
  )

  _section("PremiumAccount overdraft boundary")
  boundary = PremiumAccount(
      owner=owner, balance=0.0, overdraft_limit=100.0, fixed_fee=1.5
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: boundary.withdraw(99.0),
      "premium 99 + fee 1.5 exceeds overdraft 100",
  )
  boundary.withdraw(98.5)
  assert boundary.balance == -100.0, boundary.balance
  assert boundary.available_funds == 0.0, boundary.available_funds
  _info("[OK] Withdraw exactly up to overdraft_limit allowed, available_funds=0.0")

  _section("available_funds for every account type")
  for account, expected in [
      (BankAccount(owner=owner, balance=500.0), 500.0),
      (SavingsAccount(owner=owner, balance=1000.0, min_balance=100.0), 900.0),
      (SavingsAccount(owner=owner, balance=50.0, min_balance=100.0), 0.0),
      (PremiumAccount(owner=owner, balance=200.0, overdraft_limit=300.0), 500.0),
      (PremiumAccount(owner=owner, balance=0.0, overdraft_limit=0.0), 0.0),
      (InvestmentAccount(owner=owner, portfolio={"stocks": 300.0}), 0.0),
      (
          InvestmentAccount(owner=owner, portfolio={"stocks": 300.0}, cash=50.0),
          50.0,
      ),
  ]:
    assert account.available_funds == expected, (
        f"{type(account).__name__}: expected {expected}, got {account.available_funds}"
    )
    _info(f"[OK] {type(account).__name__}(balance={account.balance}) "
          f"available_funds={account.available_funds}")

  _section("Accounts without fee charge exact amount")
  for account in [
      BankAccount(owner=owner, balance=500.0),
      SavingsAccount(owner=owner, balance=500.0, min_balance=100.0),
  ]:
    assert account.withdrawal_fee(100.0) == 0.0
    account.withdraw(100.0)
    assert account.balance == 400.0, f"{type(account).__name__}: {account.balance}"
  exact_savings = SavingsAccount(owner=owner, balance=300.0, min_balance=100.0)
  exact_savings.withdraw(200.0)
  assert exact_savings.balance == 100.0, exact_savings.balance
  _info("[OK] Savings withdraw exactly down to min_balance allowed")

  _section("Fractional amounts keep cents")
  cents = BankAccount(owner=owner, balance=100.0)
  cents.deposit(0.25)
  assert cents.balance == 100.25, f"deposit 0.25: {cents.balance!r}"
  cents.withdraw(10.4)
  assert cents.balance == 89.85, f"withdraw 10.4: {cents.balance!r}"
  float_drift = BankAccount(owner=owner, balance=0.3)
  float_drift.withdraw(0.1)
  assert float_drift.balance == 0.2, f"0.3 - 0.1: {float_drift.balance!r}"
  premium_cents = PremiumAccount(owner=owner, balance=10.0, fixed_fee=1.5)
  premium_cents.withdraw(5.25)
  assert premium_cents.balance == 3.25, f"premium 10 - 5.25 - 1.5: {premium_cents.balance!r}"
  _info(f"[OK] Cents preserved: {cents.balance}, {float_drift.balance}, "
        f"{premium_cents.balance}")

  # ------------------------------------------------------------------
  # 3. InvestmentAccount
  # ------------------------------------------------------------------
  _section("InvestmentAccount valid flow & project_yearly_growth")
  investment = InvestmentAccount(
      owner=owner,
      portfolio={"stocks": 1000.0, "bonds": 500.0, "etf": 500.0},
      status=Status.ACTIVE,
      currency=Currency.USD,
  )
  assert investment.balance == 2000.0, f"Unexpected balance: {investment.balance}"
  assert investment.cash == 0.0, f"Unexpected cash: {investment.cash}"
  assert investment.invested == 2000.0, f"Unexpected invested: {investment.invested}"

  investment.deposit(500.0)
  assert investment.cash == 500.0 and investment.balance == 2500.0
  investment.buy("stocks", 500.0)
  assert investment.portfolio["stocks"] == 1500.0 and investment.cash == 0.0
  assert investment.balance == 2500.0, "buy must not change total balance"
  investment.sell("bonds", 200.0)
  assert investment.portfolio["bonds"] == 300.0 and investment.cash == 200.0
  investment.withdraw(200.0)
  assert investment.balance == 2300.0, f"Unexpected balance: {investment.balance}"
  assert investment.cash == 0.0, f"Unexpected cash: {investment.cash}"
  info = investment.get_account_info()
  assert info["cash"] == 0.0 and info["portfolio"]["stocks"] == 1500.0
  assert "Cash: 0.00 USD" in str(investment)

  rates = {"stocks": 0.10, "bonds": 0.04, "etf": 0.07}
  projected = investment.project_yearly_growth(rates)
  assert (
      projected == 197.0
  ), f"Unexpected projected growth: {projected}"
  _info(
      f"Balance: {investment.balance} (cash {investment.cash}, "
      f"invested {investment.invested}), projected yearly growth: {projected}"
  )

  _section("InvestmentAccount cash vs assets")
  _assert_raises(
      InsufficientFundsError,
      lambda: investment.withdraw(1.0),
      "investment withdraw with zero cash (assets are not withdrawable)",
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: investment.buy("etf", 1.0),
      "investment buy with zero cash",
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: investment.sell("bonds", 1000.0),
      "investment sell more than asset position",
  )
  with_cash = InvestmentAccount(
      owner=owner, portfolio={"stocks": 100.0}, cash=50.0
  )
  assert with_cash.balance == 150.0 and with_cash.available_funds == 50.0
  _info(f"[OK] Initial cash: balance={with_cash.balance}, "
        f"available_funds={with_cash.available_funds}")

  frozen_investment = InvestmentAccount(
      owner=owner, portfolio={"stocks": 100.0}, cash=50.0, status=Status.FROZEN
  )
  for action_name, fn in [
      ("buy", lambda: frozen_investment.buy("stocks", 10.0)),
      ("sell", lambda: frozen_investment.sell("stocks", 10.0)),
  ]:
    _assert_raises(AccountFrozenError, fn, f"frozen investment {action_name}")

  _section("InvestmentAccount invalid inputs")
  _assert_raises(
      InvalidOperationError,
      lambda: InvestmentAccount(owner=owner, portfolio={"crypto": 100.0}),
      "InvestmentAccount unsupported asset in portfolio",
  )
  for bad_cash in [-1.0, math.inf, math.nan, True, "100"]:
    _assert_raises(
        InvalidOperationError,
        lambda c=bad_cash: InvestmentAccount(owner=owner, cash=c),
        f"InvestmentAccount cash={bad_cash!r}",
    )
  trader = InvestmentAccount(owner=owner, portfolio={"stocks": 100.0}, cash=100.0)
  for bad_amt in [-10.0, 0.0, math.inf, -math.inf, math.nan, True]:
    for op_name, op in [
        ("deposit", lambda a: trader.deposit(a)),
        ("withdraw", lambda a: trader.withdraw(a)),
        ("buy", lambda a: trader.buy("stocks", a)),
        ("sell", lambda a: trader.sell("stocks", a)),
    ]:
      _assert_raises(
          InvalidOperationError,
          lambda a=bad_amt, op=op: op(a),
          f"InvestmentAccount {op_name} amount={bad_amt!r}",
      )
  for bad_asset in [None, "gold", 123]:
    _assert_raises(
        InvalidOperationError,
        lambda asset=bad_asset: trader.buy(asset, 10.0),
        f"InvestmentAccount buy asset_type={bad_asset!r}",
    )
    _assert_raises(
        InvalidOperationError,
        lambda asset=bad_asset: trader.sell(asset, 10.0),
        f"InvestmentAccount sell asset_type={bad_asset!r}",
    )
  for bad_rates in [
      "not_a_dict",
      {"gold": 0.1},
      {"stocks": math.inf},
      {"stocks": math.nan},
  ]:
    _assert_raises(
        InvalidOperationError,
        lambda gr=bad_rates: investment.project_yearly_growth(gr),
        f"InvestmentAccount invalid growth_rates={bad_rates!r}",
    )

  _section("Every account type supports deposit/withdraw (LSP)")
  for account in [
      BankAccount(owner=owner),
      SavingsAccount(owner=owner, balance=100.0, min_balance=100.0),
      PremiumAccount(owner=owner, fixed_fee=0.0),
      InvestmentAccount(owner=owner, portfolio={"etf": 300.0}),
  ]:
    before = account.balance
    account.deposit(100.0)
    account.withdraw(40.0)
    assert account.balance == round(before + 60.0, 2), (
        f"{type(account).__name__}: {before} -> {account.balance}"
    )
    _info(f"[OK] {type(account).__name__}: {before} +100 -40 = {account.balance}")

  _section("SavingsAccount status is checked before min_balance")
  frozen_savings = SavingsAccount(owner=owner, balance=100.0, status=Status.FROZEN)
  _assert_raises(
      AccountFrozenError,
      lambda: frozen_savings.withdraw(50.0),
      "frozen savings withdraw below min_balance",
  )
  closed_savings = SavingsAccount(owner=owner, balance=100.0, status=Status.CLOSED)
  _assert_raises(
      AccountClosedError,
      lambda: closed_savings.withdraw(50.0),
      "closed savings withdraw below min_balance",
  )

  run_bank_tests()
  run_bank_money_tests()
  run_transaction_tests()
  run_currency_tests()
  run_queue_tests()
  run_processor_tests()
  run_ten_transactions_scenario()
  run_history_and_totals_tests()

  # Imported here: tests.test_audit_risk imports helpers from this module.
  from tests.test_audit_risk import run_audit_risk_tests
  from tests.test_reports import run_report_builder_tests

  run_audit_risk_tests()
  run_report_builder_tests()

  print(_colorize("\nAll checks passed!", "green", "bold"))


class _FakeClock:
  def __init__(self, current: datetime) -> None:
    self.current = current

  def __call__(self) -> datetime:
    return self.current


DAY_TIME = datetime(2026, 6, 15, 12, 0)
NIGHT_TIME = datetime(2026, 6, 15, 3, 0)


def _make_client(first_name: str, last_name: str, phone: str) -> Client:
  return Client(
      first_name=first_name,
      last_name=last_name,
      birth_date=date(1990, 1, 1),
      phone=phone,
  )


def run_bank_tests() -> None:
  clock = _FakeClock(DAY_TIME)
  # Risk rules are off here: these tests check other behaviour, and with a
  # frozen clock the rules would block them. Risk has its own tests.
  bank = Bank("Test Bank", clock=clock, risk_rules=())

  # ------------------------------------------------------------------
  # 4. Bank: clients
  # ------------------------------------------------------------------
  _section("Bank: creating several clients")
  alice = bank.add_client(_make_client("Alice", "Ivanova", "+79000000001"), "1234")
  boris = bank.add_client(_make_client("Boris", "Petrov", "+79000000002"), " 5678 ")
  clara = bank.add_client(_make_client("Clara", "Sidorova", "+79000000003"), "000000")
  assert bank.get_client(alice.client_id) is alice
  assert bank.get_client(boris.client_id) is boris
  assert bank.get_client(clara.client_id) is clara
  _info(f"Registered clients: {alice}, {boris}, {clara}")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.add_client(alice, "1234"),
      "add already registered client",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.add_client("not a client", "1234"),
      "add non-Client object",
  )
  for bad_pin in ["abcd", "12", "1234567", "12a4", "", 1234, None]:
    _assert_raises(
        InvalidOperationError,
        lambda p=bad_pin: bank.add_client(
            _make_client("Pin", "Tester", "+79000000099"), p
        ),
        f"add_client pin={bad_pin!r}",
    )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_client("missing"),
      "get unknown client",
  )

  # ------------------------------------------------------------------
  # 5. Bank: opening accounts
  # ------------------------------------------------------------------
  _section("Bank: opening accounts")
  alice_savings = bank.open_account(
      SavingsAccount(owner=alice, balance=1000.0, currency=Currency.USD)
  )
  alice_rub = bank.open_account(
      BankAccount(owner=alice, balance=5000.0, currency=Currency.RUB)
  )
  boris_premium = bank.open_account(
      PremiumAccount(owner=boris, balance=2500.0, currency=Currency.USD)
  )
  boris_basic = bank.open_account(
      BankAccount(owner=boris, balance=300.0, currency=Currency.USD)
  )
  clara_basic = bank.open_account(
      BankAccount(owner=clara, balance=700.0, currency=Currency.USD)
  )
  clara_investment = bank.open_account(
      InvestmentAccount(
          owner=clara,
          portfolio={"stocks": 150.0, "etf": 50.0},
          currency=Currency.USD,
      )
  )
  assert alice.account_ids == (alice_savings.account_id, alice_rub.account_id)
  assert boris.account_ids == (boris_premium.account_id, boris_basic.account_id)
  assert clara.account_ids == (clara_basic.account_id, clara_investment.account_id)
  assert bank.get_account(alice_savings.account_id) is alice_savings
  _info(f"Opened accounts: alice={len(alice.account_ids)}, "
        f"boris={len(boris.account_ids)}, clara={len(clara.account_ids)}")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.open_account(alice_savings),
      "open already opened account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.open_account("not an account"),
      "open non-BankAccount object",
  )
  stranger = _make_client("Stranger", "Unknown", "+79000000077")
  _assert_raises(
      InvalidOperationError,
      lambda: bank.open_account(BankAccount(owner=stranger)),
      "open account for unregistered client",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_account("missing"),
      "get unknown account",
  )

  # ------------------------------------------------------------------
  # 6. Bank: login attempts
  # ------------------------------------------------------------------
  _section("Bank: login attempts")
  assert bank.authenticate_client(alice.client_id, "1234") is alice
  assert bank.authenticate_client(boris.client_id, "5678") is boris
  _info("Correct PINs accepted for Alice and Boris")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.authenticate_client(alice.client_id, "9999"),
      "Alice wrong PIN (1/3)",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.authenticate_client(alice.client_id, "abc"),
      "Alice malformed PIN counts as failed (2/3)",
  )
  assert bank.authenticate_client(alice.client_id, "1234") is alice
  assert alice.status == ClientStatus.ACTIVE
  _info("Successful login resets Alice's failed attempts counter")

  for attempt in range(1, Bank.MAX_FAILED_ATTEMPTS + 1):
    _assert_raises(
        InvalidOperationError,
        lambda: bank.authenticate_client(clara.client_id, "1111"),
        f"Clara wrong PIN ({attempt}/{Bank.MAX_FAILED_ATTEMPTS})",
    )
  assert clara.status == ClientStatus.BLOCKED
  _info(f"Clara is blocked: {clara}")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.authenticate_client(clara.client_id, "000000"),
      "blocked Clara with correct PIN",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.open_account(BankAccount(owner=clara)),
      "open account for blocked client",
  )

  events = bank.suspicious_events
  assert len(events) == 1, f"Expected 1 suspicious event, got {len(events)}"
  assert events[0].action == "authenticate_client"
  assert events[0].client_id == clara.client_id
  assert events[0].timestamp == DAY_TIME
  _info(f"Suspicious event logged: {events[0]}")

  events.clear()
  assert len(bank.suspicious_events) == 1, "suspicious_events must return a copy"

  # ------------------------------------------------------------------
  # 7. Bank: freezing accounts
  # ------------------------------------------------------------------
  _section("Bank: freezing and unfreezing accounts")
  bank.freeze_account(boris_premium.account_id)
  assert boris_premium.status == Status.FROZEN
  _assert_raises(
      AccountFrozenError,
      lambda: bank.withdraw(boris_premium.account_id, 100.0),
      "withdraw from frozen premium account",
  )
  _assert_raises(
      AccountFrozenError,
      lambda: bank.deposit(boris_premium.account_id, 100.0),
      "deposit to frozen premium account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.freeze_account(boris_premium.account_id),
      "freeze already frozen account",
  )

  bank.unfreeze_account(boris_premium.account_id)
  assert boris_premium.status == Status.ACTIVE
  bank.deposit(boris_premium.account_id, 100.0)
  _info(f"Unfrozen premium account balance: {boris_premium.balance}")
  _assert_raises(
      InvalidOperationError,
      lambda: bank.unfreeze_account(boris_premium.account_id),
      "unfreeze active account",
  )

  _section("Bank: closing accounts")
  bank.close_account(boris_basic.account_id)
  assert boris_basic.status == Status.CLOSED
  _assert_raises(
      InvalidOperationError,
      lambda: bank.close_account(boris_basic.account_id),
      "close already closed account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.freeze_account(boris_basic.account_id),
      "freeze closed account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.unfreeze_account(boris_basic.account_id),
      "unfreeze closed account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.freeze_account("missing"),
      "freeze unknown account",
  )

  # ------------------------------------------------------------------
  # 8. Bank: night restriction window
  # ------------------------------------------------------------------
  _section("Bank: operations are prohibited between 00:00 and 05:00")
  clock.current = NIGHT_TIME
  night_account = BankAccount(owner=alice, balance=10.0)
  _assert_raises(
      InvalidOperationError,
      lambda: bank.open_account(night_account),
      "open account at night",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.freeze_account(alice_savings.account_id),
      "freeze account at night",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.unfreeze_account(alice_savings.account_id),
      "unfreeze account at night",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.close_account(alice_savings.account_id),
      "close account at night",
  )
  assert night_account.account_id not in alice.account_ids
  assert alice_savings.status == Status.ACTIVE

  night_events = bank.suspicious_events[1:]
  assert [e.action for e in night_events] == [
      "open_account",
      "freeze_account",
      "unfreeze_account",
      "close_account",
  ], f"Unexpected night events: {night_events}"
  assert all(e.timestamp == NIGHT_TIME for e in night_events)
  assert night_events[0].client_id == alice.client_id
  assert night_events[0].account_id == night_account.account_id
  _info(f"Night attempts logged as suspicious: {len(night_events)}")

  for boundary, allowed in [
      (datetime(2026, 6, 15, 0, 0), False),
      (datetime(2026, 6, 15, 4, 59), False),
      (datetime(2026, 6, 15, 5, 0), True),
      (datetime(2026, 6, 14, 23, 59), True),
  ]:
    assert bank._is_night_window(boundary) is not allowed, f"boundary {boundary}"
  _info("Night window boundaries: 00:00-04:59 restricted, 05:00 and 23:59 allowed")

  # ------------------------------------------------------------------
  # 9. Bank: search & analytics (allowed at any time)
  # ------------------------------------------------------------------
  _section("Bank: search and analytics work at night")
  alice_accounts = bank.search_accounts(alice.client_id, None, None)
  assert alice_accounts == [alice_savings, alice_rub]
  assert bank.search_accounts(None, "savings", None) == [alice_savings]
  assert bank.search_accounts(None, PremiumAccount, "active") == [boris_premium]
  assert bank.search_accounts(boris.client_id, None, Status.CLOSED) == [boris_basic]
  _assert_raises(
      InvalidOperationError,
      lambda: bank.search_accounts(None, "unknown", None),
      "search with unknown account type",
  )

  _section("Bank: search supports every account type")
  all_accounts = [
      alice_savings,
      alice_rub,
      boris_premium,
      boris_basic,
      clara_basic,
      clara_investment,
  ]
  for account_type, expected in [
      ("bank", all_accounts),
      ("BankAccount", all_accounts),
      (BankAccount, all_accounts),
      ("savings", [alice_savings]),
      ("SavingsAccount", [alice_savings]),
      ("premium", [boris_premium]),
      (" PremiumAccount ", [boris_premium]),
      ("investment", [clara_investment]),
      ("investmentaccount", [clara_investment]),
      (InvestmentAccount, [clara_investment]),
  ]:
    found = bank.search_accounts(None, account_type, None)
    assert found == expected, f"search by {account_type!r}: {found}"
    _info(f"[OK] search by {account_type!r}: {len(found)} account(s)")
  for account_cls in (BankAccount, SavingsAccount, PremiumAccount, InvestmentAccount):
    full_name = account_cls.__name__.lower()
    assert Bank.ACCOUNT_TYPE_MAP[full_name] is account_cls
    assert Bank.ACCOUNT_TYPE_MAP[full_name.removesuffix("account")] is account_cls

  totals = bank.get_total_balance()
  expected_usd = round(
      alice_savings.balance
      + boris_premium.balance
      + clara_basic.balance
      + clara_investment.balance,
      2,
  )
  assert totals == {Currency.USD: expected_usd, Currency.RUB: 5000.0}, totals
  _info(f"Total balance (closed accounts excluded): {totals}")

  ranking = bank.get_clients_ranking()
  assert [client for client, _ in ranking] == [boris, alice, clara]
  assert ranking[0][1] == boris_premium.balance
  _info("USD ranking: " + ", ".join(f"{c.full_name}={v}" for c, v in ranking))

  rub_top = bank.get_clients_ranking("rub", limit=1)
  assert rub_top == [(alice, 5000.0)]
  for bad_limit in [0, -1, 1.5, True]:
    _assert_raises(
        InvalidOperationError,
        lambda lim=bad_limit: bank.get_clients_ranking(limit=lim),
        f"get_clients_ranking limit={bad_limit!r}",
    )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_clients_ranking("GBP"),
      "get_clients_ranking unsupported currency",
  )

  # ------------------------------------------------------------------
  # 10. Bank: buying and selling assets
  # ------------------------------------------------------------------
  _section("Bank: buy_asset / sell_asset")
  clock.current = DAY_TIME
  alice_investment = bank.open_account(
      InvestmentAccount(owner=alice, portfolio={"bonds": 100.0}, cash=300.0)
  )
  bank.buy_asset(alice_investment.account_id, "stocks", 200.0)
  assert alice_investment.portfolio["stocks"] == 200.0
  assert alice_investment.cash == 100.0
  bank.sell_asset(alice_investment.account_id, "bonds", 50.0)
  assert alice_investment.portfolio["bonds"] == 50.0
  assert alice_investment.cash == 150.0
  assert alice_investment.balance == 400.0, alice_investment.balance
  _info(f"After buy 200 stocks and sell 50 bonds: cash={alice_investment.cash}, "
        f"portfolio={alice_investment.portfolio}")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.buy_asset(alice_savings.account_id, "stocks", 10.0),
      "buy_asset on non-investment account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.buy_asset(clara_investment.account_id, "stocks", 10.0),
      "buy_asset for blocked client",
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: bank.buy_asset(alice_investment.account_id, "etf", 1000.0),
      "buy_asset with insufficient cash",
  )
  _assert_raises(
      InsufficientFundsError,
      lambda: bank.sell_asset(alice_investment.account_id, "bonds", 1000.0),
      "sell_asset more than position",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.sell_asset("missing", "bonds", 10.0),
      "sell_asset on unknown account",
  )

  bank.freeze_account(alice_investment.account_id)
  _assert_raises(
      AccountFrozenError,
      lambda: bank.buy_asset(alice_investment.account_id, "stocks", 10.0),
      "buy_asset on frozen account",
  )
  bank.unfreeze_account(alice_investment.account_id)

  _section("Bank: buy_asset / sell_asset are prohibited at night")
  clock.current = NIGHT_TIME
  events_before = len(bank.suspicious_events)
  portfolio_before = dict(alice_investment.portfolio)
  _assert_raises(
      InvalidOperationError,
      lambda: bank.buy_asset(alice_investment.account_id, "stocks", 10.0),
      "buy_asset at night",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.sell_asset(alice_investment.account_id, "bonds", 10.0),
      "sell_asset at night",
  )
  assert alice_investment.portfolio == portfolio_before
  assert alice_investment.cash == 150.0
  new_events = bank.suspicious_events[events_before:]
  assert [e.action for e in new_events] == ["buy_asset", "sell_asset"], new_events
  assert all(
      e.client_id == alice.client_id
      and e.account_id == alice_investment.account_id
      for e in new_events
  )
  _info(f"Night trades logged as suspicious: {len(new_events)}")



def _balances(*accounts: BankAccount) -> tuple[float, ...]:
  return tuple(account.balance for account in accounts)


def _assert_unchanged(
    expected_exc: type[BaseException],
    fn,
    label: str,
    *accounts: BankAccount,
) -> None:
  before = _balances(*accounts)
  _assert_raises(expected_exc, fn, label)
  after = _balances(*accounts)
  assert after == before, f"{label}: balances changed {before} -> {after}"


def run_bank_money_tests() -> None:
  clock = _FakeClock(DAY_TIME)
  # Risk rules are off here: these tests check other behaviour, and with a
  # frozen clock the rules would block them. Risk has its own tests.
  bank = Bank("Money Bank", clock=clock, risk_rules=())

  anna = bank.add_client(_make_client("Anna", "Orlova", "+79000000011"), "1111")
  boris = bank.add_client(_make_client("Boris", "Kuznetsov", "+79000000012"), "2222")
  carol = bank.add_client(_make_client("Carol", "Volkova", "+79000000013"), "3333")

  anna_basic = bank.open_account(BankAccount(owner=anna, balance=100.0))
  anna_premium = bank.open_account(
      PremiumAccount(owner=anna, balance=50.0, overdraft_limit=100.0, fixed_fee=1.5)
  )
  anna_savings = bank.open_account(
      SavingsAccount(owner=anna, balance=500.0, min_balance=100.0)
  )
  boris_basic = bank.open_account(BankAccount(owner=boris, balance=0.0))
  boris_rub = bank.open_account(
      BankAccount(owner=boris, balance=0.0, currency=Currency.RUB)
  )
  boris_investment = bank.open_account(
      InvestmentAccount(owner=boris, portfolio={"stocks": 500.0})
  )
  carol_basic = bank.open_account(BankAccount(owner=carol, balance=200.0))

  # ------------------------------------------------------------------
  # 11. Bank: deposit & withdraw
  # ------------------------------------------------------------------
  _section("Bank: deposit and withdraw")
  assert bank.deposit(anna_basic.account_id, 10.5) is anna_basic
  assert anna_basic.balance == 110.5, anna_basic.balance
  assert bank.withdraw(anna_basic.account_id, 0.5) is anna_basic
  assert anna_basic.balance == 110.0, anna_basic.balance
  _info(f"Deposit 10.5 and withdraw 0.5: balance={anna_basic.balance}")

  bank.withdraw(anna_premium.account_id, 10.0)
  assert anna_premium.balance == 38.5, "premium withdraw must charge fixed fee"
  bank.deposit(anna_premium.account_id, 11.5)
  assert anna_premium.balance == 50.0, anna_premium.balance
  _info("Bank.withdraw on premium account charges fixed fee 1.5")

  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.withdraw(anna_savings.account_id, 450.0),
      "bank withdraw below savings min_balance",
      anna_savings,
  )
  for bad_amount in [0, -5.0, math.nan, "10", True]:
    _assert_unchanged(
        InvalidOperationError,
        lambda a=bad_amount: bank.deposit(anna_basic.account_id, a),
        f"bank deposit amount={bad_amount!r}",
        anna_basic,
    )
    _assert_unchanged(
        InvalidOperationError,
        lambda a=bad_amount: bank.withdraw(anna_basic.account_id, a),
        f"bank withdraw amount={bad_amount!r}",
        anna_basic,
    )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.deposit("missing", 10.0),
      "bank deposit to unknown account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.withdraw("missing", 10.0),
      "bank withdraw from unknown account",
  )

  # ------------------------------------------------------------------
  # 12. Bank: transfer
  # ------------------------------------------------------------------
  _section("Bank: successful transfers")
  total_before = anna_basic.balance + boris_basic.balance
  result = bank.transfer(anna_basic.account_id, boris_basic.account_id, 30.0)
  assert result == (anna_basic, boris_basic)
  assert _balances(anna_basic, boris_basic) == (80.0, 30.0)
  assert anna_basic.balance + boris_basic.balance == total_before
  _info(f"Transfer 30: sender={anna_basic.balance}, receiver={boris_basic.balance}, "
        "total preserved")

  bank.transfer(anna_premium.account_id, boris_basic.account_id, 100.0)
  assert anna_premium.balance == -51.5, anna_premium.balance
  assert boris_basic.balance == 130.0, boris_basic.balance
  _info(f"Premium transfer 100 into overdraft (+fee 1.5): "
        f"sender={anna_premium.balance}, receiver={boris_basic.balance}")

  bank.transfer(anna_basic.account_id, boris_rub.account_id, 10.0)
  assert _balances(anna_basic, boris_rub) == (70.0, 775.0)
  bank.transfer(boris_rub.account_id, anna_basic.account_id, 775.0)
  assert _balances(anna_basic, boris_rub) == (80.0, 0.0)
  _info("Cross-currency transfer: amount in sender currency, receiver gets it "
        "converted (10 USD -> 775 RUB and back)")

  _section("Bank: failed transfers leave both balances unchanged")
  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.transfer(anna_basic.account_id, boris_basic.account_id, 1000.0),
      "transfer more than available funds",
      anna_basic, boris_basic,
  )
  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.transfer(anna_premium.account_id, boris_basic.account_id, 50.0),
      "premium transfer beyond overdraft_limit",
      anna_premium, boris_basic,
  )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer(anna_basic.account_id, anna_basic.account_id, 10.0),
      "transfer to the same account",
      anna_basic,
  )
  for bad_amount in [0, -5.0, math.inf, "10"]:
    _assert_unchanged(
        InvalidOperationError,
        lambda a=bad_amount: bank.transfer(
            anna_basic.account_id, boris_basic.account_id, a
        ),
        f"transfer amount={bad_amount!r}",
        anna_basic, boris_basic,
    )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer(anna_basic.account_id, "missing", 10.0),
      "transfer to unknown account",
      anna_basic,
  )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer("missing", boris_basic.account_id, 10.0),
      "transfer from unknown account",
      boris_basic,
  )

  _section("Bank: frozen and closed accounts")
  bank.freeze_account(boris_basic.account_id)
  _assert_unchanged(
      AccountFrozenError,
      lambda: bank.transfer(anna_basic.account_id, boris_basic.account_id, 10.0),
      "transfer to frozen account",
      anna_basic, boris_basic,
  )
  _assert_unchanged(
      AccountFrozenError,
      lambda: bank.transfer(boris_basic.account_id, anna_basic.account_id, 10.0),
      "transfer from frozen account",
      anna_basic, boris_basic,
  )
  _assert_unchanged(
      AccountFrozenError,
      lambda: bank.deposit(boris_basic.account_id, 10.0),
      "bank deposit to frozen account",
      boris_basic,
  )
  _assert_unchanged(
      AccountFrozenError,
      lambda: bank.withdraw(boris_basic.account_id, 10.0),
      "bank withdraw from frozen account",
      boris_basic,
  )
  bank.unfreeze_account(boris_basic.account_id)

  boris_closed = bank.open_account(BankAccount(owner=boris, balance=0.0))
  bank.close_account(boris_closed.account_id)
  _assert_unchanged(
      AccountClosedError,
      lambda: bank.transfer(anna_basic.account_id, boris_closed.account_id, 10.0),
      "transfer to closed account",
      anna_basic, boris_closed,
  )

  _section("Bank: transfers with InvestmentAccount use cash")
  bank.transfer(anna_basic.account_id, boris_investment.account_id, 20.0)
  assert boris_investment.cash == 20.0, boris_investment.cash
  assert boris_investment.balance == 520.0, boris_investment.balance
  bank.transfer(boris_investment.account_id, boris_basic.account_id, 10.0)
  assert boris_investment.cash == 10.0, boris_investment.cash
  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.transfer(
          boris_investment.account_id, boris_basic.account_id, 50.0
      ),
      "transfer from investment more than cash (assets are not transferable)",
      boris_investment, boris_basic,
  )
  bank.withdraw(boris_investment.account_id, 10.0)
  assert boris_investment.cash == 0.0
  assert boris_investment.portfolio["stocks"] == 500.0
  _info(f"Investment cash after transfers and withdraw: {boris_investment.cash}, "
        f"stocks untouched: {boris_investment.portfolio['stocks']}")

  _section("Bank: money operations for blocked client")
  for _ in range(Bank.MAX_FAILED_ATTEMPTS):
    try:
      bank.authenticate_client(carol.client_id, "0000")
    except InvalidOperationError:
      pass
  assert carol.status == ClientStatus.BLOCKED
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.deposit(carol_basic.account_id, 10.0),
      "deposit to blocked client's account",
      carol_basic,
  )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.withdraw(carol_basic.account_id, 10.0),
      "withdraw from blocked client's account",
      carol_basic,
  )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer(anna_basic.account_id, carol_basic.account_id, 10.0),
      "transfer to blocked client",
      anna_basic, carol_basic,
  )
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer(carol_basic.account_id, anna_basic.account_id, 10.0),
      "transfer from blocked client",
      anna_basic, carol_basic,
  )

  # ------------------------------------------------------------------
  # 13. Bank: money operations at night go through risk analysis
  # ------------------------------------------------------------------
  run_night_money_ban_tests()



def _transaction_state(tx: Transaction) -> tuple:
  return (tx.status, tx.fee, tx.failure_reason, tx.processed_at)


def run_transaction_tests() -> None:
  clock = _FakeClock(DAY_TIME)

  # ------------------------------------------------------------------
  # 14. Transaction: creation
  # ------------------------------------------------------------------
  _section("Transaction: creation for every type")
  deposit = Transaction("deposit", 100, "usd", to_account_id=" acc-2 ", clock=clock)
  withdrawal = Transaction(
      TransactionType.WITHDRAWAL, 50.5, Currency.EUR, from_account_id="acc-1",
      clock=clock,
  )
  transfer = Transaction("transfer", 30, "USD", "acc-1", "acc-2", clock=clock)
  external = Transaction(
      "external_transfer", 20, "USD", "acc-1", "EXT-DE-001", clock=clock
  )
  for tx, expected_type, expected_from, expected_to in [
      (deposit, TransactionType.DEPOSIT, None, "acc-2"),
      (withdrawal, TransactionType.WITHDRAWAL, "acc-1", None),
      (transfer, TransactionType.TRANSFER, "acc-1", "acc-2"),
      (external, TransactionType.EXTERNAL_TRANSFER, "acc-1", "EXT-DE-001"),
  ]:
    assert tx.transaction_type == expected_type
    assert (tx.from_account_id, tx.to_account_id) == (expected_from, expected_to)
    assert tx.status == TransactionStatus.PENDING
    assert tx.fee == 0.0
    assert tx.failure_reason is None and tx.processed_at is None
    assert tx.created_at == DAY_TIME
    assert len(tx.transaction_id) == 32
    _info(f"[OK] {tx}")
  assert deposit.amount == 100.0 and deposit.currency == Currency.USD
  assert withdrawal.amount == 50.5 and withdrawal.currency == Currency.EUR
  assert len({tx.transaction_id for tx in (deposit, withdrawal, transfer, external)}) == 4

  custom = Transaction(
      "deposit", 10, "USD", to_account_id="acc-2", transaction_id="  tx-001 "
  )
  assert custom.transaction_id == "tx-001"
  _info("[OK] Custom transaction_id is normalized")
  for bad_id in ["", "   ", 123]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_id: Transaction(
            "deposit", 10, "USD", to_account_id="acc-2", transaction_id=v
        ),
        f"Transaction transaction_id={bad_id!r}",
    )
  _assert_raises(
      TypeError,
      lambda: Transaction("deposit", 10, "USD", None, "acc-2", clock, "tx-1"),
      "Transaction clock/transaction_id are keyword-only",
  )

  _section("Transaction: invalid type, amount and currency")
  for bad_type in ["refund", "", 1, None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_type: Transaction(v, 10, "USD", to_account_id="acc-2"),
        f"Transaction transaction_type={bad_type!r}",
    )
  for bad_amount in [0, -10, math.inf, math.nan, True, "10"]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_amount: Transaction("deposit", v, "USD", to_account_id="acc-2"),
        f"Transaction amount={bad_amount!r}",
    )
  for bad_currency in ["GBP", "", None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_currency: Transaction("deposit", 10, v, to_account_id="acc-2"),
        f"Transaction currency={bad_currency!r}",
    )

  _section("Transaction: parties depend on type")
  assert set(Transaction._REQUIRED_PARTIES) == set(TransactionType), (
      "every TransactionType must have a parties rule"
  )
  for transaction_type, from_id, to_id, label in [
      ("deposit", None, None, "deposit without receiver"),
      ("deposit", "acc-1", "acc-2", "deposit with sender"),
      ("withdrawal", None, None, "withdrawal without sender"),
      ("withdrawal", "acc-1", "acc-2", "withdrawal with receiver"),
      ("transfer", "acc-1", None, "transfer without receiver"),
      ("transfer", None, "acc-2", "transfer without sender"),
      ("external_transfer", "acc-1", None, "external transfer without receiver"),
      ("transfer", "acc-1", "acc-1", "transfer to the same account"),
      ("transfer", "acc-1", " acc-1 ", "transfer to the same account after strip"),
      ("transfer", "", "acc-2", "transfer with empty sender"),
      ("transfer", "acc-1", "   ", "transfer with blank receiver"),
      ("transfer", 1, "acc-2", "transfer with non-str sender"),
  ]:
    _assert_raises(
        InvalidOperationError,
        lambda t=transaction_type, f=from_id, r=to_id: Transaction(t, 10, "USD", f, r),
        label,
    )

  _section("Transaction: fields are read-only")
  for attr, value in [
      ("status", TransactionStatus.COMPLETED),
      ("amount", 1.0),
      ("fee", 1.0),
      ("transaction_id", "hacked"),
      ("to_account_id", "acc-9"),
  ]:
    _assert_raises(
        AttributeError,
        lambda a=attr, v=value: setattr(deposit, a, v),
        f"set Transaction.{attr}",
    )

  # ------------------------------------------------------------------
  # 15. Transaction: status transitions
  # ------------------------------------------------------------------
  _section("Transaction: allowed transitions")
  # _complete/_fail are protected: only the processor calls them in the code.
  # These unit tests check the state machine itself, so they call them directly.
  processed_time = datetime(2026, 6, 15, 12, 5)
  clock.current = processed_time

  transfer._complete(fee=1.5)
  assert transfer.status == TransactionStatus.COMPLETED
  assert transfer.fee == 1.5 and transfer.failure_reason is None
  assert transfer.processed_at == processed_time
  assert transfer.created_at == DAY_TIME
  _info(f"[OK] complete: {transfer}")

  deposit._complete()
  assert deposit.status == TransactionStatus.COMPLETED and deposit.fee == 0.0
  _info(f"[OK] complete without fee: {deposit}")

  withdrawal._fail("  Insufficient funds ")
  assert withdrawal.status == TransactionStatus.REJECTED
  assert withdrawal.failure_reason == "Insufficient funds"
  assert withdrawal.processed_at == processed_time and withdrawal.fee == 0.0
  _info(f"[OK] fail: {withdrawal}")

  external.cancel()
  assert external.status == TransactionStatus.CANCELLED
  assert external.processed_at == processed_time and external.failure_reason is None
  _info(f"[OK] cancel: {external}")

  _section("Transaction: invalid arguments do not change state")
  pending = Transaction("withdrawal", 10, "USD", "acc-1", clock=clock)
  for bad_fee in [-1.0, math.inf, math.nan, True, "1"]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_fee: pending._complete(fee=v),
        f"complete fee={bad_fee!r}",
    )
  for bad_reason in ["", "   ", None, 42]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_reason: pending._fail(v),
        f"fail reason={bad_reason!r}",
    )
  assert _transaction_state(pending) == (TransactionStatus.PENDING, 0.0, None, None)
  _info("[OK] Transaction is still PENDING after invalid complete/fail")

  _section("Transaction: forbidden transitions from final statuses")
  for final_tx in (transfer, withdrawal, external):
    before = _transaction_state(final_tx)
    for action_name, action in [
        ("complete", lambda tx=final_tx: tx._complete(fee=2.0)),
        ("fail", lambda tx=final_tx: tx._fail("late failure")),
        ("cancel", lambda tx=final_tx: tx.cancel()),
    ]:
      _assert_raises(
          InvalidOperationError,
          action,
          f"{action_name} {final_tx.status.value} transaction",
      )
    assert _transaction_state(final_tx) == before, (
        f"{final_tx.status.value} transaction changed: {before} -> "
        f"{_transaction_state(final_tx)}"
    )



SIMPLE_RATES = {
    Currency.USD: 1.0,
    Currency.EUR: 2.0,
    Currency.RUB: 100.0,
    Currency.KZT: 500.0,
    Currency.CNY: 10.0,
}


def run_currency_tests() -> None:
  # ------------------------------------------------------------------
  # 16. CurrencyConverter: conversion
  # ------------------------------------------------------------------
  _section("CurrencyConverter: default rates")
  default = CurrencyConverter()
  assert default.base_currency == Currency.USD
  assert default.rates == dict(DEFAULT_RATES)
  assert default.convert(100, Currency.USD, Currency.RUB) == 7750.0
  assert default.convert(1, "RUB", "USD") == 0.01, "rounded to cents"
  _info(f"[OK] 100 USD = {default.convert(100, 'USD', 'RUB')} RUB, "
        f"100 USD = {default.convert(100, 'USD', 'EUR')} EUR")

  _section("CurrencyConverter: conversion through base currency")
  converter = CurrencyConverter(SIMPLE_RATES)
  for amount, from_cur, to_cur, expected in [
      (10, Currency.USD, Currency.EUR, 20.0),
      (20, Currency.EUR, Currency.USD, 10.0),
      (50, Currency.EUR, Currency.RUB, 2500.0),
      (1000, Currency.RUB, Currency.KZT, 5000.0),
      (25.5, Currency.CNY, Currency.USD, 2.55),
      (123.45, Currency.RUB, Currency.RUB, 123.45),
      (0, Currency.USD, Currency.RUB, 0.0),
  ]:
    result = converter.convert(amount, from_cur, to_cur)
    assert result == expected, (
        f"{amount} {from_cur.value} -> {to_cur.value}: expected {expected}, got {result}"
    )
    _info(f"[OK] {amount} {from_cur.value} = {result} {to_cur.value}")

  assert converter.convert(10, "usd", " eur ") == 20.0
  _info("[OK] String currency codes are accepted")

  _section("CurrencyConverter: get_rate is consistent")
  assert converter.get_rate("USD", "RUB") == 100.0
  assert converter.get_rate("RUB", "USD") == 0.01
  assert converter.get_rate("EUR", "KZT") == 250.0
  for from_cur in Currency:
    assert default.get_rate(from_cur, from_cur) == 1.0
    for to_cur in Currency:
      product = default.get_rate(from_cur, to_cur) * default.get_rate(to_cur, from_cur)
      assert math.isclose(product, 1.0), f"{from_cur.value}<->{to_cur.value}: {product}"
  _info("[OK] rate(A->B) * rate(B->A) == 1 for every pair, rate(A->A) == 1")

  round_trip = default.convert(default.convert(100, "USD", "RUB"), "RUB", "USD")
  assert abs(round_trip - 100) <= 0.01, round_trip
  _info(f"[OK] Round trip 100 USD -> RUB -> USD = {round_trip}")

  other_base = CurrencyConverter(
      {"EUR": 1, "USD": 0.5, "RUB": 50, "KZT": 250, "CNY": 5}, base_currency="EUR"
  )
  assert other_base.base_currency == Currency.EUR
  assert other_base.convert(10, "USD", "EUR") == 20.0
  _info("[OK] Non-USD base currency works")

  # ------------------------------------------------------------------
  # 17. CurrencyConverter: validation and immutability
  # ------------------------------------------------------------------
  _section("CurrencyConverter: invalid convert arguments")
  for bad_amount in [-1.0, math.inf, math.nan, True, "10", None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_amount: converter.convert(v, "USD", "EUR"),
        f"convert amount={bad_amount!r}",
    )
  for bad_currency in ["GBP", "", None, 1]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_currency: converter.convert(10, v, "USD"),
        f"convert from_currency={bad_currency!r}",
    )
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_currency: converter.get_rate("USD", v),
        f"get_rate to_currency={bad_currency!r}",
    )

  _section("CurrencyConverter: invalid rates")
  for bad_rates in [[1, 2], "USD=1", None]:
    _assert_raises(
        InvalidOperationError,
        lambda r=bad_rates: CurrencyConverter(r),
        f"rates={bad_rates!r}",
    )
  _assert_raises(
      InvalidOperationError,
      lambda: CurrencyConverter({"USD": 1.0, "RUB": 77.5, "EUR": 0.86}),
      "rates missing KZT and CNY",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: CurrencyConverter({**SIMPLE_RATES, "GBP": 0.8}),
      "rates with unsupported currency",
  )
  for bad_rate in [0, -1.0, math.inf, math.nan, True, "77.5"]:
    _assert_raises(
        InvalidOperationError,
        lambda r=bad_rate: CurrencyConverter({**SIMPLE_RATES, Currency.RUB: r}),
        f"RUB rate={bad_rate!r}",
    )
  _assert_raises(
      InvalidOperationError,
      lambda: CurrencyConverter({**SIMPLE_RATES, Currency.USD: 2.0}),
      "base currency USD with rate 2.0",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: CurrencyConverter(SIMPLE_RATES, base_currency="RUB"),
      "base currency RUB with rate 100.0",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: CurrencyConverter(SIMPLE_RATES, base_currency="GBP"),
      "unsupported base currency",
  )

  _section("CurrencyConverter: rates cannot be changed from outside")
  # DEFAULT_RATES is a read-only Mapping; cast to Any so the type checker lets
  # the test attempt the forbidden write and check that it fails at runtime.
  _assert_raises(
      TypeError,
      lambda: operator.setitem(cast(Any, DEFAULT_RATES), Currency.RUB, 1000.0),
      "modify DEFAULT_RATES",
  )
  assert DEFAULT_RATES[Currency.RUB] == 77.5

  source = dict(SIMPLE_RATES)
  isolated = CurrencyConverter(source)
  source[Currency.RUB] = 1.0
  assert isolated.get_rate("USD", "RUB") == 100.0, "converter must copy input rates"

  exposed = isolated.rates
  exposed[Currency.RUB] = 1.0
  assert isolated.get_rate("USD", "RUB") == 100.0, "rates property must return a copy"

  _assert_raises(
      AttributeError,
      lambda: setattr(isolated, "base_currency", Currency.EUR),
      "set CurrencyConverter.base_currency",
  )
  _info("[OK] Input dict and rates property are copies; base_currency is read-only")


def _queued_tx(clock: _FakeClock, amount: float = 10) -> Transaction:
  return Transaction("deposit", amount, "USD", to_account_id="acc-1", clock=clock)


def _drain(queue: TransactionQueue, now: datetime | None = None) -> list[Transaction]:
  ready = []
  while (tx := queue.pop_ready(now)) is not None:
    ready.append(tx)
  return ready


def run_queue_tests() -> None:
  clock = _FakeClock(DAY_TIME)

  _section("TransactionQueue: empty queue")
  queue = TransactionQueue(clock=clock)
  assert queue.pop_ready() is None
  assert queue.pop_ready(DAY_TIME + timedelta(days=365)) is None
  _info("[OK] pop_ready on empty queue returns None")

  _section("TransactionQueue: higher priority goes first")
  queue = TransactionQueue(clock=clock)
  low, medium, high = _queued_tx(clock, 1), _queued_tx(clock, 2), _queued_tx(clock, 3)
  queue.add(low, TransactionPriority.LOW)
  queue.add(medium)
  queue.add(high, "high")
  assert _drain(queue) == [high, medium, low]
  _info("[OK] HIGH -> MEDIUM (default) -> LOW; priority accepts str")

  _section("TransactionQueue: FIFO within the same priority and time")
  queue = TransactionQueue(clock=clock)
  same = [_queued_tx(clock, amount) for amount in (1, 2, 3, 4)]
  for tx in same:
    queue.add(tx, "MEDIUM", DAY_TIME)
  assert _drain(queue) == same
  _info("[OK] Equal (priority, scheduled_at) keep insertion order")

  _section("TransactionQueue: earlier scheduled_at goes first within a priority")
  queue = TransactionQueue(clock=clock)
  later = _queued_tx(clock, 1)
  earlier = _queued_tx(clock, 2)
  queue.add(later, "LOW", DAY_TIME - timedelta(minutes=1))
  queue.add(earlier, "LOW", DAY_TIME - timedelta(hours=1))
  assert _drain(queue) == [earlier, later]
  _info("[OK] Within one priority the earliest scheduled transaction is popped first")

  _section("TransactionQueue: delayed transactions")
  queue = TransactionQueue(clock=clock)
  delayed_high = _queued_tx(clock, 1)
  ready_low = _queued_tx(clock, 2)
  run_at = DAY_TIME + timedelta(hours=2)
  queue.add(delayed_high, "HIGH", run_at)
  queue.add(ready_low, "LOW")
  assert queue.pop_ready() is ready_low, "ready LOW must not wait for delayed HIGH"
  assert queue.pop_ready() is None
  assert queue.pop_ready(run_at - timedelta(seconds=1)) is None
  _info("[OK] Delayed HIGH does not block ready LOW and waits for its time")

  assert queue.pop_ready(run_at) is delayed_high, "scheduled_at == now is ready"
  assert queue.pop_ready(run_at) is None
  _info("[OK] Transaction is ready exactly at scheduled_at")

  queue = TransactionQueue(clock=clock)
  delayed = _queued_tx(clock)
  queue.add(delayed, "MEDIUM", "2026-06-15T14:00")
  assert queue.pop_ready() is None
  clock.current = datetime(2026, 6, 15, 14, 0)
  assert queue.pop_ready() is delayed, "pop_ready() without now must use the clock"
  assert queue.pop_ready("2027-01-01T00:00") is None
  clock.current = DAY_TIME
  _info("[OK] scheduled_at/now accept ISO strings; default now comes from clock")

  past = _queued_tx(clock)
  queue.add(past, "LOW", DAY_TIME - timedelta(days=1))
  assert queue.pop_ready() is past
  _info("[OK] Transaction scheduled in the past is ready immediately")

  _section("TransactionQueue: popped transactions are untouched")
  assert all(
      tx.status == TransactionStatus.PENDING
      for tx in (low, medium, high, delayed_high, ready_low, delayed, past)
  ), "queue must not change the status of popped transactions"
  _info("[OK] Popped transactions stay PENDING for the processor")

  _section("TransactionQueue: cancel")
  queue = TransactionQueue(clock=clock)
  cancelled = _queued_tx(clock, 1)
  survivor = _queued_tx(clock, 2)
  queue.add(cancelled, "HIGH")
  queue.add(survivor, "LOW")
  queue.cancel(f"  {cancelled.transaction_id} ")
  assert cancelled.status == TransactionStatus.CANCELLED
  assert cancelled.processed_at == DAY_TIME
  assert _drain(queue) == [survivor], "cancelled entry must be skipped, not block the queue"
  _info("[OK] cancel() marks CANCELLED; pop_ready skips it and returns the next one")

  _assert_raises(
      InvalidOperationError,
      lambda: queue.cancel(cancelled.transaction_id),
      "cancel the same transaction twice",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: queue.cancel(survivor.transaction_id),
      "cancel already popped transaction",
  )
  for bad_id in ["unknown-id", "", "   ", None, 42]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_id: queue.cancel(v),
        f"cancel transaction_id={bad_id!r}",
    )

  queue = TransactionQueue(clock=clock)
  delayed_cancel = _queued_tx(clock)
  queue.add(delayed_cancel, "MEDIUM", DAY_TIME + timedelta(days=1))
  queue.cancel(delayed_cancel.transaction_id)
  assert queue.pop_ready(DAY_TIME + timedelta(days=2)) is None
  _info("[OK] Cancelled delayed transaction never becomes ready")

  _section("TransactionQueue: transaction finished outside the queue")
  queue = TransactionQueue(clock=clock)
  external = _queued_tx(clock, 1)
  next_tx = _queued_tx(clock, 2)
  queue.add(external, "HIGH")
  queue.add(next_tx, "HIGH")
  external.cancel()
  assert queue.pop_ready() is next_tx
  _info("[OK] Directly cancelled transaction is skipped")

  _assert_raises(
      InvalidOperationError,
      lambda: queue.cancel(external.transaction_id),
      "cancel transaction already dropped from the queue",
  )

  completed_outside = _queued_tx(clock)
  queue.add(completed_outside, "LOW")
  completed_outside._complete()
  _assert_raises(
      InvalidOperationError,
      lambda: queue.cancel(completed_outside.transaction_id),
      "cancel transaction completed outside the queue",
  )
  assert completed_outside.status == TransactionStatus.COMPLETED
  _assert_raises(
      InvalidOperationError,
      lambda: queue.cancel(completed_outside.transaction_id),
      "stale index entry is removed after failed cancel",
  )
  assert queue.pop_ready() is None
  _info("[OK] Finished transactions do not leak out of the queue")

  _section("TransactionQueue: add validation")
  queue = TransactionQueue(clock=clock)
  duplicate = _queued_tx(clock)
  queue.add(duplicate)
  _assert_raises(
      InvalidOperationError,
      lambda: queue.add(duplicate, "HIGH"),
      "add the same transaction twice",
  )
  assert _drain(queue) == [duplicate], "duplicate must not be queued twice"

  for final_action in ("complete", "fail", "cancel"):
    final_tx = _queued_tx(clock)
    if final_action == "complete":
      final_tx._complete()
    elif final_action == "fail":
      final_tx._fail("rejected")
    else:
      final_tx.cancel()
    _assert_raises(
        InvalidOperationError,
        lambda tx=final_tx: queue.add(tx),
        f"add {final_tx.status.value} transaction",
    )

  for bad_tx in [None, "tx-1", 42]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_tx: queue.add(v),
        f"add transaction={bad_tx!r}",
    )

  for bad_priority in ["URGENT", "", 2, None]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_priority: queue.add(_queued_tx(clock), v),
        f"add priority={bad_priority!r}",
    )

  for bad_time in [
      "not a date",
      "",
      "2026-06-15T12:00+03:00",
      datetime(2026, 6, 15, 12, 0).astimezone(),
      date(2026, 6, 15),
      1718452800,
  ]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_time: queue.add(_queued_tx(clock), "LOW", v),
        f"add scheduled_at={bad_time!r}",
    )
  assert queue.pop_ready(DAY_TIME + timedelta(days=365)) is None, (
      "rejected add() calls must not leave anything in the queue"
  )

  for bad_now in ["yesterday", "2026-06-15T12:00Z", date(2026, 6, 15)]:
    _assert_raises(
        InvalidOperationError,
        lambda v=bad_now: queue.pop_ready(v),
        f"pop_ready now={bad_now!r}",
    )

  _section("TransactionQueue: mixed scenario")
  queue = TransactionQueue(clock=clock)
  t1, t2, t3, t4, t5, t6 = (_queued_tx(clock, amount) for amount in range(1, 7))
  queue.add(t1, "LOW")
  queue.add(t2, "HIGH", DAY_TIME + timedelta(hours=1))
  queue.add(t3, "MEDIUM")
  queue.add(t4, "HIGH")
  queue.add(t5, "LOW", DAY_TIME + timedelta(hours=1))
  queue.add(t6, "MEDIUM")
  queue.cancel(t6.transaction_id)

  assert _drain(queue) == [t4, t3, t1]
  assert _drain(queue, DAY_TIME + timedelta(hours=1)) == [t2, t5]
  _info("[OK] Ready by priority now, delayed ones by priority later, cancelled skipped")


class _FlakyAccount(BankAccount):
  """Receiver whose deposit fails with TransientError the first `failures` times."""

  def __init__(self, *args, failures: int = 0, **kwargs) -> None:
    super().__init__(*args, **kwargs)
    self.failures_left = failures

  def _apply_deposit(self, amount: float) -> None:
    if self.failures_left > 0:
      self.failures_left -= 1
      raise TransientError("Receiver is temporarily unavailable.")
    super()._apply_deposit(amount)


def run_processor_tests() -> None:
  clock = _FakeClock(DAY_TIME)
  # Risk rules are off here: these tests check other behaviour, and with a
  # frozen clock the rules would block them. Risk has its own tests.
  bank = Bank("Processor Bank", clock=clock, risk_rules=())

  dana = bank.add_client(_make_client("Dana", "Smirnova", "+79000000021"), "4444")
  egor = bank.add_client(_make_client("Egor", "Popov", "+79000000022"), "5555")

  usd = bank.open_account(BankAccount(owner=dana, balance=1000.0))
  premium = bank.open_account(
      PremiumAccount(owner=dana, balance=100.0, overdraft_limit=0.0, fixed_fee=1.5)
  )
  rub = bank.open_account(BankAccount(owner=egor, balance=0.0, currency=Currency.RUB))
  kzt = bank.open_account(BankAccount(owner=egor, balance=100.0, currency=Currency.KZT))

  _section("Processor: failed Bank operations are logged")
  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.withdraw(usd.account_id, 5000.0),
      "bank withdraw more than balance",
      usd,
  )
  failure = bank.processing_failures[-1]
  assert isinstance(failure, ProcessingFailure)
  assert failure.error_type == "InsufficientFundsError"
  assert failure.attempt == 1 and failure.will_retry is False
  assert failure.timestamp == DAY_TIME and len(failure.transaction_id) == 32
  bank.processing_failures.clear()
  assert len(bank.processing_failures) == 1, "processing_failures must return a copy"
  _info(f"[OK] Logged: {failure.error_type}: {failure.message}")

  _section("Processor: cross-currency deposit via queue")
  deposit = bank.schedule(
      Transaction("deposit", 10, "USD", to_account_id=rub.account_id, clock=clock)
  )
  assert bank.process_scheduled() == [deposit]
  assert deposit.status == TransactionStatus.COMPLETED and deposit.fee == 0.0
  assert rub.balance == 775.0, rub.balance
  _info(f"[OK] {deposit} -> RUB balance {rub.balance}")

  _section("Processor: transfer is atomic")
  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.transfer(kzt.account_id, usd.account_id, 1.0),
      "transfer 1 KZT -> USD rounds to 0.0 after conversion",
      kzt, usd,
  )
  flaky = bank.open_account(_FlakyAccount(owner=egor, balance=0.0, failures=1))
  _assert_unchanged(
      TransientError,
      lambda: bank.transfer(usd.account_id, flaky.account_id, 10.0),
      "transfer when receiver deposit fails",
      usd, flaky,
  )
  flaky.failures_left = 1
  _assert_unchanged(
      TransientError,
      lambda: bank.transfer(premium.account_id, flaky.account_id, 10.0),
      "premium transfer when receiver deposit fails (fee is rolled back too)",
      premium, flaky,
  )
  assert bank.processing_failures[-1].will_retry is False, (
      "direct Bank calls are never retried"
  )
  _info("[OK] Sender is rolled back when the receiver side fails")

  _section("Processor: sender currency must match transaction currency")
  mismatched = bank.schedule(
      Transaction("withdrawal", 10, "RUB", from_account_id=usd.account_id, clock=clock)
  )
  balance_before = usd.balance
  assert bank.process_scheduled() == [mismatched]
  assert mismatched.status == TransactionStatus.REJECTED
  assert "does not match" in mismatched.failure_reason
  assert usd.balance == balance_before
  _info(f"[OK] {mismatched}")

  _section("Processor: withdrawal fee is recorded in the transaction")
  premium_withdrawal = bank.schedule(
      Transaction("withdrawal", 10, "USD", from_account_id=premium.account_id, clock=clock)
  )
  bank.process_scheduled()
  assert premium_withdrawal.fee == 1.5 and premium.balance == 88.5, premium.balance
  _info(f"[OK] {premium_withdrawal}")

  _section("Processor: external transfers")
  external = bank.external_transfer(usd.account_id, "EXT-DE-001", 100.0)
  assert external.status == TransactionStatus.COMPLETED
  assert external.fee == 5.0 and usd.balance == balance_before - 105.0, usd.balance
  _info(f"[OK] {external}")

  premium_external = bank.external_transfer(premium.account_id, "EXT-DE-001", 10.0)
  assert premium_external.fee == 6.5, "external fee 5.0 + premium fixed fee 1.5"
  assert premium.balance == 72.0, premium.balance
  _info(f"[OK] {premium_external}")

  rub_external = bank.external_transfer(rub.account_id, "EXT-KZ-002", 100.0)
  assert rub_external.fee == 387.5, "5 USD external fee converted to RUB"
  assert rub.balance == 287.5, rub.balance
  _info(f"[OK] {rub_external}")

  _assert_unchanged(
      InvalidOperationError,
      lambda: bank.external_transfer(usd.account_id, rub.account_id, 10.0),
      "external transfer to an account of this bank",
      usd, rub,
  )
  _assert_unchanged(
      InsufficientFundsError,
      lambda: bank.external_transfer(premium.account_id, "EXT-DE-001", 70.0),
      "external transfer where amount fits but amount + fees does not",
      premium,
  )

  _section("Processor: only PENDING transactions are processed")
  processor = TransactionProcessor(
      bank, CurrencyConverter(), TransactionQueue(clock=clock), clock=clock
  )
  done = Transaction("deposit", 10, "USD", to_account_id=usd.account_id, clock=clock)
  done.cancel()
  _assert_unchanged(
      InvalidOperationError,
      lambda: processor.process(done),
      "process CANCELLED transaction",
      usd,
  )
  _assert_raises(InvalidOperationError, lambda: processor.process("tx"), "process non-transaction")

  _section("Processor: queue order, delays and failure isolation")
  start = clock.current
  low = bank.schedule(
      Transaction("deposit", 1, "USD", to_account_id=usd.account_id, clock=clock), "LOW"
  )
  bad = bank.schedule(
      Transaction("withdrawal", 10**6, "USD", from_account_id=usd.account_id, clock=clock),
      "HIGH",
  )
  high = bank.schedule(
      Transaction("deposit", 2, "USD", to_account_id=usd.account_id, clock=clock), "HIGH"
  )
  delayed = bank.schedule(
      Transaction("deposit", 3, "USD", to_account_id=usd.account_id, clock=clock),
      "HIGH",
      start + timedelta(hours=1),
  )
  cancelled = bank.schedule(
      Transaction("deposit", 4, "USD", to_account_id=usd.account_id, clock=clock)
  )
  bank.cancel_scheduled(cancelled.transaction_id)

  assert bank.process_scheduled() == [bad, high, low]
  assert [tx.status for tx in (bad, high, low)] == [
      TransactionStatus.REJECTED, TransactionStatus.COMPLETED, TransactionStatus.COMPLETED,
  ]
  assert delayed.status == TransactionStatus.PENDING
  assert cancelled.status == TransactionStatus.CANCELLED
  _info("[OK] HIGH before LOW, a failing transaction does not stop the rest")

  clock.current = start + timedelta(hours=1)
  assert bank.process_scheduled() == [delayed]
  assert bank.process_scheduled() == []
  _info("[OK] Delayed transaction runs at its time; cancelled one never runs")

  _section("Processor: retries on TransientError")
  start = clock.current
  flaky.failures_left = 2
  retried = bank.schedule(
      Transaction(
          "transfer", 10, "USD", usd.account_id, flaky.account_id, clock=clock
      ),
      "HIGH",
  )
  usd_before = usd.balance
  failures_before = len(bank.processing_failures)

  assert bank.process_scheduled() == [], "first failure is retried, not finished"
  assert retried.status == TransactionStatus.PENDING
  assert _balances(usd, flaky) == (usd_before, 0.0), "failed attempt must not move money"

  # Retry #1 is due in 1 minute; a LOW deposit becomes ready at the same moment.
  waiting_low = bank.schedule(
      Transaction("deposit", 1, "USD", to_account_id=rub.account_id, clock=clock),
      "LOW",
      start + timedelta(minutes=1),
  )
  clock.current = start + timedelta(seconds=59)
  assert bank.process_scheduled() == []
  clock.current = start + timedelta(minutes=1)
  assert bank.process_scheduled() == [waiting_low], "retry #1 fails again"
  clock.current = start + timedelta(minutes=2)
  assert bank.process_scheduled() == [], "retry #2 is due 2 minutes after retry #1"
  clock.current = start + timedelta(minutes=3)
  assert bank.process_scheduled() == [retried]
  assert retried.status == TransactionStatus.COMPLETED
  assert _balances(usd, flaky) == (usd_before - 10.0, 10.0), "money moved exactly once"

  attempts = bank.processing_failures[failures_before:]
  assert [(f.attempt, f.will_retry) for f in attempts] == [(1, True), (2, True)]
  _info(f"[OK] {retried} after {len(attempts)} transient failures (backoff 1, 2 min)")

  _section("Processor: retry keeps the priority")
  start = clock.current
  flaky.failures_left = 1
  retried_high = bank.schedule(
      Transaction("transfer", 1, "USD", usd.account_id, flaky.account_id, clock=clock),
      "HIGH",
  )
  assert bank.process_scheduled() == []
  same_time_low = bank.schedule(
      Transaction("deposit", 1, "USD", to_account_id=usd.account_id, clock=clock),
      "LOW",
      start + timedelta(minutes=1),
  )
  clock.current = start + timedelta(minutes=1)
  assert bank.process_scheduled() == [retried_high, same_time_low]
  _info("[OK] Retried HIGH transaction still goes before LOW")

  _section("Processor: retries are limited")
  start = clock.current
  flaky.failures_left = 10
  doomed = bank.schedule(
      Transaction("transfer", 5, "USD", usd.account_id, flaky.account_id, clock=clock)
  )
  usd_before, flaky_before = usd.balance, flaky.balance
  failures_before = len(bank.processing_failures)
  finished = []
  for minutes in range(0, 10):
    clock.current = start + timedelta(minutes=minutes)
    finished += bank.process_scheduled()
  assert finished == [doomed] and doomed.status == TransactionStatus.REJECTED
  assert doomed.failure_reason == "Receiver is temporarily unavailable."
  assert _balances(usd, flaky) == (usd_before, flaky_before)
  attempts = bank.processing_failures[failures_before:]
  assert [(f.attempt, f.will_retry) for f in attempts] == [
      (1, True), (2, True), (TransactionProcessor.MAX_ATTEMPTS, False),
  ]
  _info(f"[OK] {doomed} after {TransactionProcessor.MAX_ATTEMPTS} attempts")

  _section("Processor: non-transient errors are not retried")
  failures_before = len(bank.processing_failures)
  frozen_target = bank.schedule(
      Transaction("deposit", 1, "USD", to_account_id=premium.account_id, clock=clock)
  )
  bank.freeze_account(premium.account_id)
  assert bank.process_scheduled() == [frozen_target]
  assert frozen_target.status == TransactionStatus.REJECTED
  assert [f.will_retry for f in bank.processing_failures[failures_before:]] == [False]
  bank.unfreeze_account(premium.account_id)
  _info(f"[OK] {frozen_target}")

  run_queued_night_ban_tests()


def _risk_events(bank: Bank) -> list:
  return bank.audit_log.filter(category=AuditCategory.RISK)


def run_night_money_ban_tests() -> None:
  # Day 3 rule: money operations are prohibited from 00:00 to 05:00. The ban
  # is checked before the risk analysis, so a night operation is never scored.
  _section("Bank: money operations are prohibited at night")
  clock = _FakeClock(datetime(2026, 5, 15, 12, 0))
  bank = Bank("Night Bank", clock=clock)
  nina = bank.add_client(_make_client("Nina", "Belova", "+79000000031"), "6666")
  source = bank.open_account(BankAccount(owner=nina, balance=100.0))
  target = bank.open_account(BankAccount(owner=nina, balance=0.0))

  clock.current = NIGHT_TIME
  security_before = len(bank.suspicious_events)
  for label, operation in [
    ("night deposit", lambda: bank.deposit(source.account_id, 10.0)),
    ("night withdrawal", lambda: bank.withdraw(source.account_id, 5.0)),
    ("night transfer", lambda: bank.transfer(source.account_id, target.account_id, 5.0)),
    ("night external transfer", lambda: bank.external_transfer(source.account_id, "EXT-1", 5.0)),
  ]:
    _assert_unchanged(InvalidOperationError, operation, label, source, target)

  assert [tx.status for tx in bank.transactions] == [TransactionStatus.REJECTED] * 4
  night_events = bank.suspicious_events[security_before:]
  assert [e.action for e in night_events] == [
    "deposit", "withdrawal", "transfer", "external_transfer"
  ], night_events
  assert all(e.client_id == nina.client_id and e.timestamp == NIGHT_TIME for e in night_events)
  assert _risk_events(bank) == [], "a banned operation must not be risk-assessed"
  failures = bank.processing_failures
  assert all(
    f.error_type == "InvalidOperationError" and f.will_retry is False for f in failures
  ), failures
  _info("[OK] 4 night operations rejected, logged as SECURITY and as final failures")

  _section("Bank: night window boundaries")
  for moment, allowed in [
    (datetime(2026, 6, 15, 0, 0), False),
    (datetime(2026, 6, 15, 4, 59), False),
    (datetime(2026, 6, 15, 5, 0), True),
    (datetime(2026, 6, 14, 23, 59), True),
  ]:
    clock.current = moment
    if allowed:
      bank.deposit(source.account_id, 1.0)
    else:
      _assert_unchanged(
        InvalidOperationError,
        lambda: bank.deposit(source.account_id, 1.0),
        f"deposit at {moment:%H:%M}",
        source,
      )
  assert source.balance == 102.0, source.balance
  _info(f"[OK] 00:00 and 04:59 banned, 05:00 and 23:59 allowed, balance={source.balance}")


def run_queued_night_ban_tests() -> None:
  _section("Processor: queued operations are banned at night too")
  clock = _FakeClock(datetime(2026, 5, 15, 12, 0))
  bank = Bank("Queue Night Bank", clock=clock)
  oleg = bank.add_client(_make_client("Oleg", "Gromov", "+79000000032"), "7777")
  source = bank.open_account(BankAccount(owner=oleg, balance=100.0))
  target = bank.open_account(BankAccount(owner=oleg, balance=0.0))

  clock.current = datetime(2026, 6, 16, 3, 0)
  night_deposit = bank.schedule(
    Transaction("deposit", 1, "USD", to_account_id=source.account_id, clock=clock)
  )
  night_transfer = bank.schedule(
    Transaction("transfer", 10, "USD", source.account_id, target.account_id, clock=clock)
  )
  # Created at night, but due at 06:00: the ban looks at the processing time.
  morning_transfer = bank.schedule(
    Transaction("transfer", 20, "USD", source.account_id, target.account_id, clock=clock),
    scheduled_at=datetime(2026, 6, 16, 6, 0),
  )

  assert bank.process_scheduled() == [night_deposit, night_transfer]
  assert night_deposit.status == night_transfer.status == TransactionStatus.REJECTED
  assert (source.balance, target.balance) == (100.0, 0.0)
  assert [f.error_type for f in bank.processing_failures] == ["InvalidOperationError"] * 2
  assert all(f.will_retry is False for f in bank.processing_failures), "the ban is not transient"
  _info(f"[OK] {night_deposit}")
  _info(f"[OK] {night_transfer}")

  clock.current = datetime(2026, 6, 16, 6, 0)
  assert bank.process_scheduled() == [morning_transfer]
  assert morning_transfer.status == TransactionStatus.COMPLETED
  assert (source.balance, target.balance) == (80.0, 20.0)
  _info(f"[OK] {morning_transfer}")


def run_ten_transactions_scenario() -> None:
  # Assignment scenario: create 10 transactions, put them into the queue, execute.
  clock = _FakeClock(DAY_TIME)
  # Risk rules are off here: these tests check other behaviour, and with a
  # frozen clock the rules would block them. Risk has its own tests.
  bank = Bank("Scenario Bank", clock=clock, risk_rules=())

  ivan = bank.add_client(_make_client("Ivan", "Petrov", "+79000000031"), "6666")
  maria = bank.add_client(_make_client("Maria", "Ivanova", "+79000000032"), "7777")

  ivan_usd = bank.open_account(BankAccount(owner=ivan, balance=1000.0))
  ivan_premium = bank.open_account(
      PremiumAccount(owner=ivan, balance=50.0, overdraft_limit=200.0, fixed_fee=1.5)
  )
  maria_rub = bank.open_account(BankAccount(owner=maria, currency=Currency.RUB))
  maria_eur = bank.open_account(
      BankAccount(owner=maria, balance=100.0, currency=Currency.EUR)
  )
  maria_frozen = bank.open_account(BankAccount(owner=maria, balance=100.0))
  bank.freeze_account(maria_frozen.account_id)
  maria_flaky = bank.open_account(_FlakyAccount(owner=maria, failures=1))

  def tx(*args, **kwargs) -> Transaction:
    return Transaction(*args, clock=clock, **kwargs)

  # (transaction, priority, scheduled_at, what it demonstrates)
  plan = [
      (tx("deposit", 200, "USD", to_account_id=ivan_usd.account_id),
       "MEDIUM", None, "deposit"),
      (tx("withdrawal", 100, "USD", from_account_id=ivan_usd.account_id),
       "LOW", None, "withdrawal"),
      (tx("transfer", 100, "USD", ivan_usd.account_id, maria_rub.account_id),
       "HIGH", None, "conversion USD -> RUB"),
      (tx("transfer", 200, "USD", ivan_premium.account_id, ivan_usd.account_id),
       "HIGH", None, "premium goes negative (overdraft) + fixed fee"),
      (tx("transfer", 500, "EUR", maria_eur.account_id, ivan_usd.account_id),
       "LOW", None, "regular account cannot go negative"),
      (tx("transfer", 10, "USD", ivan_usd.account_id, maria_frozen.account_id),
       "MEDIUM", None, "frozen account"),
      (tx("external_transfer", 50, "USD", ivan_usd.account_id, "EXT-DE-001"),
       "MEDIUM", None, "external transfer fee"),
      (tx("transfer", 30, "USD", ivan_usd.account_id, maria_flaky.account_id),
       "HIGH", None, "retry after TransientError"),
      (tx("deposit", 50, "EUR", to_account_id=maria_eur.account_id),
       "MEDIUM", DAY_TIME + timedelta(hours=1), "delayed operation"),
      (tx("withdrawal", 10, "USD", from_account_id=ivan_usd.account_id),
       "LOW", None, "cancellation"),
  ]
  assert len(plan) == 10
  t = [transaction for transaction, _, _, _ in plan]
  number_of = {transaction.transaction_id: n for n, transaction in enumerate(t, 1)}

  _section("Scenario: 10 transactions are queued")
  for number, (transaction, priority, scheduled_at, purpose) in enumerate(plan, 1):
    bank.schedule(transaction, priority, scheduled_at)
    when = scheduled_at.strftime("%H:%M") if scheduled_at else "now"
    _info(f"#{number:<2} {priority:<6} {when:<5} {purpose}")
  bank.cancel_scheduled(t[9].transaction_id)

  _section("Scenario: queue is processed minute by minute from 12:00 to 13:00")
  finished_at: list[tuple[int, Transaction]] = []
  for minute in range(61):
    clock.current = DAY_TIME + timedelta(minutes=minute)
    finished_at += [(minute, done) for done in bank.process_scheduled()]

  for minute, done in finished_at:
    _info(f"{(DAY_TIME + timedelta(minutes=minute)):%H:%M}  #{number_of[done.transaction_id]:<2} {done}")

  # HIGH -> MEDIUM -> LOW, FIFO inside a priority; #8 is retried, #9 waits, #10 is cancelled.
  order = [(minute, number_of[done.transaction_id]) for minute, done in finished_at]
  assert order == [
      (0, 3), (0, 4), (0, 1), (0, 6), (0, 7), (0, 2), (0, 5),
      (1, 8),
      (60, 9),
  ], order

  completed, rejected, cancelled = (
      TransactionStatus.COMPLETED, TransactionStatus.REJECTED, TransactionStatus.CANCELLED
  )
  assert [transaction.status for transaction in t] == [
      completed, completed, completed, completed, rejected,
      rejected, completed, completed, completed, cancelled,
  ]
  assert [transaction.fee for transaction in t] == [
      0.0, 0.0, 0.0, 1.5, 0.0, 0.0, 5.0, 0.0, 0.0, 0.0,
  ]
  assert "Insufficient funds" in t[4].failure_reason
  assert "frozen" in t[5].failure_reason
  _info("[OK] Order, statuses, fees and failure reasons match the plan")

  assert _balances(
      ivan_usd, ivan_premium, maria_rub, maria_eur, maria_frozen, maria_flaky
  ) == (
      1000.0 + 200 - 100 - 100 + 200 - (50 + 5) - 30,  # 1115.0
      50.0 - 200 - 1.5,                                # -151.5, premium overdraft
      100 * 77.5,                                      # 7750.0 RUB
      100.0 + 50,                                      # failed transfer did not touch it
      100.0,                                           # frozen, untouched
      30.0,                                            # received after the retry
  )
  _info(f"[OK] Balances: ivan_usd={ivan_usd.balance}, premium={ivan_premium.balance}, "
        f"maria_rub={maria_rub.balance}, maria_eur={maria_eur.balance}")

  failures = bank.processing_failures
  assert [
      (number_of[f.transaction_id], f.error_type, f.attempt, f.will_retry)
      for f in failures
  ] == [
      (8, "TransientError", 1, True),
      (6, "AccountFrozenError", 1, False),
      (5, "InsufficientFundsError", 1, False),
  ], failures
  _info(f"[OK] Error log: {len(failures)} entries (1 retried, 2 final)")


def run_history_and_totals_tests() -> None:
  _section("Bank: transaction history")
  clock = _FakeClock(DAY_TIME)
  # Risk rules are off: a frozen clock would make every transfer "frequent".
  bank = Bank("History Bank", clock=clock, risk_rules=())
  ivan = bank.add_client(_make_client("Ivan", "Sidorov", "+79000000041"), "1111")
  olga = bank.add_client(_make_client("Olga", "Sidorova", "+79000000042"), "2222")
  ivan_usd = bank.open_account(BankAccount(owner=ivan, balance=500.0))
  ivan_rub = bank.open_account(BankAccount(owner=ivan, currency=Currency.RUB))
  olga_usd = bank.open_account(BankAccount(owner=olga, balance=100.0))

  assert bank.transactions == ()
  assert bank.get_client_history(olga.client_id) == []

  bank.deposit(ivan_usd.account_id, 50.0)
  clock.current += timedelta(minutes=1)
  bank.transfer(ivan_usd.account_id, olga_usd.account_id, 30.0)
  clock.current += timedelta(minutes=1)
  bank.transfer(ivan_usd.account_id, ivan_rub.account_id, 10.0)
  clock.current += timedelta(minutes=1)
  _assert_raises(
      InsufficientFundsError,
      lambda: bank.withdraw(olga_usd.account_id, 1000.0),
      "rejected withdrawal still raises",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.deposit("UNKNOWN-1", 5.0),
      "deposit to unknown account",
  )

  all_types = [(tx.transaction_type, tx.status) for tx in bank.transactions]
  assert all_types == [
      (TransactionType.DEPOSIT, TransactionStatus.COMPLETED),
      (TransactionType.TRANSFER, TransactionStatus.COMPLETED),
      (TransactionType.TRANSFER, TransactionStatus.COMPLETED),
      (TransactionType.WITHDRAWAL, TransactionStatus.REJECTED),
      (TransactionType.DEPOSIT, TransactionStatus.REJECTED),
  ], all_types
  _info("[OK] registry keeps completed and rejected transactions in order")

  olga_history = bank.get_client_history(olga.client_id)
  assert [tx.transaction_type for tx in olga_history] == [
      TransactionType.TRANSFER,
      TransactionType.WITHDRAWAL,
  ], olga_history
  assert olga_history[0].to_account_id == olga_usd.account_id
  _info("[OK] incoming transfer is in the receiver's history")

  ivan_history = bank.get_client_history(ivan.client_id)
  assert len(ivan_history) == 3, ivan_history
  assert len({tx.transaction_id for tx in ivan_history}) == 3
  _info("[OK] transfer between own accounts appears once in client history")

  rub_history = bank.get_account_history(f" {ivan_rub.account_id} ")
  assert [tx.amount for tx in rub_history] == [10.0], rub_history
  assert olga_history[-1].status == TransactionStatus.REJECTED
  _info("[OK] account history: incoming only, id normalized")

  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_account_history("UNKNOWN-1"),
      "history of unknown account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_client_history("nobody"),
      "history of unknown client",
  )

  queued = Transaction(
      TransactionType.DEPOSIT, 5.0, Currency.USD, to_account_id=olga_usd.account_id, clock=clock
  )
  bank.schedule(queued, TransactionPriority.LOW)
  assert bank.transactions[-1] is queued
  bank.cancel_scheduled(queued.transaction_id)
  assert bank.get_account_history(olga_usd.account_id)[-1].status == TransactionStatus.CANCELLED
  _info("[OK] scheduled and cancelled transactions are in history")

  clash = Transaction(
      TransactionType.DEPOSIT,
      5.0,
      Currency.USD,
      to_account_id=olga_usd.account_id,
      clock=clock,
      transaction_id=queued.transaction_id,
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.schedule(clash),
      "schedule a different transaction with a registered id",
  )
  assert bank.transactions[-1] is queued

  _section("Bank: totals and ranking in one currency")
  bank = Bank("Totals Bank", clock=_FakeClock(DAY_TIME), risk_rules=())
  rich_in_rub = bank.add_client(_make_client("Rub", "Holder", "+79000000043"), "3333")
  usd_only = bank.add_client(_make_client("Usd", "Holder", "+79000000044"), "4444")
  in_debt = bank.add_client(_make_client("Debt", "Holder", "+79000000045"), "5555")
  bank.open_account(BankAccount(owner=rich_in_rub, balance=100.0))
  bank.open_account(BankAccount(owner=rich_in_rub, balance=77_500.0, currency=Currency.RUB))
  bank.open_account(BankAccount(owner=usd_only, balance=600.0))
  debt_account = bank.open_account(
      PremiumAccount(owner=in_debt, overdraft_limit=100.0, fixed_fee=1.5)
  )
  bank.withdraw(debt_account.account_id, 48.5)
  assert debt_account.balance == -50.0, debt_account.balance
  closed = bank.open_account(BankAccount(owner=usd_only, balance=10_000.0))
  bank.close_account(closed.account_id)

  by_currency = bank.get_clients_ranking()
  assert [(c, total) for c, total in by_currency] == [
      (usd_only, 600.0),
      (rich_in_rub, 100.0),
      (in_debt, -50.0),
  ], by_currency
  converted = bank.get_clients_ranking_in("usd")
  assert [(c, total) for c, total in converted] == [
      (rich_in_rub, 1100.0),
      (usd_only, 600.0),
      (in_debt, -50.0),
  ], converted
  assert bank.get_clients_ranking_in(Currency.USD, limit=1) == [(rich_in_rub, 1100.0)]
  _info("[OK] converted ranking counts every currency; per-currency ranking unchanged")

  assert bank.get_total_balance_in() == 1650.0, bank.get_total_balance_in()
  # USD 100 + 600 - 50 = 650 -> 50 375 RUB, plus 77 500 RUB.
  assert bank.get_total_balance_in("RUB") == 127_875.0, bank.get_total_balance_in("RUB")
  _info("[OK] total balance converted; closed accounts excluded; overdraft subtracts")

  for bad_limit in [0, -1, 1.5, True]:
    _assert_raises(
        InvalidOperationError,
        lambda lim=bad_limit: bank.get_clients_ranking_in(limit=lim),
        f"get_clients_ranking_in limit={bad_limit!r}",
    )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.get_total_balance_in("GBP"),
      "get_total_balance_in unsupported currency",
  )


if __name__ == "__main__":
  run_tests()
