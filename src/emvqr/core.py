"""TLV parsing, validation and building.

Every data object is ``ID (2 digits) + length (2 digits) + value``. Lengths count
characters, while the CRC is calculated over the UTF-8 bytes of the payload.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

FIELD_NAMES = {
    "00": "payload_format_indicator",
    "01": "point_of_initiation",
    "52": "merchant_category_code",
    "53": "currency",
    "54": "amount",
    "55": "tip_indicator",
    "56": "tip_fixed",
    "57": "tip_percentage",
    "58": "country_code",
    "59": "merchant_name",
    "60": "merchant_city",
    "61": "postal_code",
    "62": "additional_data",
    "63": "crc",
    "64": "language_template",
}

ADDITIONAL_DATA = {
    "bill_number": "01",
    "mobile_number": "02",
    "store_label": "03",
    "loyalty_number": "04",
    "reference_label": "05",
    "customer_label": "06",
    "terminal_label": "07",
    "purpose": "08",
    "consumer_data_request": "09",
}

_MANDATORY = ("52", "53", "58", "59", "60")
_AMOUNT = re.compile(r"(?=.{1,13}\Z)[0-9]+(\.[0-9]*)?")
_PERCENTAGE = re.compile(r"[0-9]{1,2}(\.[0-9]{0,2})?")
_DIGITS = re.compile(r"[0-9]{2}")


class QRParseError(ValueError):
    """The payload is not well-formed TLV."""


@dataclass(frozen=True)
class Field:
    """One data object. ``children`` is filled for template fields."""

    id: str
    value: str
    children: tuple[Field, ...] = ()

    @property
    def name(self) -> str:
        if self.id in FIELD_NAMES:
            return FIELD_NAMES[self.id]
        number = int(self.id)
        if 2 <= number <= 51:
            return "merchant_account"
        return "unreserved_template" if number >= 80 else "reserved"

    def child(self, id: str) -> str | None:
        """Value of the nested field with this ID, or None."""
        return next((c.value for c in self.children if c.id == id), None)


@dataclass(frozen=True)
class Issue:
    """A rule that the payload breaks. ``field`` is None for payload-wide rules."""

    code: str
    message: str
    field: str | None = None


@dataclass(frozen=True)
class Payload:
    raw: str
    fields: tuple[Field, ...]

    def get(self, id: str) -> str | None:
        """Value of the first top-level field with this ID, or None."""
        return next((f.value for f in self.fields if f.id == id), None)

    @property
    def is_dynamic(self) -> bool:
        return self.get("01") == "12"

    @property
    def merchant_name(self) -> str | None:
        return self.get("59")

    @property
    def merchant_city(self) -> str | None:
        return self.get("60")

    @property
    def currency(self) -> str | None:
        """ISO 4217 numeric code, for example ``840`` for USD."""
        return self.get("53")

    @property
    def amount(self) -> Decimal | None:
        """Amount as Decimal; None when it is absent or malformed."""
        value = self.get("54")
        return Decimal(value) if value and _AMOUNT.fullmatch(value) else None

    @property
    def merchant_accounts(self) -> tuple[Field, ...]:
        return tuple(f for f in self.fields if f.name == "merchant_account")

    @property
    def additional_data(self) -> dict[str, str]:
        names = {v: k for k, v in ADDITIONAL_DATA.items()}
        for field in self.fields:
            if field.id == "62":
                return {names.get(c.id, c.id): c.value for c in field.children}
        return {}


def crc16(data: str) -> str:
    """CRC-16 (polynomial 0x1021, initial value 0xFFFF) as four uppercase hex digits."""
    crc = 0xFFFF
    for byte in data.encode("utf-8"):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _is_template(id: str) -> bool:
    number = int(id)
    return 26 <= number <= 51 or number in (62, 64) or number >= 80


def _parse_tlv(data: str, where: str = "payload") -> list[tuple[str, str]]:
    items = []
    pos = 0
    while pos < len(data):
        id, length = data[pos : pos + 2], data[pos + 2 : pos + 4]
        if not _DIGITS.fullmatch(id) or not _DIGITS.fullmatch(length):
            raise QRParseError(f"{where}: expected ID and length digits at position {pos}")
        end = pos + 4 + int(length)
        if end > len(data):
            raise QRParseError(f"{where}: field {id} is longer than the remaining data")
        items.append((id, data[pos + 4 : end]))
        pos = end
    return items


def parse(raw: str) -> Payload:
    """Split a payload into fields. Raises QRParseError if it is not well-formed.

    Parsing does not check the CRC or the business rules: use :func:`validate`.
    """
    if not raw:
        raise QRParseError("payload is empty")
    fields = []
    for id, value in _parse_tlv(raw):
        children: tuple[Field, ...] = ()
        if _is_template(id):
            try:
                children = tuple(Field(i, v) for i, v in _parse_tlv(value, f"field {id}"))
            except QRParseError:
                # IDs 80-99 are unreserved, so their content may be free-form.
                if int(id) < 80:
                    raise
        fields.append(Field(id, value, children))
    return Payload(raw, tuple(fields))


def _check_value(id: str, value: str) -> str | None:
    """Reason why the value is wrong for this field, or None."""
    if not value:
        return "must not be empty"
    limits = {"59": 25, "60": 15, "61": 10, "62": 99, "64": 99}
    if id in limits and len(value) > limits[id]:
        return f"must be at most {limits[id]} characters"
    patterns = {
        "01": (r"1[12]", "must be 11 (static) or 12 (dynamic)"),
        "52": (r"[0-9]{4}", "must be 4 digits"),
        "53": (r"[0-9]{3}", "must be a 3-digit ISO 4217 numeric code"),
        "55": (r"0[123]", "must be 01, 02 or 03"),
        "58": (r"[A-Z]{2}", "must be a 2-letter ISO 3166-1 code in uppercase"),
    }
    if id in patterns and not re.fullmatch(patterns[id][0], value):
        return patterns[id][1]
    if id in ("54", "56") and (not _AMOUNT.fullmatch(value) or Decimal(value) == 0):
        return "must be a positive number of at most 13 characters, with '.' as decimal mark"
    if id == "57" and (not _PERCENTAGE.fullmatch(value) or Decimal(value) == 0):
        return "must be a percentage from 00.01 to 99.99"
    return None


def validate(raw: str) -> list[Issue]:
    """Return every rule that the payload breaks. An empty list means valid.

    A valid payload is well-formed. It is not proof that the merchant is genuine.
    """
    try:
        payload = parse(raw)
    except QRParseError as error:
        return [Issue("malformed", str(error))]

    issues: list[Issue] = []
    ids = [f.id for f in payload.fields]

    for id in sorted({i for i in ids if ids.count(i) > 1}):
        issues.append(Issue("duplicate", f"field {id} appears more than once", id))
    if payload.fields[0].id != "00" or payload.fields[0].value != "01":
        issues.append(Issue("format", "payload must start with 000201", "00"))
    for id in _MANDATORY:
        if id not in ids:
            issues.append(Issue("missing", f"field {id} ({FIELD_NAMES[id]}) is required", id))
    if not payload.merchant_accounts:
        issues.append(Issue("missing", "at least one merchant account (02-51) is required"))

    for field in payload.fields:
        reason = _check_value(field.id, field.value)
        if reason:
            issues.append(Issue("value", f"field {field.id} ({field.name}) {reason}", field.id))
        if 26 <= int(field.id) <= 51 and not field.child("00"):
            issues.append(
                Issue("value", f"field {field.id} needs a globally unique ID in 00", field.id)
            )

    tip = payload.get("55")
    for id, indicator in (("56", "02"), ("57", "03")):
        if (id in ids) != (tip == indicator):
            issues.append(Issue("tip", f"field {id} must be present only if 55 is {indicator}", id))

    if payload.fields[-1].id != "63" or len(payload.fields[-1].value) != 4:
        issues.append(Issue("crc", "payload must end with a 4-character CRC (field 63)", "63"))
    else:
        expected = crc16(raw[:-4])
        if raw[-4:].upper() != expected:
            issues.append(Issue("crc", f"CRC is {raw[-4:]}, expected {expected}", "63"))
    return issues


def _tlv(id: str, value: str) -> str:
    if not _DIGITS.fullmatch(id):
        raise ValueError(f"field ID must be 2 digits, got {id!r}")
    if not 1 <= len(value) <= 99:
        raise ValueError(f"field {id} must have 1 to 99 characters, got {len(value)}")
    return f"{id}{len(value):02d}{value}"


def build(
    *,
    merchant_accounts: Mapping[str, str | Mapping[str, str]],
    merchant_name: str,
    merchant_city: str,
    country_code: str,
    currency: str,
    merchant_category_code: str = "0000",
    amount: Decimal | str | int | None = None,
    postal_code: str | None = None,
    dynamic: bool | None = None,
    additional_data: Mapping[str, str] | None = None,
) -> str:
    """Build a payload with its CRC. Raises ValueError if the result is not valid.

    ``merchant_accounts`` maps an ID (02-51) to a string, or to its nested fields.
    ``dynamic`` defaults to True when an amount is given.
    """
    if isinstance(amount, float):
        raise TypeError("amount must be Decimal, str or int, because float loses precision")
    for id in merchant_accounts:
        if not _DIGITS.fullmatch(id) or not 2 <= int(id) <= 51:
            raise ValueError(f"merchant account ID must be 02 to 51, got {id!r}")

    if dynamic is None:
        dynamic = amount is not None
    parts = [_tlv("00", "01"), _tlv("01", "12" if dynamic else "11")]
    for id, account in sorted(merchant_accounts.items()):
        if not isinstance(account, str):
            account = "".join(_tlv(i, v) for i, v in sorted(account.items()))
        parts.append(_tlv(id, account))
    parts += [_tlv("52", merchant_category_code), _tlv("53", currency)]
    if amount is not None:
        parts.append(
            _tlv("54", format(amount, "f") if isinstance(amount, Decimal) else str(amount))
        )
    parts += [_tlv("58", country_code), _tlv("59", merchant_name), _tlv("60", merchant_city)]
    if postal_code:
        parts.append(_tlv("61", postal_code))
    if additional_data:
        nested = {ADDITIONAL_DATA.get(k, k): v for k, v in additional_data.items()}
        parts.append(_tlv("62", "".join(_tlv(i, v) for i, v in sorted(nested.items()))))

    body = "".join(parts) + "6304"
    raw = body + crc16(body)
    issues = validate(raw)
    if issues:
        raise ValueError("; ".join(i.message for i in issues))
    return raw
