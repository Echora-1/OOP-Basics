from collections.abc import Mapping
from types import MappingProxyType

from .enums import Currency
from .exceptions import InvalidOperationError
from .validators import _coerce_enum, _coerce_finite_number

# MappingProxyType makes the shared default read-only.
DEFAULT_RATES: Mapping[Currency, float] = MappingProxyType({
    Currency.USD: 1.0,
    Currency.RUB: 77.5,
    Currency.EUR: 0.86,
    Currency.KZT: 510.0,
    Currency.CNY: 7.07,
})


def _normalize_rates(
    rates: object, base_currency: Currency
) -> dict[Currency, float]:
  if not isinstance(rates, Mapping):
    raise InvalidOperationError(
      f"Invalid rates: expected mapping, got {type(rates).__name__}."
    )

  normalized_rates: dict[Currency, float] = {}

  for currency, rate in rates.items():
    normalized_currency = _coerce_enum(currency, Currency, "currency")
    normalized_rate = _coerce_finite_number(rate, "rate", allow_zero=False)
    normalized_rates[normalized_currency] = normalized_rate

  missing = [
      currency.value for currency in Currency if currency not in normalized_rates
  ]
  if missing:
    raise InvalidOperationError(
      f"Missing rates for currencies: {', '.join(missing)}."
    )

  base_rate = normalized_rates[base_currency]
  if base_rate != 1.0:
    raise InvalidOperationError(
      f"Base currency {base_currency.value} must have rate 1.0, got {base_rate}."
    )

  return normalized_rates


class CurrencyConverter:
  def __init__(
    self,
    rates: Mapping[Currency, float] | Mapping[str, float] = DEFAULT_RATES,
    base_currency: Currency | str = Currency.USD
  ) -> None:
    self._base_currency = _coerce_enum(base_currency, Currency, "base_currency")
    self._rates = _normalize_rates(rates, self.base_currency)

  @property
  def base_currency(self) -> Currency:
    return self._base_currency

  @property
  def rates(self) -> dict[Currency, float]:
    return dict(self._rates)

  def get_rate(self, from_currency: Currency | str, to_currency: Currency | str) -> float:
    normalized_from_cur = _coerce_enum(from_currency, Currency, "from_currency")
    normalized_to_cur = _coerce_enum(to_currency, Currency, "to_currency")

    from_rate = self._rates[normalized_from_cur]
    to_rate = self._rates[normalized_to_cur]

    return to_rate / from_rate

  def convert(self, amount: float, from_currency: Currency | str, to_currency: Currency | str) -> float:
    normalized_amount = _coerce_finite_number(amount, "amount")
    rate = self.get_rate(from_currency, to_currency)
    return round(normalized_amount * rate, 2)
