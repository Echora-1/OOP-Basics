import uuid
from datetime import date

from .enums import ClientStatus
from .validators import (
  _calculate_age,
  _coerce_enum,
  _normalize_birth_date,
  _normalize_email,
  _normalize_non_empty_str,
  _normalize_optional_str,
  _normalize_phone,
)


class Client:
  def __init__(
    self,
    first_name: str,
    last_name: str,
    birth_date: date,
    middle_name: str | None = None,
    phone: str = "",
    email: str | None = None,
    client_id: str | None = None,
    status: ClientStatus | str = ClientStatus.ACTIVE
  ) -> None:
    self._client_id = client_id if client_id else uuid.uuid4().hex[:8]
    self.first_name = _normalize_non_empty_str(first_name, "first_name")
    self.last_name = _normalize_non_empty_str(last_name, "last_name")
    self.birth_date = _normalize_birth_date(birth_date)
    self.middle_name = _normalize_optional_str(middle_name, "middle_name")
    self.phone = _normalize_phone(phone)
    self.email = None if email is None else _normalize_email(email)
    self._status = _coerce_enum(status, ClientStatus, "status")
    self._account_ids: list[str] = []

  # id, status and accounts are read-only outside: only the bank changes them,
  # otherwise "client.status = ACTIVE" would undo a PIN lockout.
  @property
  def client_id(self) -> str:
    return self._client_id

  @property
  def status(self) -> ClientStatus:
    return self._status

  @property
  def account_ids(self) -> tuple[str, ...]:
    return tuple(self._account_ids)

  def _set_status(self, status: ClientStatus) -> None:
    self._status = _coerce_enum(status, ClientStatus, "status")

  def _add_account_id(self, account_id: str) -> None:
    if account_id not in self._account_ids:
      self._account_ids.append(account_id)

  @property
  def age(self) -> int:
    return _calculate_age(self.birth_date)

  @property
  def full_name(self) -> str:
    parts = [self.last_name, self.first_name]
    if self.middle_name:
      parts.append(self.middle_name)
    return " ".join(parts)

  def __str__(self) -> str:
    return f"Client({self.client_id}: {self.full_name}, {self.status.value})"
