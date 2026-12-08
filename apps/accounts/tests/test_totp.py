"""The one-time code algorithm: the RFC 6238 vectors, the time window and replay."""

import base64

import pytest

from apps.accounts import totp

pytestmark = [pytest.mark.unit]

RFC_SECRET = base64.b32encode(b"12345678901234567890").decode()


@pytest.mark.parametrize(
    ("moment", "code"),
    [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (2000000000, "279037")],
)
def test_the_rfc_6238_test_vectors(moment: int, code: str) -> None:
    assert totp.code_at(RFC_SECRET, totp.step_at(moment)) == code


def test_a_code_is_accepted_a_step_either_side_but_not_further() -> None:
    now = 1_000_000_000.0
    step = totp.step_at(now)
    for offset, ok in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
        code = totp.code_at(RFC_SECRET, step + offset)
        assert (totp.verify(RFC_SECRET, code, now) == step + offset) is ok


def test_a_used_step_cannot_be_used_again() -> None:
    now = 1_000_000_000.0
    code = totp.code_at(RFC_SECRET, totp.step_at(now))
    used = totp.verify(RFC_SECRET, code, now)
    assert used is not None
    assert totp.verify(RFC_SECRET, code, now, last_step=used) is None
    older = totp.code_at(RFC_SECRET, used - 1)
    assert totp.verify(RFC_SECRET, older, now, last_step=used) is None


@pytest.mark.parametrize(
    "bad", ["", "12345", "1234567", "abcdef", "12 34 5", "١٢٣٤٥٦", "12345\n6x"]
)
def test_anything_that_is_not_six_digits_is_refused(bad: str) -> None:
    assert totp.verify(RFC_SECRET, bad, 59) is None


def test_spaces_in_a_typed_code_are_ignored() -> None:
    assert totp.verify(RFC_SECRET, "287 082", 59) is not None


def test_secrets_are_random_and_valid_base32() -> None:
    first, second = totp.new_secret(), totp.new_secret()
    assert first != second and len(first) == 32
    totp.code_at(first, 1)


def test_the_provisioning_link_names_the_account_and_the_secret() -> None:
    uri = totp.provisioning_uri("ABCDEFGH", "a.iqac")
    assert uri.startswith("otpauth://totp/Attainment%3Aa.iqac?secret=ABCDEFGH&issuer=Attainment")


def test_recovery_codes_are_distinct_and_hash_the_same_however_typed() -> None:
    codes = totp.new_recovery_codes()
    assert len(set(codes)) == 8 and all(len(c) == 11 and c[5] == "-" for c in codes)
    assert totp.hash_recovery_code(codes[0]) == totp.hash_recovery_code(
        codes[0].upper().replace("-", " ")
    )
    assert totp.hash_recovery_code(codes[0]) != totp.hash_recovery_code(codes[1])


def test_group_secret_in_blocks_of_four() -> None:
    assert totp.group_secret("ABCDEFGHIJ") == "ABCD EFGH IJ"


def test_qr_is_an_inline_svg_without_scripts() -> None:
    svg = totp.qr_svg(totp.provisioning_uri(totp.new_secret(), "a.iqac"))
    assert svg.startswith("<svg") and "<script" not in svg


def test_clock_offset_reports_a_phone_that_is_ahead_or_behind() -> None:
    secret, now = totp.new_secret(), 1_000_000.0
    step = totp.step_at(now)
    assert totp.clock_offset_seconds(secret, totp.code_at(secret, step + 5), now) == 150
    assert totp.clock_offset_seconds(secret, totp.code_at(secret, step - 4), now) == -120
    assert totp.clock_offset_seconds(secret, totp.code_at(secret, step + 1), now) is None
    assert totp.clock_offset_seconds(secret, "000000", now) in (None, *range(-600, 601, 30))
