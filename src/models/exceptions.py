class AccountFrozenError(Exception):
  pass


class AccountClosedError(Exception):
  pass


class InvalidOperationError(Exception):
  pass


class InsufficientFundsError(Exception):
  pass


class TransientError(Exception):
  pass


class RiskBlockedError(InvalidOperationError):
  pass
