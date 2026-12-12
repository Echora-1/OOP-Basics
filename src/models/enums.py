from enum import Enum, IntEnum


class Status(Enum):
  ACTIVE = "ACTIVE"
  FROZEN = "FROZEN"
  CLOSED = "CLOSED"


class Currency(Enum):
  RUB = "RUB"
  USD = "USD"
  EUR = "EUR"
  KZT = "KZT"
  CNY = "CNY"


class ClientStatus(Enum):
  ACTIVE = "ACTIVE"
  BLOCKED = "BLOCKED"


class TransactionType(Enum):
  DEPOSIT = "DEPOSIT"
  WITHDRAWAL = "WITHDRAWAL"
  TRANSFER = "TRANSFER"
  EXTERNAL_TRANSFER = "EXTERNAL_TRANSFER"


class TransactionStatus(Enum):
  PENDING = "PENDING"
  COMPLETED = "COMPLETED"
  REJECTED = "REJECTED"
  CANCELLED = "CANCELLED"


class TransactionPriority(IntEnum):
  LOW = 1
  MEDIUM = 2
  HIGH = 3


class AuditLevel(IntEnum):
  INFO = 10
  WARNING = 20
  ERROR = 30
  CRITICAL = 40


class AuditCategory(Enum):
  TRANSACTION = "TRANSACTION"
  RISK = "RISK"
  SECURITY = "SECURITY"
  AUTH = "AUTH"


class RiskLevel(IntEnum):
  LOW = 1
  MEDIUM = 2
  HIGH = 3
