# emvqr-kit

Parse, validate and build merchant-presented payment QR payloads that follow the
EMV® QR Code Specification for Payment Systems (Merchant-Presented Mode). Many
national QR schemes are based on this format.

- No runtime dependencies, fully typed, Python 3.10+
- Validation returns **every** problem, not only the first one
- Handles non-ASCII merchant names correctly (length in characters, CRC in UTF-8 bytes)
- Refuses `float` amounts

This library works with the QR **text**. To read or draw the image, combine it with a
QR image library.

## Install

```bash
pip install emvqr-kit
```

## Use

```python
from decimal import Decimal
from emvqr import build, parse, validate

raw = build(
    merchant_accounts={"26": {"00": "com.example.pay", "01": "123456"}},
    merchant_name="Example Store",
    merchant_city="Dili",
    country_code="TL",
    currency="840",  # ISO 4217 numeric: USD
    amount=Decimal("25.00"),  # leave out for a static QR
    additional_data={"reference_label": "INV-1"},
)

for issue in validate(raw):  # empty list means valid
    print(issue.code, issue.field, issue.message)

qr = parse(raw)
qr.merchant_name  # 'Example Store'
qr.amount  # Decimal('25.00')
qr.merchant_accounts[0].child("01")  # '123456'
```

Command line:

```bash
emvqr validate "000201..."   # exit code 0 if valid, 1 if not
emvqr parse "000201..."      # fields as JSON
```

## What is checked

TLV structure, required fields, duplicates, field formats and lengths, tip rules,
the unique ID in merchant account templates, and the CRC.

Not checked: rules that belong to one national scheme, and whether currency, country
or category codes are actually assigned.

> **A valid QR is not a trustworthy QR.** The CRC detects typing and scanning errors.
> Anyone can calculate it, so it gives no protection against fraud. Always confirm the
> merchant with your payment provider.

## Develop

```bash
pip install -e ".[dev]"
pytest
ruff check .
```

Bug reports with a payload that fails are very welcome. Please replace real merchant
and account data first.

## License

MIT. EMV® is a registered trademark of EMVCo, LLC. This project is not affiliated
with or endorsed by EMVCo.
