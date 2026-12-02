from src.models import (
    AccountFrozenError,
    BankAccount,
    Currency,
    Status,
)

def run_tests() -> None:
    active_account = BankAccount(
        owner={"first_name": "Ivan", "last_name": "Ivanov"},
        balance=500.0,
        status=Status.ACTIVE,
        currency=Currency.USD,
    )
    frozen_account = BankAccount(
        owner={"first_name": "Anna", "last_name": "Smirnova"},
        balance=1000.0,
        status=Status.FROZEN,
        currency=Currency.EUR,
    )

    print("-- Initial accounts --")
    print(active_account, end="\n\n")
    print(frozen_account, end="\n\n")

    print("-- Frozen account operations --")
    for action_name, fn in [
        ("deposit", lambda: frozen_account.deposit(100.0)),
        ("withdraw", lambda: frozen_account.withdraw(50.0)),
    ]:
        try:
            fn()
        except AccountFrozenError as exc:
            print(f"{action_name} blocked as expected: {exc}")

    print("\n-- Valid operations on active account --")
    active_account.deposit(250.0)
    print(f"After deposit +250.0: {active_account._balance} {active_account.currency.value}")

    active_account.withdraw(150.0)
    print(f"After withdraw -150.0: {active_account._balance} {active_account.currency.value}")


if __name__ == "__main__":
    run_tests()
