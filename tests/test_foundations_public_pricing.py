"""The public Foundations journey invites applications, without displaying fees."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FoundationsPublicPricingTest(unittest.TestCase):
    def test_public_landing_does_not_expose_price(self):
        page = (ROOT / "foundations.html").read_text()
        self.assertNotRegex(page, re.compile(r"₹|&#8377;|&#x20b9;|\b(?:INR|Rs\.?|USD)\s*\d|32[,\s]?000", re.IGNORECASE))
        self.assertIn('href="/foundations-application"', page)
        self.assertIn("Sushma will personally get in touch", page)
        self.assertIn('id="enrol"', page)

    def test_application_has_no_public_price(self):
        page = (ROOT / "foundations-application.html").read_text()
        self.assertNotRegex(page, r"₹|&#8377;|&#x20b9;|\b(?:INR|Rs\.?|USD)\s*\d|32[,\s]?000")
        self.assertIn('id="foundations-application"', page)
