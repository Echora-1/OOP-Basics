from datetime import date, timedelta
import math
import os
import sys

from src.models import (
    AccountFrozenError,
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
  _section("PremiumAccount valid flow & overdraft/fee")
  premium = PremiumAccount(
      owner=owner,
      balance=200.0,
      withdrawal_limit=1000.0,
      overdraft_limit=300.0,
      fee_rate=0.02,
      status=Status.ACTIVE,
      currency=Currency.EUR,
  )
  premium.withdraw(200.0)
  _info(f"After overdraft withdraw (200 + 2% fee): {premium._balance}")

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
  for bad_fee in [-0.05, math.inf, -math.inf, math.nan, True]:
    _assert_raises(
        InvalidOperationError,
        lambda f=bad_fee: PremiumAccount(owner=owner, fee_rate=f),
        f"PremiumAccount fee_rate={bad_fee!r}",
    )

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

  print(_colorize("\nAll checks passed!", "green", "bold"))


if __name__ == "__main__":
  run_tests()
