"""Polish number display."""

from decimal import Decimal
import unittest

from app.formatting import decimal_comma, pln


class FormattingTests(unittest.TestCase):
    def test_amounts_use_grouping_space_and_decimal_comma(self):
        cases = {0: "0,00", None: "0,00", 5: "5,00", 1250.5: "1\xa0250,50", 1234567.891: "1\xa0234\xa0567,89",
                 -1250.5: "-1\xa0250,50", Decimal("0.125"): "0,13", 0.1 + 0.2: "0,30"}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(pln(value), expected)

    def test_signed_amounts(self):
        self.assertEqual(pln(125, sign=True), "+125,00")
        self.assertEqual(pln(-3.5, sign=True), "-3,50")
        self.assertEqual(pln(0, sign=True), "+0,00")

    def test_decimal_comma(self):
        self.assertEqual(decimal_comma(215), "215,0")
        self.assertEqual(decimal_comma(12.34), "12,3")
        self.assertEqual(decimal_comma(2.2, places=1, sign=True), "+2,2")
        self.assertEqual(decimal_comma(None), "0,0")


if __name__ == "__main__":
    unittest.main()
