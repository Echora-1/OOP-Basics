"""Charts for reports.

Figure is used directly, without pyplot: pyplot keeps every figure in a global
registry until it is closed, while a plain Figure is freed like any object
and needs no display.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta

from matplotlib.figure import Figure

from .report_types import BalanceLine, BankReport, ClientReport, Report, RiskReport


def build_charts(report: Report) -> dict[str, Figure]:
  """Chart name (used as the file name) -> figure."""
  if isinstance(report, BankReport):
    return {
      "bank_balance_by_currency": pie_chart(
        f"Balance by currency, in {report.currency}",
        [line.currency for line in report.balance_by_currency],
        [line.balance_converted for line in report.balance_by_currency],
      ),
      "bank_transaction_statuses": pie_chart(
        "Transactions by status",
        [name for name, _ in report.transactions_by_status],
        [count for _, count in report.transactions_by_status],
      ),
      "bank_top_clients": bar_chart(
        f"Top {len(report.top_clients)} clients",
        [line.full_name for line in report.top_clients],
        [line.total for line in report.top_clients],
        f"Balance, {report.currency}",
      ),
      "bank_rejections_by_error": bar_chart(
        "Rejected transactions by error",
        [name for name, _ in report.errors.by_error_type],
        [count for _, count in report.errors.by_error_type],
        "Transactions",
      ),
    }
  if isinstance(report, RiskReport):
    return {
      "risk_by_level": pie_chart(
        "Suspicious operations by risk level",
        [name for name, _ in report.by_level],
        [count for _, count in report.by_level],
      ),
      "risk_by_rule": bar_chart(
        "Triggered risk rules",
        [name for name, _ in report.by_rule],
        [count for _, count in report.by_rule],
        "Operations",
      ),
    }
  if isinstance(report, ClientReport):
    prefix = f"client_{report.client_id}"
    return {
      f"{prefix}_accounts": pie_chart(
        f"{report.full_name}: accounts, in {report.currency}",
        [line.account_id for line in report.accounts],
        [line.balance_converted for line in report.accounts],
      ),
      f"{prefix}_balance": balance_chart(report),
    }
  raise TypeError(f"No charts for {type(report).__name__}.")


def pie_chart(title: str, labels: Sequence[str], values: Sequence[float]) -> Figure:
  figure = Figure(figsize=(6, 6))
  axes = figure.subplots()
  axes.set_title(title)
  # A wedge cannot be negative or zero: an overdraft or an empty status is skipped.
  slices = [(label, value) for label, value in zip(labels, values) if value > 0]
  if not slices:
    _no_data(axes)
    return figure
  axes.pie(
    [value for _, value in slices],
    labels=[label for label, _ in slices],
    # Small wedges keep their label but not the percentage: the texts would overlap.
    autopct=lambda percent: f"{percent:.1f}%" if percent >= 4 else "",
    startangle=90,
    counterclock=False,
  )
  return figure


def bar_chart(
  title: str, labels: Sequence[str], values: Sequence[float], value_label: str
) -> Figure:
  figure = Figure(figsize=(8, 5))
  axes = figure.subplots()
  axes.set_title(title)
  if not labels:
    _no_data(axes)
    return figure
  # Horizontal bars: long names (clients, error types) stay readable.
  positions = range(len(labels))
  bars = axes.barh(positions, values)
  axes.set_yticks(positions, labels=labels)
  axes.invert_yaxis()
  axes.bar_label(bars, fmt="{:,.0f}", padding=3)
  axes.set_xlabel(value_label)
  axes.grid(axis="x", alpha=0.3)
  return figure


def balance_chart(report: ClientReport) -> Figure:
  figure = Figure(figsize=(10, 5))
  axes = figure.subplots()
  axes.set_title(f"{report.full_name}: balance over time, in {report.currency}")
  if not report.balance_history:
    _no_data(axes)
    return figure

  by_account: dict[str, list[BalanceLine]] = {}
  for line in report.balance_history:
    by_account.setdefault(line.account_id, []).append(line)

  # The balance holds until the next change, so the lines are steps; the last
  # balance is drawn up to the moment the report was made.
  end = report.generated_at
  for account_id, lines in by_account.items():
    axes.step(
      [line.timestamp for line in lines] + [end],
      [line.balance_converted for line in lines] + [lines[-1].balance_converted],
      where="post",
      label=f"{account_id} ({lines[0].currency})",
    )
  times, totals = _total_over_time(by_account)
  axes.step(
    times + [end], totals + [totals[-1]], where="post", color="black", linewidth=2, label="Total"
  )

  _focus_on_changes(axes, by_account, end)
  axes.set_ylabel(f"Balance, {report.currency}")
  axes.grid(alpha=0.3)
  axes.legend()
  figure.autofmt_xdate()
  return figure


def _focus_on_changes(axes, by_account: dict[str, list[BalanceLine]], end: datetime) -> None:
  """Starts the x axis at the first change after opening. Accounts are often
  opened long before they are used, and the quiet period would squeeze every
  change into the right edge. The opening balance stays visible as the level
  the line comes in with."""
  changes = [line.timestamp for lines in by_account.values() for line in lines[1:]]
  if not changes:
    return
  first = min(changes)
  margin = (end - first) * 0.05 or timedelta(hours=1)
  axes.set_xlim(first - margin, end)


def _total_over_time(
  by_account: dict[str, list[BalanceLine]],
) -> tuple[list[datetime], list[float]]:
  """Sum of all accounts at every moment any of them changed."""
  # sorted() is stable: changes of one account at the same moment keep their order.
  changes = sorted(
    (line for lines in by_account.values() for line in lines), key=lambda line: line.timestamp
  )
  current: dict[str, float] = {}
  times: list[datetime] = []
  totals: list[float] = []
  for line in changes:
    timestamp = line.timestamp
    current[line.account_id] = line.balance_converted
    total = round(sum(current.values()), 2)
    # Several changes at the same moment (a transfer) make one point.
    if times and times[-1] == timestamp:
      totals[-1] = total
    else:
      times.append(timestamp)
      totals.append(total)
  return times, totals


def _no_data(axes) -> None:
  axes.text(0.5, 0.5, "No data", ha="center", va="center", transform=axes.transAxes)
  axes.set_axis_off()
