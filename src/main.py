"""
Часы управляемые: демо начинается в фиксированный момент и сдвигает время
само, поэтому вывод одинаковый при каждом запуске, а ночные правила риска
срабатывают только там, где это задумано.
"""

from collections import Counter
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

from .models import (
  AccountClosedError,
  AccountFrozenError,
  AuditCategory,
  AuditEvent,
  AuditReporter,
  Bank,
  BankAccount,
  Client,
  Currency,
  CurrencyConverter,
  InsufficientFundsError,
  InvalidOperationError,
  InvestmentAccount,
  PremiumAccount,
  SavingsAccount,
  Transaction,
  TransactionPriority,
  TransactionStatus,
  TransactionType,
)
from .reports import ReportBuilder

# Ошибки, которые банк возвращает клиенту.
BANK_ERRORS = (
  InvalidOperationError,
  InsufficientFundsError,
  AccountFrozenError,
  AccountClosedError,
)

OPENING_DAY = datetime(2026, 12, 1, 10, 0)
# Через 8 дней счета уже не «новые» (порог правила риска — 7 дней).
OPERATIONS_DAY = datetime(2026, 12, 9, 10, 0)
NIGHT = datetime(2026, 12, 10, 2, 30)
QUEUE_MORNING = datetime(2026, 12, 10, 10, 0)
# Шаг между операциями: 5 операций одного клиента за 10 минут — уже риск.
STEP = timedelta(minutes=3)
REPORT_CURRENCY = Currency.USD
OUTPUT_DIR = Path("reports_out")

# (id, имя, фамилия, дата рождения, телефон, PIN)
CLIENTS = [
  ("C01", "Пётр", "Иванов", date(1985, 3, 14), "+79001111111", "1111"),
  ("C02", "Анна", "Смирнова", date(1990, 7, 2), "+79002222222", "2222"),
  ("C03", "Олег", "Кузнецов", date(1978, 11, 23), "+79003333333", "3333"),
  ("C04", "Мария", "Попова", date(1995, 1, 9), "+79004444444", "4444"),
  ("C05", "Дмитрий", "Волков", date(1982, 5, 30), "+79005555555", "5555"),
  ("C06", "Елена", "Соколова", date(1988, 9, 17), "+79006666666", "6666"),
  ("C07", "Игорь", "Лебедев", date(1975, 12, 5), "+79007777777", "7777"),
]


class DemoClock:
  """Часы стоят, пока демо само не сдвинет now."""

  def __init__(self, now: datetime) -> None:
    self.now = now

  def __call__(self) -> datetime:
    return self.now


# --- Вывод ------------------------------------------------------------------


def money(amount: float, currency: Currency | str) -> str:
  code = currency.value if isinstance(currency, Currency) else currency
  return f"{amount:,.2f}".replace(",", " ") + f" {code}"


def section(title: str) -> None:
  print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def subsection(title: str) -> None:
  print(f"\n--- {title} ---")


def describe_transaction(tx: Transaction) -> str:
  route = f"{tx.from_account_id or ''} → {tx.to_account_id or ''}"
  line = (
    f"{tx.created_at:%d.%m %H:%M}  {tx.transaction_type.value:<17} "
    f"{money(tx.amount, tx.currency):>16}  {route:<20} {tx.status.value}"
  )
  if tx.fee:
    line += f", комиссия {tx.fee}"
  if tx.failure_reason:
    line += f"\n{'':>14}причина: {tx.failure_reason}"
  return line


def describe_event(event: AuditEvent) -> str:
  return (
    f"{event.timestamp:%d.%m %H:%M} {event.level.name:<8} {event.category.value:<11} "
    f"{event.action:<20} {event.message}"
  )


def attempt(
  bank: Bank,
  clock: DemoClock,
  label: str,
  operation: Callable[[], object],
  step: timedelta = STEP,
) -> None:
  """Выполняет операцию и печатает результат вместе с оценкой риска."""
  print(f"{clock():%H:%M:%S}  {label}")
  risk_seen = len(bank.audit_log.filter(category=AuditCategory.RISK))
  try:
    operation()
    outcome = "выполнено"
  except BANK_ERRORS as exc:
    outcome = f"отклонено: {type(exc).__name__}: {exc}"
  for event in bank.audit_log.filter(category=AuditCategory.RISK)[risk_seen:]:
    print(f"    риск: {event.message}")
  print(f"    {outcome}")
  clock.now += step


# --- 1. Инициализация -------------------------------------------------------


def setup(bank: Bank) -> None:
  section("1. ИНИЦИАЛИЗАЦИЯ")
  print(f"Банк «{bank.name}» создан")

  for client_id, first_name, last_name, birth_date, phone, pin in CLIENTS:
    client = Client(first_name, last_name, birth_date, phone=phone, client_id=client_id)
    bank.add_client(client, pin)
    print(f"{client.client_id} {client.full_name}")

  c = bank.get_client
  accounts = [
    BankAccount(c("C01"), "ACC-01", balance=2_500),
    SavingsAccount(c("C01"), "ACC-02", balance=8_000),
    PremiumAccount(c("C02"), "ACC-03", balance=20_000),
    BankAccount(c("C02"), "ACC-04", balance=1_200, currency="EUR"),
    InvestmentAccount(c("C03"), "ACC-05", cash=30_000),
    BankAccount(c("C03"), "ACC-06", balance=150_000, currency="RUB"),
    BankAccount(c("C04"), "ACC-07", balance=90_000, currency="RUB"),
    SavingsAccount(c("C04"), "ACC-08", balance=300_000, currency="RUB"),
    PremiumAccount(c("C05"), "ACC-09", balance=6_000, withdrawal_limit=3_000),
    BankAccount(c("C06"), "ACC-10", balance=1_500_000, currency="KZT"),
    BankAccount(c("C06"), "ACC-11", balance=900),
    BankAccount(c("C07"), "ACC-12", balance=40_000, currency="CNY"),
    BankAccount(c("C07"), "ACC-13", balance=1_100),
  ]
  for account in accounts:
    bank.open_account(account)
    print(
      f"{account.account_id} {type(account).__name__:<17} "
      f"{money(account.balance, account.currency):>18}  {account.owner.full_name}"
    )
  print(f"\nИтого: {len(CLIENTS)} клиентов, {len(accounts)} счетов")


# --- 2–6. Симуляция ---------------------------------------------------------


def simulate_normal(bank: Bank, clock: DemoClock) -> None:
  section(f"2. ОБЫЧНЫЕ ОПЕРАЦИИ  ({clock():%d.%m.%Y})")
  operations = [
    ("Пётр пополняет ACC-01 на 500 USD", lambda: bank.deposit("ACC-01", 500)),
    ("Пётр снимает 200 USD с ACC-01", lambda: bank.withdraw("ACC-01", 200)),
    ("Пётр переводит Анне 300 USD", lambda: bank.transfer("ACC-01", "ACC-03", 300)),
    ("Анна переводит 1 000 USD на свой EUR-счёт", lambda: bank.transfer("ACC-03", "ACC-04", 1_000)),
    ("Мария пополняет ACC-07 на 25 000 RUB", lambda: bank.deposit("ACC-07", 25_000)),
    ("Мария откладывает 10 000 RUB", lambda: bank.transfer("ACC-07", "ACC-08", 10_000)),
    ("Дмитрий снимает 500 USD (комиссия Premium)", lambda: bank.withdraw("ACC-09", 500)),
    ("Олег переводит Елене 2 000 USD", lambda: bank.transfer("ACC-05", "ACC-11", 2_000)),
    (
      "Игорь отправляет 400 USD во внешний банк",
      lambda: bank.external_transfer("ACC-13", "EXT-DE-001", 400),
    ),
    ("Елена пополняет ACC-10 на 100 000 KZT", lambda: bank.deposit("ACC-10", 100_000)),
    ("Игорь переводит Петру 1 000 CNY", lambda: bank.transfer("ACC-12", "ACC-02", 1_000)),
    ("Олег снимает 5 000 RUB", lambda: bank.withdraw("ACC-06", 5_000)),
    ("Елена возвращает Петру 150 USD", lambda: bank.transfer("ACC-11", "ACC-01", 150)),
    ("Пётр пополняет сберегательный ACC-02", lambda: bank.deposit("ACC-02", 700)),
  ]
  for label, operation in operations:
    attempt(bank, clock, label, operation)


def simulate_errors(bank: Bank, clock: DemoClock) -> None:
  section("3. ОШИБОЧНЫЕ ОПЕРАЦИИ")
  bank.freeze_account("ACC-11")
  print("Банк заморозил счёт Елены ACC-11")

  operations = [
    ("Игорь снимает больше, чем есть", lambda: bank.withdraw("ACC-13", 5_000)),
    (
      "Пётр снимает весь баланс сберегательного счёта",
      lambda: bank.withdraw("ACC-02", bank.get_account("ACC-02").balance),
    ),
    ("Пополнение несуществующего счёта", lambda: bank.deposit("ACC-99", 100)),
    ("Пополнение на отрицательную сумму", lambda: bank.deposit("ACC-01", -100)),
    ("Пополнение замороженного счёта", lambda: bank.deposit("ACC-11", 50)),
    ("Перевод на замороженный счёт", lambda: bank.transfer("ACC-01", "ACC-11", 100)),
    ("Дмитрий снимает сверх лимита 3 000", lambda: bank.withdraw("ACC-09", 4_000)),
    (
      "Внешний перевод на счёт нашего банка",
      lambda: bank.external_transfer("ACC-01", "ACC-03", 100),
    ),
  ]
  for label, operation in operations:
    attempt(bank, clock, label, operation)

  subsection("Подбор PIN: клиент блокируется")
  for pin in ("0000", "1234", "9999"):
    try:
      bank.authenticate_client("C07", pin)
    except InvalidOperationError as exc:
      print(f"PIN {pin}: {exc}")
  attempt(bank, clock, "Заблокированный Игорь снимает", lambda: bank.withdraw("ACC-12", 100))


def simulate_suspicious(bank: Bank, clock: DemoClock) -> None:
  section("4. ПОДОЗРИТЕЛЬНЫЕ ОПЕРАЦИИ (днём)")
  attempt(bank, clock, "Олег вносит 15 000 USD", lambda: bank.deposit("ACC-05", 15_000))

  bank.open_account(BankAccount(bank.get_client("C04"), "ACC-14"))
  print("Мария открыла новый счёт ACC-14")
  attempt(
    bank,
    clock,
    "Анна переводит 200 USD на новый счёт",
    lambda: bank.transfer("ACC-03", "ACC-14", 200),
  )
  attempt(
    bank,
    clock,
    "Олег переводит 12 000 USD на новый счёт (крупная сумма + новый счёт)",
    lambda: bank.transfer("ACC-05", "ACC-14", 12_000),
  )

  subsection("Серия пополнений Елены каждые 30 секунд")
  for i in range(1, 8):
    attempt(
      bank,
      clock,
      f"Елена: пополнение №{i}",
      lambda: bank.deposit("ACC-10", 5_000),
      step=timedelta(seconds=30),
    )


def simulate_night(bank: Bank, clock: DemoClock) -> None:
  clock.now = NIGHT
  section(f"5. НОЧНЫЕ ОПЕРАЦИИ: с 00:00 до 05:00 запрещены  ({clock():%d.%m.%Y %H:%M})")
  attempt(bank, clock, "Пётр снимает 100 USD", lambda: bank.withdraw("ACC-01", 100))
  attempt(bank, clock, "Мария переводит 5 000 RUB", lambda: bank.transfer("ACC-08", "ACC-07", 5000))
  bank.schedule(Transaction("DEPOSIT", 50, "USD", to_account_id="ACC-03", clock=clock))
  for transaction in bank.process_scheduled():
    print(f"из очереди: {describe_transaction(transaction)}")


def simulate_queue(bank: Bank, clock: DemoClock) -> None:
  clock.now = QUEUE_MORNING
  section(f"6. ОЧЕРЕДЬ ТРАНЗАКЦИЙ  ({clock():%d.%m.%Y %H:%M})")
  later = clock.now + timedelta(hours=2)

  def tx(tx_id, tx_type, amount, currency, from_id=None, to_id=None) -> Transaction:
    # Свой id вместо uuid, чтобы вывод не менялся от запуска к запуску.
    return Transaction(tx_type, amount, currency, from_id, to_id, clock=clock, transaction_id=tx_id)

  low, medium, high = TransactionPriority.LOW, TransactionPriority.MEDIUM, TransactionPriority.HIGH
  # (транзакция, приоритет, когда выполнить)
  plan = [
    (tx("Q-01", TransactionType.TRANSFER, 100, "USD", "ACC-01", "ACC-03"), low, None),
    (tx("Q-02", TransactionType.WITHDRAWAL, 200, "USD", "ACC-03"), high, None),
    (tx("Q-03", TransactionType.DEPOSIT, 3_000, "RUB", to_id="ACC-06"), medium, None),
    (tx("Q-04", TransactionType.TRANSFER, 5_000, "EUR", "ACC-04", "ACC-01"), high, None),
    (tx("Q-05", TransactionType.WITHDRAWAL, 100, "USD", "ACC-07"), medium, None),
    (tx("Q-06", TransactionType.DEPOSIT, 7_000, "RUB", to_id="ACC-07"), low, later),
    (tx("Q-07", TransactionType.TRANSFER, 50, "USD", "ACC-02", "ACC-01"), medium, None),
  ]
  for transaction, priority, scheduled_at in plan:
    bank.schedule(transaction, priority, scheduled_at)
    when = "" if scheduled_at is None else f", не раньше {scheduled_at:%H:%M}"
    print(f"в очередь [{priority.name}{when}]  {describe_transaction(transaction)}")

  bank.cancel_scheduled("Q-07")
  print("Q-07 отменена")

  subsection(f"Обработка в {clock():%H:%M}: сначала HIGH, затем MEDIUM, LOW")
  for transaction in bank.process_scheduled():
    print(f"{transaction.transaction_id}  {describe_transaction(transaction)}")

  clock.now = later
  subsection(f"Обработка в {clock():%H:%M}: отложенная транзакция")
  for transaction in bank.process_scheduled():
    print(f"{transaction.transaction_id}  {describe_transaction(transaction)}")

  subsection("Журнал аудита по Q-04")
  for event in bank.audit_log.filter(transaction_id="Q-04"):
    print(describe_event(event))


# --- 7. Пользовательские сценарии ------------------------------------------


def show_client(bank: Bank, reporter: AuditReporter, client_id: str) -> None:
  client = bank.get_client(client_id)
  section(f"7. КЛИЕНТ {client.client_id}: {client.full_name}")

  subsection("Счета")
  for account in bank.search_accounts(client_id, None, None):
    print(f"{account.account_id}  {money(account.balance, account.currency):>18}")

  subsection("История (включая входящие и отклонённые)")
  for transaction in bank.get_client_history(client_id):
    print(describe_transaction(transaction))

  subsection("Подозрительные операции")
  for operation in reporter.suspicious_operations():
    if operation.client_id == client_id:
      print(operation.to_text())
  print()
  print(reporter.client_risk_profile(client_id).to_text())


# --- 8. Отчёты --------------------------------------------------------------


def show_reports(bank: Bank, reporter: AuditReporter, converter: CurrencyConverter) -> None:
  section("8. ОТЧЁТЫ")

  subsection(f"Топ-3 клиентов (все счета в {REPORT_CURRENCY.value})")
  top = bank.get_clients_ranking_in(REPORT_CURRENCY, limit=3)
  for place, (client, total) in enumerate(top, start=1):
    print(f"{place}. {client.full_name:<20} {money(total, REPORT_CURRENCY):>18}")

  subsection("Статистика транзакций")
  transactions = bank.transactions
  print(f"Всего: {len(transactions)}")
  print(f"По статусам: {dict(Counter(tx.status.value for tx in transactions))}")
  print(f"По типам: {dict(Counter(tx.transaction_type.value for tx in transactions))}")
  turnover = sum(
    converter.convert(tx.amount, tx.currency, REPORT_CURRENCY)
    for tx in transactions
    if tx.status == TransactionStatus.COMPLETED
  )
  print(f"Оборот выполненных: {money(turnover, REPORT_CURRENCY)}\n")
  print(reporter.error_stats().to_text())

  subsection("Все подозрительные операции")
  for operation in reporter.suspicious_operations():
    print(operation.to_text())

  subsection("Инциденты безопасности")
  for event in bank.audit_log.filter(category=AuditCategory.SECURITY):
    print(describe_event(event))

  subsection("Общий баланс банка")
  for currency, total in bank.get_total_balance().items():
    print(f"{money(total, currency):>22}")
  print(f"Итого: {money(bank.get_total_balance_in(REPORT_CURRENCY), REPORT_CURRENCY)}")


def export_reports(bank: Bank, clock: DemoClock, client_ids: list[str]) -> None:
  section(f"9. ЭКСПОРТ ОТЧЁТОВ в {OUTPUT_DIR}/")
  builder = ReportBuilder(bank, currency=REPORT_CURRENCY, clock=clock)
  reports = [builder.bank_report(), builder.risk_report()]
  reports += [builder.client_report(client_id) for client_id in client_ids]

  for report in reports:
    name = report.KIND if report.KIND != "client" else f"client_{report.client_id}"
    print(builder.export_to_json(report, OUTPUT_DIR / f"{name}.json"))
    print(builder.export_to_csv(report, OUTPUT_DIR / f"{name}.csv"))
  for path in builder.save_charts(OUTPUT_DIR / "charts", reports):
    print(path)


def main() -> None:
  clock = DemoClock(OPENING_DAY)
  # Свой конвертер, чтобы считать оборот в одной валюте.
  converter = CurrencyConverter()
  bank = Bank("Demo Bank", clock=clock, converter=converter)
  reporter = AuditReporter(bank.audit_log)

  setup(bank)
  clock.now = OPERATIONS_DAY
  simulate_normal(bank, clock)
  simulate_errors(bank, clock)
  simulate_suspicious(bank, clock)
  simulate_night(bank, clock)
  simulate_queue(bank, clock)
  show_client(bank, reporter, "C02")
  show_client(bank, reporter, "C03")
  show_reports(bank, reporter, converter)
  export_reports(bank, clock, ["C02", "C03"])


if __name__ == "__main__":
  main()
