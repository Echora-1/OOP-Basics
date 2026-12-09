import heapq
from collections.abc import Callable
from datetime import datetime
from itertools import count

from .enums import TransactionPriority, TransactionStatus
from .exceptions import InvalidOperationError
from .transaction import Transaction
from .validators import _coerce_enum, _normalize_datetime, _normalize_non_empty_str


class TransactionQueue:
  def __init__(self, clock: Callable[[], datetime] = datetime.now) -> None:
    self._seq = count()
    self._index: dict[str, Transaction] = {}
    self._queue = {
      priority: []
      for priority in TransactionPriority
    }
    self._clock = clock

  def add(
    self,
    transaction: Transaction,
    priority: TransactionPriority | str = TransactionPriority.MEDIUM,
    scheduled_at: datetime | str | None = None
  ) -> None:
    if not isinstance(transaction, Transaction):
      raise InvalidOperationError(
          f"Invalid transaction: expected Transaction, got {type(transaction).__name__}."
      )

    transaction_id = transaction.transaction_id
    if transaction_id in self._index:
      raise InvalidOperationError(
          f"Transaction {transaction_id} is already in the queue."
      )

    if transaction.status != TransactionStatus.PENDING:
      raise InvalidOperationError(
          f"Cannot add transaction '{transaction_id[:8]}' to queue with status "
          f"{transaction.status.value}; only PENDING transactions can be added."
      )

    normalized_priority = _coerce_enum(priority, TransactionPriority, "priority")
    normalized_scheduled_at = (
        self._clock()
        if scheduled_at is None
        else _normalize_datetime(scheduled_at, "scheduled_at")
    )
    seq = next(self._seq)

    self._index[transaction_id] = transaction
    heapq.heappush(
        self._queue[normalized_priority],
        (normalized_scheduled_at, seq, transaction),
    )

  def cancel(self, transaction_id: str) -> None:
    normalized_transaction_id = _normalize_non_empty_str(transaction_id, "transaction_id")
    # pop before cancel(): if the transaction was already finished outside the
    # queue, cancel() raises, but the stale index entry is gone anyway.
    transaction = self._index.pop(normalized_transaction_id, None)
    if transaction is None:
      raise InvalidOperationError(f"Transaction {normalized_transaction_id} not found in the queue.")

    transaction.cancel()

  def pop_ready(self, now: datetime | str | None = None) -> Transaction | None:
    normalized_now = self._clock() if now is None else _normalize_datetime(now, "now")

    for priority in sorted(self._queue, reverse=True):
      heap = self._queue[priority]
      while heap:
        scheduled_at, _, transaction = heap[0]

        # Lazy deletion: drop entries cancelled or finished outside the queue.
        if transaction.status != TransactionStatus.PENDING:
          heapq.heappop(heap)
          self._index.pop(transaction.transaction_id, None)
          continue

        if scheduled_at > normalized_now:
          break

        heapq.heappop(heap)
        del self._index[transaction.transaction_id]
        return transaction

    return None
