import math
from datetime import date, datetime
from enum import Enum
from typing import TypeVar

from .exceptions import InvalidOperationError

EnumT = TypeVar("EnumT", bound=Enum)

def _coerce_enum(value: object, enum_cls: type[EnumT], field_name: str) -> EnumT:
  if isinstance(value, enum_cls):
    return value

  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected {enum_cls.__name__} or str, got {type(value).__name__}."
    )

  cleaned = value.strip()

  for candidate in (cleaned, cleaned.upper()):
    if not candidate:
      continue
    if candidate in enum_cls.__members__:
      return enum_cls[candidate]
    try:
      return enum_cls(candidate)
    except ValueError:
       continue

  raise InvalidOperationError(f"Unsupported {field_name}: {value!r}.")

def _coerce_finite_number(
  value: object,
  field_name: str,
  *,
  allow_zero: bool = True
) -> float:
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise InvalidOperationError(
      f"Invalid {field_name}: expected int or float, got {type(value).__name__}."
    )

  number = float(value)

  if not math.isfinite(number):
    raise InvalidOperationError(
      f"Invalid {field_name}: value must be a finite number, got {value!r}."
    )

  if allow_zero:
    if number < 0:
      raise InvalidOperationError(f"Invalid {field_name}: cannot be negative.")
  else:
    if number <= 0:
      raise InvalidOperationError(f"Invalid {field_name}: must be greater than zero.")

  return number


def _normalize_non_empty_str(value: object, field_name: str) -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )
  cleaned = value.strip()
  if not cleaned:
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty string."
    )
  return cleaned

def _normalize_optional_str(value: object, field_name: str) -> str | None:
  if value is None:
    return None

  if not isinstance(value, str):
    raise InvalidOperationError(
      f"Invalid {field_name}: expected str or None, got {type(value).__name__}."
    )

  cleaned = value.strip()
  return cleaned if cleaned else None

def _ensure_optional_str(value: object, field_name: str) -> str | None:
  # Unlike _normalize_optional_str, keeps the value as is: identifiers are
  # matched by equality, so stripping them would hide records from filters.
  if value is not None and not isinstance(value, str):
    raise InvalidOperationError(
      f"Invalid {field_name}: expected str or None, got {type(value).__name__}."
    )
  return value

def _normalize_phone(value: object, field_name: str = "phone") -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )

  cleaned = value.strip()
  if not cleaned:
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty phone string."
    )

  allowed_chars = set("0123456789+-() ")
  if any(ch not in allowed_chars for ch in cleaned):
    raise InvalidOperationError(
        f"Invalid {field_name}: contains unsupported characters."
    )

  if "+" in cleaned and not cleaned.startswith("+"):
    raise InvalidOperationError(
        f"Invalid {field_name}: '+' is only allowed at the beginning."
    )

  digits_count = sum(ch.isdigit() for ch in cleaned)
  if digits_count < 7 or digits_count > 15:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected between 7 and 15 digits, got {digits_count}."
    )

  return cleaned

def _normalize_email(value: object, field_name: str = "email") -> str:
  if not isinstance(value, str):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected str, got {type(value).__name__}."
    )

  cleaned = value.strip().lower()
  if not cleaned or any(ch.isspace() for ch in cleaned):
    raise InvalidOperationError(
        f"Invalid {field_name}: must be a non-empty string without spaces."
    )

  if cleaned.count("@") != 1:
    raise InvalidOperationError(
        f"Invalid {field_name}: must contain exactly one '@'."
    )

  local_part, domain_part = cleaned.split("@")
  if not local_part or not domain_part:
    raise InvalidOperationError(
        f"Invalid {field_name}: missing local part or domain."
    )

  if (
      "." not in domain_part
      or domain_part.startswith(".")
      or domain_part.endswith(".")
      or ".." in domain_part
  ):
    raise InvalidOperationError(
        f"Invalid {field_name}: invalid domain '{domain_part}'."
    )

  return cleaned


MIN_CLIENT_AGE = 18
MAX_CLIENT_AGE = 130


def _calculate_age(birth_date: date, today: date | None = None) -> int:
  ref = today if today is not None else date.today()
  years = ref.year - birth_date.year
  if (ref.month, ref.day) < (birth_date.month, birth_date.day):
    years -= 1
  return years


def _normalize_birth_date(
    value: object,
    field_name: str = "birth_date",
    today: date | None = None,
) -> date:
  ref = today if today is not None else date.today()

  if isinstance(value, datetime):
    birth_date = value.date()
  elif isinstance(value, date):
    birth_date = value
  elif isinstance(value, str):
    try:
      birth_date = date.fromisoformat(value.strip())
    except ValueError as exc:
      raise InvalidOperationError(
          f"Invalid {field_name}: expected ISO date 'YYYY-MM-DD', got '{value}'."
      ) from exc
  else:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected date or ISO date string, got {type(value).__name__}."
    )

  if birth_date > ref:
    raise InvalidOperationError(
        f"Invalid {field_name}: birth date cannot be in the future."
    )

  age = _calculate_age(birth_date, ref)
  if age > MAX_CLIENT_AGE:
    raise InvalidOperationError(
        f"Invalid {field_name}: unrealistic age ({age})."
    )
  if age < MIN_CLIENT_AGE:
    raise InvalidOperationError(
        f"Invalid {field_name}: client must be at least {MIN_CLIENT_AGE} years old, got {age}."
    )

  return birth_date

def _normalize_datetime(value: object, field_name: str) -> datetime:
  # The project works with naive local time: clocks default to datetime.now()
  # and the bank's night window is checked by the local hour. Aware values are
  # rejected because comparing them with naive ones raises TypeError.
  if isinstance(value, datetime):
    norm_date = value
  elif isinstance(value, str):
    try:
      norm_date = datetime.fromisoformat(value.strip())
    except ValueError as exc:
      raise InvalidOperationError(
          f"Invalid {field_name}: expected ISO 8601 datetime, got '{value}'."
      ) from exc
  else:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected datetime or ISO datetime string, "
        f"got {type(value).__name__}."
    )

  if norm_date.tzinfo is not None:
    raise InvalidOperationError(
        f"Invalid {field_name}: expected naive local time without timezone, "
        f"got {norm_date.isoformat()}."
    )

  return norm_date


def _normalize_pin(pin: str) -> str:
  if not isinstance(pin, str) or isinstance(pin, bool):
    raise InvalidOperationError(
            f"Invalid PIN: expected str, got {type(pin).__name__}."
        )
  cleaned = pin.strip()
  if not cleaned.isdigit() or not (4 <= len(cleaned) <= 6):
    raise InvalidOperationError("PIN must be a string of 4 to 6 digits.")
  return cleaned

InstanceT = TypeVar("InstanceT")

def _ensure_instance(
    value: object,
    expected_cls: type[InstanceT],
    field_name: str,
) -> InstanceT:
  if not isinstance(value, expected_cls):
    raise InvalidOperationError(
        f"Invalid {field_name}: expected {expected_cls.__name__}, "
        f"got {type(value).__name__}."
    )
  return value
