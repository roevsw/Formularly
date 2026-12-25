"""URL and marker parsing for Formularly equation links."""
from __future__ import annotations

import unittest
from urllib.parse import quote

from _support import isolated_env, make_workdir  # noqa: F401  (ensures package path)

from equation_editor.eqopen.links import (
    ALT_TEXT_PREFIX,
    MARKER_PREFIX,
    SCHEME,
    alt_text,
    build_id_link,
    build_protocol_url,
    build_web_url,
    extract_equation_ids,
    extract_links,
    is_loopback_host,
    marker,
    normalize_base,
    parse_link,
    parse_token_or_link,
)
from equation_editor.eqopen.tokens import TokenCodec, TokenError, generate_key

TOKEN, _ = TokenCodec(generate_key()).mint_open(equation_id="eq_ABC123DEF456")


class TestBuildAndParse(unittest.TestCase):
    def test_protocol_url_round_trip(self):
        url = build_protocol_url(TOKEN)
        self.assertTrue(url.startswith("formularly://open?token=fq1."))
        link = parse_link(url)
        self.assertEqual(link.kind, "protocol")
        self.assertEqual(link.action, "open")
        self.assertEqual(link.token, TOKEN)
        self.assertIsNone(link.equation_id)

    def test_protocol_without_double_slash(self):
        link = parse_link(f"formularly:open?token={TOKEN}")
        self.assertEqual(link.kind, "protocol")
        self.assertEqual(link.token, TOKEN)

    def test_web_url_round_trip_in_fragment_and_query(self):
        for base in ("http://127.0.0.1:8000", "https://localhost:8443/", "http://localhost:8000/app"):
            url = build_web_url(TOKEN, base)
            self.assertIn("#open=" + TOKEN, url)
            link = parse_link(url, local_web=True)
            self.assertEqual(link.kind, "web")
            self.assertEqual(link.token, TOKEN)
            self.assertEqual(link.web_base, normalize_base(base))
        query_url = f"http://127.0.0.1:8000/?open={TOKEN}"
        self.assertEqual(parse_link(query_url, local_web=True).token, TOKEN)
        token_hash = f"http://127.0.0.1:8000/#token={TOKEN}"
        self.assertEqual(parse_link(token_hash, local_web=True).token, TOKEN)

    def test_id_link_round_trip_with_document_and_mode(self):
        url = build_id_link("eq_ABC123DEF456", document=r"C:\Docs\a b.docx", rev=4, mode="window")
        self.assertTrue(url.startswith("formularly://equation/eq_ABC123DEF456?"))
        link = parse_link(url)
        self.assertEqual(link.kind, "id")
        self.assertEqual(link.action, "equation")
        self.assertEqual(link.equation_id, "eq_ABC123DEF456")
        self.assertEqual(link.document, r"C:\Docs\a b.docx")
        self.assertEqual(link.rev, 4)
        self.assertEqual(link.mode, "window")
        self.assertIsNone(link.token)

    def test_open_with_id_query_is_accepted(self):
        link = parse_link("formularly://open?id=eq_ABC123DEF456&rev=2&mode=panel")
        self.assertEqual(link.kind, "id")
        self.assertEqual(link.equation_id, "eq_ABC123DEF456")
        self.assertEqual(link.rev, 2)
        self.assertEqual(link.mode, "panel")

    def test_parse_token_or_link(self):
        self.assertEqual(parse_token_or_link(TOKEN), (TOKEN, None))
        token, link = parse_token_or_link(build_protocol_url(TOKEN))
        self.assertEqual(token, TOKEN)
        self.assertEqual(link.kind, "protocol")
        token, link = parse_token_or_link(build_id_link("eq_ABC123DEF456"))
        self.assertIsNone(token)
        self.assertEqual(link.kind, "id")

    def test_marker_and_alt_text_helpers(self):
        self.assertEqual(marker("eq_ABC123DEF456"), "formularly:eq:eq_ABC123DEF456")
        self.assertEqual(alt_text("eq_ABC123DEF456"), "Formularly equation eq_ABC123DEF456")
        self.assertEqual(ALT_TEXT_PREFIX, "Formularly equation ")
        self.assertEqual(MARKER_PREFIX, "formularly:eq:")
        self.assertEqual(SCHEME, "formularly")
        text = f"see {marker('eq_ABC123DEF456')} and {build_id_link('eq_XYZ123456789')} and {marker('eq_ABC123DEF456')}"
        self.assertEqual(extract_equation_ids(text), ["eq_ABC123DEF456", "eq_XYZ123456789"])
        self.assertEqual(extract_equation_ids("nothing here"), [])

    def test_extract_links_finds_protocol_and_web_links(self):
        proto = build_protocol_url(TOKEN)
        web = build_web_url(TOKEN, "https://localhost:8443")
        text = f"({proto}). Also {web}, and a plain https://example.com link."
        found = extract_links(text)
        self.assertIn(proto, found)
        self.assertIn(web, found)
        self.assertNotIn("https://example.com", found)

    def test_loopback_and_base_normalisation(self):
        for host in ("localhost", "127.0.0.1", "::1", "[::1]", "app.localhost"):
            self.assertTrue(is_loopback_host(host), host)
        for host in ("example.com", "192.168.1.2", "", None):
            self.assertFalse(is_loopback_host(host), host)
        self.assertEqual(normalize_base("https://localhost:8443/"), "https://localhost:8443")
        with self.assertRaises(TokenError):
            normalize_base("ftp://localhost")
        with self.assertRaises(TokenError):
            normalize_base("https://localhost/?x=1")

    def test_rejections(self):
        bad = [
            "",
            "   ",
            "javascript:alert(1)",
            "file:///etc/passwd",
            "data:text/html,<script>alert(1)</script>",
            "formularly://delete?id=eq_ABC123DEF456",
            "formularly://open?token=" + TOKEN + "&extra=1",
            "formularly://open?token=fq1.a",
            "formularly://open?token=" + TOKEN + "&id=eq_ABC123DEF456",
            "formularly://equation/",
            "formularly://equation/a/b",
            "formularly://equation/..%2Fetc",
            "formularly://equation/eq_ABC123DEF456?rev=abc",
            "formularly://equation/eq_ABC123DEF456?mode=fullscreen",
            "formularly://open?token=" + TOKEN + "&token=" + TOKEN,
            "formularly://open?token=" + TOKEN + "&doc=a%0Ab",
            "http://evil.example/#open=" + TOKEN,
            "https://user:pass@localhost:8000/#open=" + TOKEN,
            "http://127.0.0.1:8000/",
            "http://127.0.0.1:8000/#open=notatoken",
            "https://example.com/" + "a" * 5000,
        ]
        for url in bad:
            with self.assertRaises(TokenError, msg=repr(url[:80])):
                parse_link(url, local_web=True)
        # Non-local web links parse when local_web is False.
        self.assertEqual(parse_link("https://formularly.example/app/#open=" + TOKEN).kind, "web")
        with self.assertRaises(TokenError):
            parse_link(None)  # type: ignore[arg-type]

    def test_rejects_control_characters_and_oversize(self):
        with self.assertRaises(TokenError) as ctx:
            parse_link("formularly://open?token=" + TOKEN + "\x00")
        self.assertEqual(ctx.exception.code, "malformed")
        with self.assertRaises(TokenError) as ctx:
            parse_link("formularly://open?token=" + TOKEN + "&doc=" + quote("x" * 5000))
        self.assertEqual(ctx.exception.code, "too_long")


if __name__ == "__main__":
    unittest.main()
