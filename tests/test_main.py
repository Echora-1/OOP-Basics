import math
import os
import sys
from datetime import date, datetime, timedelta

from src.models import (
  AccountClosedError,
  AccountFrozenError,
  Bank,
  BankAccount,
  Client,
  ClientStatus,
  Currency,
  InsufficientFundsError,
  InvalidOperationError,
  InvestmentAccount,
  PremiumAccount,
  SavingsAccount,
  Status,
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
  assert owner.account_ids == []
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
      (InvestmentAccount(owner=owner, portfolio={"stocks": 300.0}), 300.0),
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
  assert (
      investment._balance == 2000.0
  ), f"Unexpected investment balance: {investment._balance}"

  investment.deposit(500.0, asset_type="stocks")
  investment.withdraw(200.0, asset_type="bonds")
  assert (
      investment._balance == 2300.0
  ), f"Unexpected balance after ops: {investment._balance}"

  rates = {"stocks": 0.10, "bonds": 0.04, "etf": 0.07}
  projected = investment.project_yearly_growth(rates)
  assert (
      projected == 197.0
  ), f"Unexpected projected growth: {projected}"
  _info(
      f"Portfolio balance: {investment._balance}, projected yearly growth: {projected}"
  )

  _assert_raises(
      InsufficientFundsError,
      lambda: investment.withdraw(1000.0, asset_type="bonds"),
      "investment withdraw more than asset balance",
  )

  _section("InvestmentAccount invalid inputs")
  _assert_raises(
      InvalidOperationError,
      lambda: InvestmentAccount(owner=owner, portfolio={"crypto": 100.0}),
      "InvestmentAccount unsupported asset in portfolio",
  )
  for bad_amt in [-10.0, 0.0, math.inf, -math.inf, math.nan, True]:
    _assert_raises(
        InvalidOperationError,
        lambda a=bad_amt: investment.deposit(a, asset_type="stocks"),
        f"InvestmentAccount deposit amount={bad_amt!r}",
    )
    _assert_raises(
        InvalidOperationError,
        lambda a=bad_amt: investment.withdraw(a, asset_type="stocks"),
        f"InvestmentAccount withdraw amount={bad_amt!r}",
    )
  for bad_asset in [None, "gold", 123]:
    _assert_raises(
        InvalidOperationError,
        lambda asset=bad_asset: investment.deposit(50.0, asset_type=asset),
        f"InvestmentAccount deposit asset_type={bad_asset!r}",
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
  bank = Bank("Test Bank", clock=clock)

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
  assert alice.account_ids == [alice_savings.account_id, alice_rub.account_id]
  assert boris.account_ids == [boris_premium.account_id, boris_basic.account_id]
  assert clara.account_ids == [clara_basic.account_id, clara_investment.account_id]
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
      lambda: boris_premium.withdraw(100.0),
      "withdraw from frozen premium account",
  )
  _assert_raises(
      AccountFrozenError,
      lambda: boris_premium.deposit(100.0),
      "deposit to frozen premium account",
  )
  _assert_raises(
      InvalidOperationError,
      lambda: bank.freeze_account(boris_premium.account_id),
      "freeze already frozen account",
  )

  bank.unfreeze_account(boris_premium.account_id)
  assert boris_premium.status == Status.ACTIVE
  boris_premium.deposit(100.0)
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


if __name__ == "__main__":
  run_tests()
