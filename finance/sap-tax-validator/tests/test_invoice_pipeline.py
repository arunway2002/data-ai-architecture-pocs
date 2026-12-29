"""Unit tests without a database: PDF extraction, CSV parsing, tax validation.

Run inside the container: docker compose exec tax-validator-app python -m unittest discover -s tests
"""
import sys
import unittest
from copy import deepcopy
from datetime import date
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from invoice_validator import SapContext, cross_check_header, validate
from pdf_extractor import extract_invoice, parse_date, parse_number
from sap_loader import parse_csv, table_for_file
from sap_tables import SAP_TABLES

HEADER = "MANDT,EBELN,EBELP,TXZ01,WERKS,MENGE,MEINS,NETPR,PEINH,NETWR,MWSKZ,TXJCD\n"


class Parsing(unittest.TestCase):
    def test_numbers_in_both_languages(self):
        for text, german, expected in [("1.234,56", True, "1234.56"), ("1,234.56", False, "1234.56"), ("1.234", True, "1234"), ("1,234", False, "1234"),
                                       ("8.875", False, "8.875"), ("19,5", True, "19.5"), ("1.234.567,89", True, "1234567.89"), ("0.00", False, "0")]:
            self.assertEqual(parse_number(text, german), D(expected), text)
        self.assertIsNone(parse_number("1.2.3,4,5", True))

    def test_dates(self):
        self.assertEqual(parse_date("03.11.2026"), date(2026, 11, 3))
        self.assertEqual(parse_date("11/03/2026"), date(2026, 11, 3))
        self.assertEqual(parse_date("November 3, 2026"), date(2026, 11, 3))
        self.assertIsNone(parse_date("99.99.2026"))

    def test_unreadable_files_are_refused(self):
        for content in (b"", b"plain text", b"%PDF-1.4 damaged"):
            with self.assertRaises(ValueError):
                extract_invoice(content)


class SapCsv(unittest.TestCase):
    table = SAP_TABLES["EKPO"]

    def test_file_names(self):
        self.assertEqual(table_for_file("EKKO_20261228.csv").name, "EKKO")
        self.assertEqual(table_for_file("lfa1.CSV").name, "LFA1")
        self.assertIsNone(table_for_file("customers.csv"))

    def test_leading_zeros_and_trailing_minus(self):
        rows, rejects, count = parse_csv(self.table, (HEADER + "100,4500000001,00010,Text,DE10,1.000,ST,5.00-,1,5.00,V1,\n").encode())
        self.assertEqual((count, rejects), (1, []))
        self.assertEqual(rows[0][2], "00010")
        self.assertEqual(rows[0][7], D("-5.00"))

    def test_semicolon_and_byte_order_mark(self):
        text = "\ufeff" + (HEADER + "100,1,10,Text,DE10,1,ST,5,1,5,V1,\n").replace(",", ";")
        self.assertEqual(len(parse_csv(self.table, text.encode())[0]), 1)

    def test_bad_rows_are_rejected_and_good_rows_kept(self):
        rows, rejects, count = parse_csv(self.table, (HEADER + "100,1,10,ok,DE10,1,ST,5,1,5,V1,\n100,1,20,bad,DE10,abc,ST,5,1,5,V1,\n100,,30,no key,DE10,1,ST,5,1,5,V1,\n100,1\n").encode())
        self.assertEqual((len(rows), count), (1, 4))
        self.assertEqual([r["line"] for r in rejects], [3, 4, 5])

    def test_missing_column_fails_the_file(self):
        with self.assertRaisesRegex(ValueError, "TXJCD"):
            parse_csv(self.table, HEADER.replace(",TXJCD", "").encode())


class Validation(unittest.TestCase):
    def setUp(self):
        self.inv = dict(invoice_id=1, country_code="DE", invoice_number="R1", invoice_date=date(2026, 11, 3), due_date=None, po_number="45", vendor_name="A GmbH",
                        vendor_tax_id="DE123456789", currency="EUR", net_amount=D(150), tax_rate=None, tax_amount=D("22.50"), total_amount=D("172.50"))
        self.lines = [self.line(1, "Chair", 100, 19), self.line(2, "Book", 50, 7)]
        self.sap = SapContext(vendor=dict(lifnr="1", name1="A GmbH", land1="DE", stceg="DE123456789", stcd1="", sperr=""),
                              order=dict(lifnr="1", waers="EUR", company_country="DE"),
                              items={"00010": self.item("Chair", 100, "V1"), "00020": self.item("Book", 50, "V2")},
                              rates={("V1", ""): D(19), ("V2", ""): D(7)})

    @staticmethod
    def line(n, text, price, rate):
        return dict(line_no=n, po_item=f"{n * 10:05d}", description=text, quantity=D(1), unit_price=D(price), net_amount=D(price), claimed_tax_rate=D(rate))

    @staticmethod
    def item(text, price, code):
        return dict(txz01=text, mwskz=code, txjcd="", netpr=D(price), peinh=D(1), menge=D(1))

    def run_it(self, **changes):
        inv = {**self.inv, **changes}
        outcome = validate(inv, self.lines, {name: D(1) for name in inv}, self.sap)
        return outcome.status, {i.code for i in outcome.issues}, outcome.expected_tax_amount

    def test_mixed_rates_pass(self):
        self.assertEqual(self.run_it(), ("PASSED", set(), D("22.50")))

    def test_order_text_wins_over_position_number(self):
        for line, number in zip(self.lines, ("00020", "00010")):
            line["po_item"] = number
        self.assertEqual(self.run_it()[0], "PASSED")

    def test_wrong_rate_and_amount(self):
        self.lines[1] = self.line(2, "Book", 50, 19)
        self.assertEqual(self.run_it(tax_amount=D("28.50"), total_amount=D("178.50")), ("TAX_MISMATCH", {"TAX_RATE_MISMATCH", "TAX_AMOUNT_MISMATCH"}, D("22.50")))

    def test_tolerance_is_two_cents(self):
        self.assertEqual(self.run_it(tax_amount=D("22.52"), total_amount=D("172.52"))[0], "PASSED")
        self.assertEqual(self.run_it(tax_amount=D("22.53"), total_amount=D("172.53"))[0], "TAX_MISMATCH")

    def test_missing_rule_is_never_a_pass(self):
        self.sap.rates.clear()
        status, codes, expected = self.run_it()
        self.assertEqual((status, codes, expected), ("FAILED", {"TAX_RULE_NOT_FOUND"}, None))

    def test_order_of_another_vendor(self):
        self.sap.order["lifnr"] = "2"
        self.assertEqual(self.run_it()[:2], ("FAILED", {"PO_VENDOR_MISMATCH"}))

    def test_cross_border_needs_review(self):
        self.sap.vendor["land1"] = "FR"
        self.assertEqual(self.run_it()[:2], ("NEEDS_REVIEW", {"CROSS_BORDER"}))

    def test_low_confidence_needs_review(self):
        outcome = validate(self.inv, self.lines, {**{n: D(1) for n in self.inv}, "total_amount": D("0.40")}, self.sap)
        self.assertEqual((outcome.status, outcome.issues[0].code), ("NEEDS_REVIEW", "LOW_CONFIDENCE"))

    def test_cross_checks_follow_the_arithmetic(self):
        good = cross_check_header(self.inv, self.lines, self.sap)
        self.assertTrue(all(points == 30 for points, _ in good.values()), good)
        bad = cross_check_header({**deepcopy(self.inv), "total_amount": D(999)}, self.lines, self.sap)
        self.assertEqual(bad["total_amount"][0], 0)


if __name__ == "__main__":
    unittest.main()
