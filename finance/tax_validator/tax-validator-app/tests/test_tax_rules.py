"""Run inside the app container: python -m unittest discover -s tests -v"""
import unittest

from pydantic import ValidationError

from tax_rules import StrictInvoice, evaluate_invoice

BASE = dict(
    invoice_id="INV-1", vendor_name="Acme", country_code="DE", tax_type="VAT", category="IT_SERVICES",
    net_amount=1000.0, tax_rate=19.0, tax_amount=190.0, total_amount=1190.0,
)


def invoice(**changes):
    return StrictInvoice(**{**BASE, **changes})


class EvaluateInvoiceTests(unittest.TestCase):
    def test_correct_invoice(self):
        report = evaluate_invoice(invoice(), 19.0)
        self.assertTrue(report.is_valid)
        self.assertEqual(report.expected_tax_amount, 190.0)
        self.assertEqual(report.discrepancies, [])

    def test_wrong_rate_and_amount(self):
        report = evaluate_invoice(invoice(tax_rate=7, tax_amount=70, total_amount=1070), 19.0)
        self.assertFalse(report.is_valid)
        self.assertEqual(len(report.discrepancies), 2)

    def test_wrong_total(self):
        report = evaluate_invoice(invoice(total_amount=1200), 19.0)
        self.assertFalse(report.is_valid)
        self.assertIn("net + tax", report.summary)

    def test_missing_rule_fails(self):
        report = evaluate_invoice(invoice(), None)
        self.assertFalse(report.is_valid)
        self.assertFalse(report.rule_found)
        self.assertIsNone(report.expected_tax_amount)

    def test_tolerance_boundary(self):
        self.assertTrue(evaluate_invoice(invoice(tax_amount=190.02, total_amount=1190.02), 19.0).is_valid)
        self.assertFalse(evaluate_invoice(invoice(tax_amount=190.03, total_amount=1190.03), 19.0).is_valid)

    def test_half_cent_rounds_up(self):
        # 0.50 * 19% = 0.095
        report = evaluate_invoice(invoice(net_amount=0.5, tax_amount=0.1, total_amount=0.6), 19.0)
        self.assertEqual(report.expected_tax_amount, 0.1)

    def test_duplicate_is_only_a_warning(self):
        report = evaluate_invoice(invoice(), 19.0, duplicate=True)
        self.assertTrue(report.is_valid)
        self.assertEqual(len(report.warnings), 1)

    def test_zero_rate_is_a_rule(self):
        report = evaluate_invoice(invoice(tax_rate=0, tax_amount=0, total_amount=1000), 0.0)
        self.assertTrue(report.is_valid and report.rule_found)

    def test_rejects_bad_input(self):
        for bad in ({"net_amount": -1}, {"tax_rate": 101}, {"invoice_id": ""}, {"net_amount": float("nan")}):
            with self.subTest(bad), self.assertRaises(ValidationError):
                invoice(**bad)


if __name__ == "__main__":
    unittest.main()
