from decimal import Decimal

import pytest

from emvqr import QRParseError, build, crc16, parse, validate
from emvqr.cli import main

# Widely published EMVCo example. Its language template covers non-ASCII lengths.
SAMPLE = (
    "00020101021229300012D156000000000510A93FO3230Q31280012D15600000001030812345678"
    "520441115802CN5914BEST TRANSPORT6007BEIJING64200002ZH0104最佳运输0202北京"
    "540523.7253031565502016233030412340603***0708A60086670902ME"
    "91320016A011223344998877070812345678"
    "6304A13A"
)


def make(**changes):
    options = {
        "merchant_accounts": {"26": {"00": "com.example.pay", "01": "123456"}},
        "merchant_name": "Example Store",
        "merchant_city": "Dili",
        "country_code": "TL",
        "currency": "840",
    }
    return build(**(options | changes))


def reseal(body):
    return body + "6304" + crc16(body + "6304")


def test_crc_check_value():
    assert crc16("123456789") == "29B1"


def test_sample_with_unicode():
    assert validate(SAMPLE) == []
    payload = parse(SAMPLE)
    assert payload.merchant_name == "BEST TRANSPORT"
    assert payload.amount == Decimal("23.72")
    assert payload.is_dynamic
    assert [a.id for a in payload.merchant_accounts] == ["29", "31"]
    assert payload.additional_data["store_label"] == "1234"


def test_static_round_trip():
    payload = parse(make())
    assert not payload.is_dynamic
    assert payload.amount is None
    assert payload.merchant_accounts[0].child("01") == "123456"


def test_dynamic_round_trip():
    raw = make(amount=Decimal("25.00"), additional_data={"reference_label": "INV-1"})
    payload = parse(raw)
    assert payload.is_dynamic
    assert payload.get("54") == "25.00"
    assert payload.additional_data == {"reference_label": "INV-1"}


def test_every_single_character_change_is_detected():
    raw = make(amount="25.00")
    for i, char in enumerate(raw):
        changed = raw[:i] + ("1" if char != "1" else "2") + raw[i + 1 :]
        assert validate(changed), f"change at {i} was not detected"


def test_lowercase_crc_is_accepted():
    assert validate(SAMPLE[:-4] + SAMPLE[-4:].lower()) == []


@pytest.mark.parametrize("raw", ["", "00", "0002", "000399", "00a201", "0٠0201", "26040105"])
def test_malformed(raw):
    with pytest.raises(QRParseError):
        parse(raw)
    assert validate(raw)[0].code == "malformed"


def test_unreserved_template_may_be_free_form():
    body = make()[:-8] + "8005hello"
    assert validate(reseal(body)) == []


@pytest.mark.parametrize("id", ["52", "53", "58", "59", "60"])
def test_missing_field(id):
    fields = parse(make()).fields
    body = "".join(f"{f.id}{len(f.value):02d}{f.value}" for f in fields if f.id not in (id, "63"))
    assert [(i.code, i.field) for i in validate(reseal(body))] == [("missing", id)]


def test_duplicate_and_tip_rules():
    base = make()[:-8]
    assert "duplicate" in {i.code for i in validate(reseal(base + "5802TL"))}
    assert {i.code for i in validate(reseal(base + "550202"))} == {"tip"}
    assert validate(reseal(base + "55020256041.50")) == []
    assert {i.code for i in validate(reseal(base + "56041.50"))} == {"tip"}


@pytest.mark.parametrize(
    "changes",
    [
        {"merchant_name": "x" * 26},
        {"merchant_city": "x" * 16},
        {"country_code": "tl"},
        {"currency": "USD"},
        {"merchant_category_code": "12"},
        {"amount": "0"},
        {"amount": "-1"},
        {"amount": "1,50"},
        {"amount": "12345678901234"},
        {"amount": Decimal("NaN")},
        {"merchant_accounts": {}},
        {"merchant_accounts": {"52": "1"}},
        {"merchant_accounts": {"26": {"01": "no-unique-id"}}},
    ],
)
def test_build_rejects_bad_input(changes):
    with pytest.raises(ValueError):
        make(**changes)


def test_build_rejects_float():
    with pytest.raises(TypeError):
        make(amount=1.1)


def test_cli(capsys):
    assert main(["validate", SAMPLE]) == 0
    assert main(["validate", SAMPLE[:-1] + "0"]) == 1
    assert "expected A13A" in capsys.readouterr().err
    assert main(["parse", SAMPLE]) == 0
    assert "最佳运输" in capsys.readouterr().out
    assert main(["parse", "xx"]) == 1
