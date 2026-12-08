"""One-time codes from an authenticator app (RFC 6238, SHA-1, 6 digits, 30 second steps).

The algorithm is a few lines of standard library (RFC test vectors are in the tests); only the
QR picture uses a package (segno, BSD, pure Python). Nothing here touches the database.
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

import segno

STEP_SECONDS = 30
DIGITS = 6
WINDOW = 1  # also accept the step before and after, for clocks that differ a little
RECOVERY_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def new_secret() -> str:
    """A random 160-bit secret, as the base32 text an authenticator app expects."""
    return base64.b32encode(secrets.token_bytes(20)).decode()


def step_at(now: float) -> int:
    return int(now // STEP_SECONDS)


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret.upper())
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def verify(
    secret: str, code: str, now: float | None = None, last_step: int | None = None
) -> int | None:
    """The step the code belongs to, or None. A step at or before `last_step` is refused, so a
    code that was already used (or one older than the last used) cannot be used again."""
    code = "".join(code.split())
    if len(code) != DIGITS or not code.isascii() or not code.isdigit():
        return None
    current = step_at(time.time() if now is None else now)
    found: int | None = None
    for step in range(current - WINDOW, current + WINDOW + 1):  # no early exit: constant work
        if hmac.compare_digest(code_at(secret, step), code) and (
            last_step is None or step > last_step
        ):
            found = step
    return found


def provisioning_uri(secret: str, account: str, issuer: str = "Attainment") -> str:
    """The otpauth link an authenticator app reads (from a QR code, or typed in by hand)."""
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}"


def new_recovery_codes(count: int = 8) -> list[str]:
    def one() -> str:
        text = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
        return f"{text[:5]}-{text[5:]}"

    return [one() for _ in range(count)]


def hash_recovery_code(code: str) -> str:
    """Recovery codes carry 50 bits of randomness, so a fast hash is enough to store them."""
    normal = "".join(ch for ch in code.lower() if ch.isalnum())
    return hashlib.sha256(normal.encode()).hexdigest()


def group_secret(secret: str) -> str:
    """The key in blocks of four, easier to read and type into an app."""
    return " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))


def qr_svg(uri: str) -> str:
    """The set-up link as an inline SVG QR code (made here, nothing is sent anywhere)."""
    return str(segno.make(uri, error="m").svg_inline(scale=5, border=2, dark="#000", light="#fff"))


def clock_offset_seconds(
    secret: str, code: str, now: float | None = None, reach: int = 20
) -> int | None:
    """When a code is right for a step far outside the accepted window, how many seconds the
    other clock is ahead (+) or behind (-) of this server. None when it matches no near step.
    Used only to tell the person their phone or this server's clock is off."""
    code = "".join(code.split())
    current = step_at(time.time() if now is None else now)
    for distance in range(WINDOW + 1, reach + 1):
        for step in (current - distance, current + distance):
            if hmac.compare_digest(code_at(secret, step), code):
                return (step - current) * STEP_SECONDS
    return None
