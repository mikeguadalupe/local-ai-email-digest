#!/usr/bin/env python3
"""Unit tests for classification JSON validation and redaction.

Uses fake people and addresses only. No real mail, no network.
"""

from __future__ import annotations

import json
import logging
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sorter  # noqa: E402


FAKE_TERMS = [
    "Jane Q. Public",
    "jane.public@example.com",
    "100 Example Road",
    "555-555-0199",
]


class ValidateClassificationTests(unittest.TestCase):
    def test_valid_object(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "needs-reply",
                "action": "reply",
                "reason": "A person asked a question.",
                "confidence": 0.82,
            }
        )
        self.assertEqual(got["category"], "needs-reply")
        self.assertEqual(got["action"], "reply")
        self.assertEqual(got["reason"], "A person asked a question.")
        self.assertAlmostEqual(got["confidence"], 0.82)

    def test_valid_json_string(self) -> None:
        payload = json.dumps(
            {
                "category": "bills/receipts",
                "action": "pay",
                "reason": "Utility invoice.",
                "confidence": 1,
            }
        )
        got = sorter.validate_classification(payload)
        self.assertEqual(got["category"], "bills/receipts")
        self.assertEqual(got["action"], "pay")
        self.assertAlmostEqual(got["confidence"], 1.0)

    def test_markdown_fenced_json(self) -> None:
        payload = """```json
{"category": "orders/shipping", "action": "archive", "reason": "Tracking update.", "confidence": 0.7}
```"""
        got = sorter.validate_classification(payload)
        self.assertEqual(got["category"], "orders/shipping")
        self.assertEqual(got["action"], "archive")

    def test_category_aliases(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "Security_Alerts",
                "action": "Archive",
                "reason": "New sign-in.",
                "confidence": 0.5,
            }
        )
        self.assertEqual(got["category"], "security alerts")
        self.assertEqual(got["action"], "archive")

    def test_forward_action_alias(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "personal",
                "action": "forward to workspace",
                "reason": "Looks work-related.",
                "confidence": 0.4,
            }
        )
        self.assertEqual(got["action"], "forward to Workspace business email")

    def test_invalid_category_falls_back(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "spam",
                "action": "archive",
                "reason": "Nope.",
                "confidence": 0.9,
            }
        )
        self.assertEqual(got["category"], "needs-review")
        self.assertEqual(got["action"], "review")
        self.assertEqual(got["confidence"], 0.0)

    def test_invalid_action_falls_back(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "promos",
                "action": "delete",
                "reason": "Sale mail.",
                "confidence": 0.9,
            }
        )
        self.assertEqual(got, sorter.FALLBACK)

    def test_missing_keys_fall_back(self) -> None:
        got = sorter.validate_classification({"category": "promos"})
        self.assertEqual(got["category"], "needs-review")

    def test_not_json_falls_back(self) -> None:
        got = sorter.validate_classification("sure, this is marketing")
        self.assertEqual(got["category"], "needs-review")
        self.assertEqual(got["action"], "review")

    def test_empty_and_none_fall_back(self) -> None:
        self.assertEqual(sorter.validate_classification(""), sorter.FALLBACK)
        self.assertEqual(sorter.validate_classification(None), sorter.FALLBACK)
        self.assertEqual(sorter.validate_classification([1, 2, 3])["category"], "needs-review")

    def test_non_numeric_confidence_falls_back(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "promos",
                "action": "unsubscribe",
                "reason": "Sale.",
                "confidence": "high",
            }
        )
        self.assertEqual(got["category"], "needs-review")

    def test_confidence_is_clamped(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "promos",
                "action": "unsubscribe",
                "reason": "Sale.",
                "confidence": 5,
            }
        )
        self.assertEqual(got["category"], "promos")
        self.assertAlmostEqual(got["confidence"], 1.0)

    def test_empty_reason_is_filled_not_rejected(self) -> None:
        got = sorter.validate_classification(
            {
                "category": "personal",
                "action": "archive",
                "reason": "",
                "confidence": 0.2,
            }
        )
        self.assertEqual(got["category"], "personal")
        self.assertEqual(got["reason"], "no reason given")


class RedactionTests(unittest.TestCase):
    def test_case_insensitive_name_and_email(self) -> None:
        text = "From Jane Q. Public <JANE.PUBLIC@EXAMPLE.COM> about 100 Example Road"
        out = sorter.redact_text(text, FAKE_TERMS)
        self.assertNotIn("Jane", out)
        self.assertNotIn("jane.public", out.lower())
        self.assertNotIn("100 Example Road", out)
        self.assertEqual(out.count("[REDACTED]"), 3)
        self.assertIn("about", out)

    def test_phone_and_repeated_terms(self) -> None:
        text = "Call 555-555-0199 or 555-555-0199"
        out = sorter.redact_text(text, FAKE_TERMS)
        self.assertNotIn("555-555-0199", out)
        self.assertEqual(out, "Call [REDACTED] or [REDACTED]")

    def test_digest_row_is_scrubbed(self) -> None:
        headers = {
            "from": "Jane Q. Public <jane.public@example.com>",
            "subject": "Dinner at 100 Example Road",
            "date": "Sat, 5 Dec 2026 18:00:00 -0600",
        }
        classification = {
            "category": "needs-reply",
            "action": "reply",
            "reason": "Jane Q. Public asked about 555-555-0199",
            "confidence": 0.8,
            "via": "ollama",
        }
        from datetime import datetime
        from zoneinfo import ZoneInfo

        row = sorter.build_row(
            uid=42,
            headers=headers,
            classification=classification,
            terms=FAKE_TERMS,
            now=datetime(2026, 12, 6, 7, 0, tzinfo=ZoneInfo("America/Chicago")),
        )
        blob = json.dumps(row)
        self.assertNotIn("Jane", blob)
        self.assertNotIn("jane.public", blob.lower())
        self.assertNotIn("100 Example", blob)
        self.assertNotIn("555-555-0199", blob)
        self.assertIn("[REDACTED]", row["from_display"])
        self.assertIn("[REDACTED]", row["subject"])
        self.assertIn("[REDACTED]", row["reason"])

    def test_log_filter_scrubs_and_logs_have_no_body(self) -> None:
        records: list[str] = []

        class Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                records.append(self.format(record))

        logger = logging.getLogger("sorter-test-redact")
        logger.handlers.clear()
        logger.setLevel(logging.INFO)
        logger.propagate = False
        handler = Capture()
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler.addFilter(sorter.RedactingFilter(FAKE_TERMS))
        logger.addHandler(handler)
        # What the sorter logs: uid, date, category, action, subject. Never a body.
        logger.info(
            "uid=%s date=%s category=%s action=%s via=%s subject=%s",
            99,
            "Dec 5 18:00",
            "personal",
            "archive",
            "rules",
            "Letter from Jane Q. Public",
        )
        # Even if a body were passed by mistake, the filter must scrub it.
        logger.info("body was: Jane Q. Public wrote a long note")
        self.assertEqual(len(records), 2)
        self.assertIn("uid=99", records[0])
        self.assertIn("[REDACTED]", records[0])
        self.assertNotIn("Jane", records[0])
        self.assertNotIn("Jane", records[1])
        self.assertNotIn("Q. Public", records[1])

    def test_load_redact_terms_from_example_style_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "redact.yml"
            path.write_text(
                "names:\n  - Jane Q. Public\naddresses:\n  - jane.public@example.com\n",
                encoding="utf-8",
            )
            terms = sorter.load_redact_terms(path)
            self.assertEqual(set(terms), {"Jane Q. Public", "jane.public@example.com"})
            self.assertGreaterEqual(len(terms[0]), len(terms[-1]))


class RuleMatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rules = [
            {
                "category": "orders/shipping",
                "action": "archive",
                "domains": ["amazon.com", "ups.com"],
                "addresses": [],
                "subject_keywords": [],
            },
            {
                "category": "security alerts",
                "action": "archive",
                "domains": ["accounts.google.com"],
                "addresses": ["no-reply@accounts.google.com"],
                "subject_keywords": ["security alert"],
            },
        ]

    def test_subdomain_and_address(self) -> None:
        hit = sorter.match_rules(
            "Amazon <shipment-tracking@marketplace.amazon.com>",
            "Your package shipped",
            self.rules,
        )
        self.assertIsNotNone(hit)
        self.assertEqual(hit["category"], "orders/shipping")
        self.assertEqual(hit["via"], "rules")

    def test_unrelated_sender_is_none(self) -> None:
        self.assertIsNone(
            sorter.match_rules("Pat Friend <pat@example.net>", "Lunch tomorrow?", self.rules)
        )

    def test_list_unsubscribe_promo_vs_renewal(self) -> None:
        promo = sorter.match_list_unsubscribe(
            {"list-unsubscribe": "<mailto:unsub@example.com>", "subject": "This week's deals"},
            "Save 20% this weekend only",
        )
        self.assertEqual(promo["category"], "promos")
        renewal = sorter.match_list_unsubscribe(
            {"list-unsubscribe": "<mailto:unsub@example.com>", "subject": "Your receipt for renewal"},
            "You were billed $9.99",
        )
        self.assertEqual(renewal["category"], "subscriptions")

    def test_known_merchant_wins_over_list_unsubscribe(self) -> None:
        # Caller applies match_rules first, then List-Unsubscribe.
        hit = sorter.match_rules(
            "UPS <auto-notify@ups.com>",
            "Delivery notification",
            self.rules,
        )
        self.assertEqual(hit["category"], "orders/shipping")


class NtfySafetyTests(unittest.TestCase):
    def test_ntfy_sh_is_blocked(self) -> None:
        self.assertTrue(sorter.ntfy_url_is_blocked("https://ntfy.sh/forge-digest"))
        self.assertTrue(sorter.ntfy_url_is_blocked("http://ntfy.sh"))
        self.assertFalse(sorter.ntfy_url_is_blocked("http://100.64.0.10:8781"))
        self.assertFalse(sorter.ntfy_url_is_blocked("http://ntfy:8080"))
        self.assertFalse(sorter.ntfy_url_is_blocked(""))


class ImapGuardTests(unittest.TestCase):
    def test_wrapper_rejects_writes_and_select(self) -> None:
        class Fake:
            def login(self, *a, **k):
                return ("OK", [b""])

        ro = sorter.ReadOnlyIMAP(Fake())
        with self.assertRaises(RuntimeError):
            ro.store("1", "+FLAGS", "\\Seen")
        with self.assertRaises(RuntimeError):
            ro.append("INBOX", None, None, b"x")
        with self.assertRaises(RuntimeError):
            ro.expunge()
        with self.assertRaises(RuntimeError):
            ro.copy("1", "Archive")
        with self.assertRaises(RuntimeError):
            ro.uid_search("STORE", "1", "+FLAGS", "\\Seen")
        with self.assertRaises(RuntimeError):
            ro._guard("UID FETCH 1 (BODY[TEXT])")
        # BODY.PEEK is allowed through the guard.
        ro._guard("UID FETCH 1 (BODY.PEEK[TEXT]<0.7999>)")


class DigestFooterTests(unittest.TestCase):
    def _render(self, digest_url=""):
        from datetime import date, datetime
        from zoneinfo import ZoneInfo

        return sorter.render_digest(
            date(2026, 12, 14),
            [],
            datetime(2026, 12, 14, 7, 0, tzinfo=ZoneInfo("America/Chicago")),
            "qwen3:8b",
            digest_url=digest_url,
        )

    def test_footer_link_omitted_when_digest_url_unset(self) -> None:
        md, page = self._render()
        self.assertNotIn("Open this folder on the tailnet", md)
        self.assertNotIn("Open on the tailnet", page)
        self.assertNotIn("href='http", page)
        self.assertIn("Classified by local rules and qwen3:8b (thinking off).", md)

    def test_footer_link_uses_digest_url(self) -> None:
        url = "http://100.64.0.10:8780/"  # CGNAT example, not a real host
        md, page = self._render(url)
        self.assertIn(f"Open this folder on the tailnet: {url}", md)
        self.assertIn(f"<a href='{url}'>{url}</a>", page)

    def test_footer_link_is_html_escaped(self) -> None:
        _md, page = self._render("http://100.64.0.10:8780/?a=1&b='x'")
        self.assertNotIn("b='x'", page)
        self.assertIn("&#x27;x&#x27;", page)


class IndexPageTests(unittest.TestCase):
    def test_index_title_is_generic(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            from datetime import date

            sorter.write_index(Path(tmp), [date(2026, 12, 14)], date(2026, 12, 14))
            page = (Path(tmp) / "index.html").read_text(encoding="utf-8")
        self.assertIn("<h1>Email digests</h1>", page)


if __name__ == "__main__":
    unittest.main()
