"""Signing, expiry and field validation for open tokens."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import stat
import time
import unittest

from _support import isolated_env, make_workdir

from equation_editor.eqopen.tokens import (
    OpenToken,
    TokenCodec,
    TokenError,
    b64url_decode,
    b64url_encode,
    generate_key,
    load_or_create_key,
)


def sign_raw(key: bytes, payload: dict) -> str:
    encoded = b64url_encode(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
    signing_input = f"fq1.{encoded}"
    sig = b64url_encode(hmac.new(key, signing_input.encode("ascii"), hashlib.sha256).digest())
    return f"{signing_input}.{sig}"


class TestTokenCodec(unittest.TestCase):
    def setUp(self):
        self.key = generate_key()
        self.codec = TokenCodec(self.key)

    def test_round_trip_carries_every_field(self):
        token, obj = self.codec.mint_open(
            equation_id="eq_ABC123DEF456", document=r"C:\Docs\paper.docx", rev=7,
            mode="window", host="word", action="edit", ttl=120, now=1_700_000_000,
        )
        parsed = self.codec.verify(token, now=1_700_000_010)
        self.assertEqual(parsed, obj)
        self.assertEqual(parsed.equation_id, "eq_ABC123DEF456")
        self.assertEqual(parsed.document, r"C:\Docs\paper.docx")
        self.assertEqual(parsed.rev, 7)
        self.assertEqual(parsed.mode, "window")
        self.assertEqual(parsed.host, "word")
        self.assertEqual(parsed.action, "edit")
        self.assertEqual(parsed.expires_at, 1_700_000_120)
        self.assertTrue(token.startswith("fq1."))
        self.assertEqual(len(token.split(".")), 3)

    def test_uuid_style_id_is_accepted(self):
        token, _ = self.codec.mint_open(equation_id="6f1c2b7e-0a11-4c5d-9e8f-1234567890ab", mode="panel", host="powerpoint")
        self.assertEqual(self.codec.verify(token).equation_id, "6f1c2b7e-0a11-4c5d-9e8f-1234567890ab")

    def test_tampered_payload_and_signature_rejected(self):
        token, _ = self.codec.mint_open(equation_id="eq_ABC123DEF456", mode="panel")
        version, payload, signature = token.split(".")
        data = json.loads(b64url_decode(payload))
        data["id"] = "eq_OTHER0000000"
        bad_payload = b64url_encode(json.dumps(data, sort_keys=True, separators=(",", ":")).encode())
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(f"{version}.{bad_payload}.{signature}")
        self.assertEqual(ctx.exception.code, "bad_signature")
        sig_bytes = bytearray(b64url_decode(signature))
        sig_bytes[0] ^= 0x01
        flipped = b64url_encode(bytes(sig_bytes))
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(f"{version}.{payload}.{flipped}")
        self.assertEqual(ctx.exception.code, "bad_signature")

    def test_wrong_key_rejected(self):
        token, _ = self.codec.mint_open(equation_id="eq_ABC123DEF456")
        other = TokenCodec(generate_key())
        with self.assertRaises(TokenError) as ctx:
            other.verify(token)
        self.assertEqual(ctx.exception.code, "bad_signature")

    def test_rotated_previous_key_still_verifies(self):
        old_key = generate_key()
        old_codec = TokenCodec(old_key)
        token, _ = old_codec.mint_open(equation_id="eq_ABC123DEF456")
        rotated = TokenCodec(generate_key(), previous=[old_key])
        self.assertEqual(rotated.verify(token).equation_id, "eq_ABC123DEF456")
        self.assertEqual(rotated.key_count, 2)
        fresh = TokenCodec(generate_key())
        with self.assertRaises(TokenError):
            fresh.verify(token)

    def test_expiry_boundary(self):
        token, obj = self.codec.mint_open(equation_id="eq_ABC123DEF456", ttl=60, now=1_000)
        self.assertEqual(self.codec.verify(token, now=1_060).equation_id, "eq_ABC123DEF456")
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(token, now=1_061)
        self.assertEqual(ctx.exception.code, "expired")
        # Expiry can be skipped for diagnostics and cancellation.
        self.assertEqual(self.codec.verify(token, now=9_999, check_expiry=False).equation_id, obj.equation_id)

    def test_clock_skew_future_issue_time_rejected(self):
        token, _ = self.codec.mint_open(equation_id="eq_ABC123DEF456", now=10_000, ttl=60)
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(token, now=10_000 - 301)
        self.assertEqual(ctx.exception.code, "not_yet_valid")
        # Within the allowed skew is accepted.
        self.assertEqual(self.codec.verify(token, now=10_000 - 100).equation_id, "eq_ABC123DEF456")

    def test_no_expiry_token(self):
        token, obj = self.codec.mint_open(equation_id="eq_ABC123DEF456", ttl=None, now=500)
        self.assertIsNone(obj.expires_at)
        self.assertEqual(self.codec.verify(token, now=99_999).equation_id, "eq_ABC123DEF456")

    def test_invalid_fields_rejected_at_mint(self):
        bad_ids = ["", "bad id", "../etc", "a/b", "a..b", "x" * 65, "eq_\n1", 12, None]
        for ident in bad_ids:
            with self.assertRaises(TokenError, msg=repr(ident)):
                self.codec.mint_open(equation_id=ident)
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", mode="fullscreen")
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", host="Bad Host")
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", rev=-1)
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", rev=True)
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", document="bad\x01doc")
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", document="x" * 1025)
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", action="delete")
        with self.assertRaises(TokenError):
            self.codec.mint_open(equation_id="eq_ABC123DEF456", ttl=0)

    def test_unknown_payload_field_rejected_even_when_signed(self):
        payload = {"v": 1, "id": "eq_ABC123DEF456", "mode": "panel", "host": "word",
                   "act": "open", "iat": 100, "nonce": "nonce12345678", "extra": "nope"}
        token = sign_raw(self.key, payload)
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(token, now=100)
        self.assertEqual(ctx.exception.code, "invalid_field")

    def test_unsupported_version_and_malformed_forms(self):
        payload = {"v": 2, "id": "eq_ABC123DEF456", "mode": "panel", "host": "word",
                   "act": "open", "iat": 100, "nonce": "nonce12345678"}
        token = sign_raw(self.key, payload)
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify(token, now=100)
        self.assertEqual(ctx.exception.code, "unsupported_version")
        for bad in ["", "abc", "fq1.onlytwo", "fq1..sig", "fq2.a.b", "fq1.a b.c", "fq1.a.b.c", None, 42]:
            with self.assertRaises(TokenError, msg=repr(bad)):
                self.codec.verify(bad)
        with self.assertRaises(TokenError) as ctx:
            self.codec.verify("fq1." + "A" * 5000 + ".sig")
        self.assertEqual(ctx.exception.code, "too_long")

    def test_non_canonical_base64_rejected(self):
        token, _ = self.codec.mint_open(equation_id="eq_ABC123DEF456")
        version, payload, signature = token.split(".")
        with self.assertRaises(TokenError):
            self.codec.verify(f"{version}.{payload}=.{signature}")

    def test_inspect_returns_payload_without_verification(self):
        token, obj = self.codec.mint_open(equation_id="eq_ABC123DEF456", rev=3)
        payload = self.codec.inspect(token)
        self.assertEqual(payload["id"], obj.equation_id)
        self.assertEqual(payload["rev"], 3)

    def test_codec_requires_32_byte_key(self):
        with self.assertRaises(TokenError) as ctx:
            TokenCodec(b"short")
        self.assertEqual(ctx.exception.code, "invalid_key")
        with self.assertRaises(TokenError):
            TokenCodec(generate_key(), previous=[b"x" * 31])


class TestKeyFile(unittest.TestCase):
    def test_key_file_created_once_with_owner_only_permissions(self):
        workdir = make_workdir(self)
        with isolated_env(workdir):
            path = workdir / "config" / "open-token.key"
            first = load_or_create_key()
            self.assertEqual(len(first), 32)
            self.assertTrue(path.exists())
            self.assertEqual(path.read_bytes(), first)
            if os.name != "nt":
                mode = stat.S_IMODE(path.stat().st_mode)
                self.assertEqual(mode, 0o600)
            self.assertEqual(load_or_create_key(), first)
            self.assertEqual(TokenCodec.from_config().verify(TokenCodec.from_config().mint(OpenToken(
                equation_id="eq_ABC123DEF456", issued_at=int(time.time()), nonce="nonce12345678"))).equation_id,
                "eq_ABC123DEF456")

    def test_hex_and_base64_key_files_are_accepted(self):
        workdir = make_workdir(self)
        key = generate_key()
        hex_path = workdir / "hex.key"
        hex_path.write_text(key.hex(), encoding="utf-8")
        self.assertEqual(load_or_create_key(hex_path), key)
        b64_path = workdir / "b64.key"
        b64_path.write_text(base64.urlsafe_b64encode(key).decode("ascii"), encoding="utf-8")
        self.assertEqual(load_or_create_key(b64_path), key)
        bad_path = workdir / "bad.key"
        bad_path.write_text("not a key", encoding="utf-8")
        with self.assertRaises(TokenError) as ctx:
            load_or_create_key(bad_path)
        self.assertEqual(ctx.exception.code, "invalid_key")


if __name__ == "__main__":
    unittest.main()
