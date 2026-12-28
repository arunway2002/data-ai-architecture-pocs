"""Creates the synthetic SAP extracts (sapinput/*.csv) and the test invoice PDFs.

All companies, tax ids and documents are fictional. The expected result of every PDF is
written by hand in SCENARIOS, not computed by the validator, so it can be used to test it.

    pip install -r requirements-dev.txt
    python tools/generate_test_data.py
"""
import csv
import io
import json
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
SAP_DIR = ROOT / "sapinput"
INVOICE_DIR = ROOT / "input_invoice"
UPLOAD_DIR = ROOT / "sample_invoices" / "upload_tests"
MANDT = "100"
CENT = Decimal("0.01")


def D(value):
    return Decimal(str(value))


def cents(value):
    return D(value).quantize(CENT, ROUND_HALF_UP)


# ---------------------------------------------------------------- master data
COMPANIES = {
    "DE01": dict(name="Nordwind Technik GmbH", country="DE", currency="EUR", tax_id="DE900000001",
                 address=["Musterstraße 10", "10115 Berlin"]),
    "US01": dict(name="Bluepeak Manufacturing Inc", country="US", currency="USD", tax_id="99-9000001",
                 address=["100 Example Ave", "Austin, TX 78701"]),
}
# LIFNR: name, country, postal code, city, region, street, VAT id, US tax id, posting block
VENDORS = {
    "0000100001": ("Rheinland Elektronik GmbH", "DE", "50667", "Köln", "05", "Domweg 4", "DE910000001", "", ""),
    "0000100002": ("Hansa Bürobedarf GmbH", "DE", "20095", "Hamburg", "02", "Hafenallee 21", "DE910000002", "", ""),
    "0000100003": ("Bavaria Buchverlag GmbH", "DE", "80331", "München", "09", "Verlagsplatz 7", "DE910000003", "", ""),
    "0000100004": ("Elbe Industriebedarf GmbH", "DE", "01067", "Dresden", "14", "Werkstraße 88", "DE910000004", "", ""),
    "0000100005": ("Altmark Handels GmbH", "DE", "39576", "Stendal", "15", "Marktgasse 3", "DE910000005", "", "X"),
    "0000200001": ("Lone Star Components LLC", "US", "78702", "Austin", "TX", "500 Sample St", "", "99-1000001", ""),
    "0000200002": ("Hudson Office Supply Inc", "US", "10001", "New York", "NY", "20 Sample Plaza", "", "99-1000002", ""),
    "0000200003": ("Lakeshore Tool Company", "US", "60601", "Chicago", "IL", "75 Sample Dr", "", "99-1000003", ""),
    "0000200004": ("Prairie Safety Products LLC", "US", "60602", "Chicago", "IL", "9 Sample Ct", "", "99-1000004", ""),
}
PLANTS = {  # WERKS: name, country, region, company code, jurisdiction
    "DE10": ("Werk Berlin", "DE", "11", "DE01", ""),
    "US10": ("Austin Plant", "US", "TX", "US01", "TX45305000"),
    "US20": ("New York Office", "US", "NY", "US01", "NY06151000"),
    "US30": ("Chicago Plant", "US", "IL", "US01", "IL03114000"),
}
# State, county, city, special district. Test values; check a rate service before real use.
JURISDICTIONS = {
    "TX45305000": ("Austin, Travis County, TX", ["6.25", "0", "1", "1"]),
    "NY06151000": ("New York City, NY", ["4", "0", "4.5", "0.375"]),
    "IL03114000": ("Chicago, Cook County, IL", ["6.25", "1.75", "1.25", "1"]),
}
CODES = {"19": "V1", "7": "V2", "0": "V0", "Y": "I1", "N": "I0"}

# ---------------------------------------------------------------- invoices
# lines: description, quantity, unit, unit price, correct SAP tax key, tax printed on invoice
# (the last one only when it differs). Tax keys: 19/7/0 for Germany, Y/N (taxable) for the US.
R, A = "TAX_RATE_MISMATCH", "TAX_AMOUNT_MISMATCH"
SCENARIOS = [
    dict(id="DE_01_valid_19", v="0000100001", day="2026-11-03", lines=[("Netzteil 24V 10A", 10, "ST", "89.50", "19"), ("Sensor M12 induktiv", 25, "ST", "34.20", "19")],
         expect="PASSED", issues=[], note="Correct invoice, one VAT rate (19%)"),
    dict(id="DE_02_valid_7_books", v="0000100003", day="2026-11-04", style="B", lines=[("Fachbuch Umsatzsteuer", 12, "ST", "49.90", "7"), ("Handbuch Arbeitsschutz", 30, "ST", "18.50", "7")],
         expect="PASSED", issues=[], note="Correct invoice, reduced VAT rate (7%), second layout"),
    dict(id="DE_03_valid_mixed", v="0000100002", day="2026-11-05", lines=[("Kopierpapier A4", 40, "ST", "24.95", "19"), ("Fachbuch Projektleitung", 5, "ST", "39.00", "7")],
         expect="PASSED", issues=[], note="Correct invoice with both 19% and 7%"),
    dict(id="DE_04_books_charged_19", v="0000100003", day="2026-11-06", lines=[("Lexikon Maschinenbau", 20, "ST", "64.00", "7", "19")],
         expect="TAX_MISMATCH", issues=[R, A], note="Books charged at 19% instead of 7%: overcharged"),
    dict(id="DE_05_goods_charged_7", v="0000100002", day="2026-11-09", style="B", lines=[("Bürostuhl ergonomisch", 8, "ST", "289.00", "19", "7")],
         expect="TAX_MISMATCH", issues=[R, A], note="Office chairs charged at 7% instead of 19%: undercharged"),
    dict(id="DE_06_wrong_tax_amount", v="0000100001", day="2026-11-10", lines=[("Schaltschrank 800x600", 2, "ST", "1450.00", "19")], tax="561.00",
         expect="TAX_MISMATCH", issues=[A], note="19% printed, but the tax amount is 561.00 instead of 551.00"),
    dict(id="DE_07_wrong_total", v="0000100004", day="2026-11-11", lines=[("Hydraulikpumpe HP-20", 1, "ST", "2380.00", "19")], total_add="100",
         expect="FAILED", issues=["TOTAL_MISMATCH"], note="Tax is right, but the total is 100.00 too high"),
    dict(id="DE_08_wrong_vat_id", v="0000100004", day="2026-11-12", tax_id="DE919999999", lines=[("Kugellager 6204", 100, "ST", "4.35", "19")],
         expect="FAILED", issues=["VENDOR_TAX_ID_MISMATCH"], note="Printed VAT ID differs from LFA1-STCEG"),
    dict(id="DE_09_unknown_vendor", v=None, vendor=("Unbekannt Lieferdienst GmbH", ["Beispielweg 1", "04109 Leipzig"], "DE918888888"), po_vendor="0000100001", day="2026-11-13",
         lines=[("Montagesatz", 3, "ST", "120.00", "19")], expect="FAILED", issues=["VENDOR_NOT_FOUND"], note="Vendor is not in LFA1"),
    dict(id="DE_10_blocked_vendor", v="0000100005", day="2026-11-16", lines=[("Holzpalette", 50, "ST", "11.80", "19")],
         expect="FAILED", issues=["VENDOR_BLOCKED"], note="Vendor has a central posting block (LFA1-SPERR)"),
    dict(id="DE_11_already_posted", v="0000100001", day="2026-10-05", posted=True, lines=[("Frequenzumrichter 5kW", 2, "ST", "640.00", "19")],
         expect="FAILED", issues=["DUPLICATE_INVOICE"], note="The same invoice is already posted in SAP (RBKP)"),
    dict(id="DE_12_missing_number", v="0000100002", day="2026-11-17", no_number=True, lines=[("Aktenordner", 60, "ST", "2.75", "19")],
         expect="NEEDS_REVIEW", issues=["MISSING_FIELD"], note="No invoice number is printed; correct it in the UI"),
    dict(id="DE_13_multi_page", v="0000100004", day="2026-11-18", lines=[(f"Ersatzteil ET-{n:03d}", n % 7 + 1, "ST", f"{12 + n * 3.15:.2f}", "19") for n in range(1, 41)],
         expect="PASSED", issues=[], note="40 lines on two pages"),
    dict(id="DE_14_unknown_po", v="0000100001", day="2026-11-19", po="4599999999", lines=[("Kabelbaum KB-7", 15, "ST", "22.00", "19")],
         expect="FAILED", issues=["PO_NOT_FOUND"], note="Purchase order is not in EKKO, so the tax code is unknown"),
    dict(id="US_01_valid_austin", v="0000200001", plant="US10", day="2026-11-03", lines=[("Control board CB-200", 12, "EA", "145.00", "Y"), ("Wiring harness", 30, "EA", "18.75", "Y")],
         expect="PASSED", issues=[], note="Correct invoice, Austin 8.25%"),
    dict(id="US_02_valid_new_york", v="0000200002", plant="US20", day="2026-11-04", style="B", lines=[("Standing desk", 6, "EA", "412.00", "Y"), ("Monitor arm", 12, "EA", "78.40", "Y")],
         expect="PASSED", issues=[], note="Correct invoice, New York City 8.875% (three decimals), second layout"),
    dict(id="US_03_valid_chicago", v="0000200003", plant="US30", day="2026-11-05", lines=[("Torque wrench set", 9, "EA", "219.99", "Y")],
         expect="PASSED", issues=[], note="Correct invoice, Chicago 10.25%"),
    dict(id="US_04_valid_mixed_exempt", v="0000200004", plant="US10", day="2026-11-06", lines=[("Safety helmet", 40, "EA", "27.50", "Y"), ("Resale stock gloves", 200, "EA", "3.10", "N")],
         expect="PASSED", issues=[], note="One taxable and one exempt line, both correct"),
    dict(id="US_05_wrong_city_rate", v="0000200003", plant="US30", day="2026-11-09", rate="8.25", lines=[("Hydraulic jack 5T", 4, "EA", "385.00", "Y")],
         expect="TAX_MISMATCH", issues=[R, A], note="Austin rate (8.25%) used for a Chicago delivery (10.25%)"),
    dict(id="US_06_wrong_ny_rate", v="0000200002", plant="US20", day="2026-11-10", style="B", rate="9.5", lines=[("Conference table", 2, "EA", "1290.00", "Y")],
         expect="TAX_MISMATCH", issues=[R, A], note="9.5% charged instead of 8.875%"),
    dict(id="US_07_exempt_item_taxed", v="0000200004", plant="US10", day="2026-11-11", lines=[("Safety goggles", 50, "EA", "12.00", "Y"), ("Resale stock vests", 100, "EA", "9.25", "N", "Y")],
         expect="TAX_MISMATCH", issues=[R, A], note="Tax charged on a line that is exempt in the PO (tax code I0)"),
    dict(id="US_08_wrong_tax_amount", v="0000200001", plant="US10", day="2026-11-12", tax="189.75", lines=[("Power module PM-9", 5, "EA", "368.00", "Y")],
         expect="TAX_MISMATCH", issues=[A], note="8.25% printed, but tax is 189.75 instead of 151.80"),
    dict(id="US_09_wrong_currency", v="0000200001", plant="US10", day="2026-11-13", currency="EUR", lines=[("Relay 24V", 80, "EA", "6.40", "Y")],
         expect="FAILED", issues=["CURRENCY_MISMATCH"], note="Invoice in EUR, purchase order in USD"),
    dict(id="US_10_no_tax_charged", v="0000200003", plant="US30", day="2026-11-16", rate="0", lines=[("Drill press", 1, "EA", "1875.00", "Y")],
         expect="TAX_MISMATCH", issues=[R, A], note="No tax charged on a taxable delivery"),
    dict(id="US_11_price_above_po", v="0000200004", plant="US10", day="2026-11-17", po_price="14.00", lines=[("Ear protection", 60, "EA", "15.50", "Y")],
         expect="PASSED", issues=["PRICE_DIFFERS_FROM_PO"], note="Tax is right; the price is above the PO (a warning only)"),
    dict(id="US_12_duplicate_number", v="0000200001", plant="US10", day="2026-11-18", same_number_as="US_01_valid_austin", lines=[("Control board CB-200", 2, "EA", "145.00", "Y")],
         expect="FAILED", issues=["DUPLICATE_INVOICE"], note="Uses the invoice number of US_01 again"),
    # Kept out of input_invoice so that they can be uploaded in the UI
    dict(id="UPLOAD_DE_valid", upload=True, v="0000100001", day="2026-12-01", lines=[("Trafo 400V", 3, "ST", "310.00", "19")],
         expect="PASSED", issues=[], note="Upload test: correct German invoice"),
    dict(id="UPLOAD_DE_mixed_error", upload=True, v="0000100002", day="2026-12-02", style="B", lines=[("Druckerpapier A3", 20, "ST", "31.00", "19"), ("Fachbuch Einkauf", 10, "ST", "42.00", "7", "19")],
         expect="TAX_MISMATCH", issues=[R, A], note="Upload test: book line charged at 19%"),
    dict(id="UPLOAD_US_valid", upload=True, v="0000200002", plant="US20", day="2026-12-03", lines=[("Whiteboard", 4, "EA", "159.00", "Y")],
         expect="PASSED", issues=[], note="Upload test: correct New York invoice"),
    dict(id="UPLOAD_US_wrong_rate", upload=True, v="0000200003", plant="US30", day="2026-12-04", rate="6.25", lines=[("Impact driver", 7, "EA", "189.00", "Y")],
         expect="TAX_MISMATCH", issues=[R, A], note="Upload test: only the state rate was charged in Chicago"),
]


def complete(index, s):
    """Fill in the numbers, dates and amounts of a scenario."""
    s["german"] = "DE_" in s["id"]
    s["company"] = "DE01" if s["german"] else "US01"
    s["plant"] = s.get("plant", "DE10")
    s["po_number"] = f"45000{index + 1:05d}"
    s["printed_po"] = s.get("po", s["po_number"])
    s["number"] = f"RE-2026-{1000 + index}" if s["german"] else f"INV-{26000 + index}"
    s["date"] = date.fromisoformat(s["day"])
    s["currency"] = s.get("currency", "EUR" if s["german"] else "USD")
    if s["v"]:
        v = VENDORS[s["v"]]
        place = f"{v[2]} {v[3]}" if s["german"] else f"{v[3]}, {v[4]} {v[2]}"
        s["vendor"] = (v[0], [v[5], place], s.get("tax_id", v[6] or v[7]))
    us_rate = None if s["german"] else s.get("rate", str(sum(D(x) for x in JURISDICTIONS[PLANTS[s["plant"]][4]][1])))
    s["us_rate"], s["items"], groups = us_rate, [], {}
    for n, line in enumerate(s["lines"], 1):
        text, qty, unit, price, key = line[:5]
        printed = line[5] if len(line) > 5 else key
        rate = D(printed) if s["german"] else (D(us_rate) if printed == "Y" else D(0))
        amount = cents(D(qty) * D(price))
        s["items"].append(dict(pos=n * 10, text=text, qty=qty, unit=unit, price=D(price), key=key, printed=printed, rate=rate, amount=amount))
        groups[rate] = groups.get(rate, D(0)) + amount
    s["net"] = sum(i["amount"] for i in s["items"])
    s["groups"] = [(rate, base, cents(base * rate / 100)) for rate, base in sorted(groups.items(), reverse=True)]
    if "tax" in s:  # deliberate error, only used with one group
        s["groups"] = [(s["groups"][0][0], s["groups"][0][1], D(s["tax"]))]
    s["tax_total"] = sum(g[2] for g in s["groups"])
    s["total"] = s["net"] + s["tax_total"] + D(s.get("total_add", 0))
    return s


# ---------------------------------------------------------------- PDF drawing
def fmt(value, german, places=2):
    text = f"{D(value):,.{places}f}"
    return text.translate(str.maketrans(",.", ".,")) if german else text


def pct(value, german):
    text = f"{D(value).normalize():f}"
    return text.replace(".", ",") if german else text


LABELS = {
    ("DE", "A"): dict(title="RECHNUNG", number="Rechnungsnummer:", date="Rechnungsdatum:", due="Fällig am:", po="Bestellnummer:", tax_id="USt-IdNr.:", customer_id="Ihre USt-IdNr.:", to="Rechnung an", net="Nettobetrag", total="Rechnungsbetrag"),
    ("DE", "B"): dict(title="Rechnung", number="Rechnung Nr.", date="Datum", due="Zahlbar bis", po="Ihre Bestellung", tax_id="USt-ID", customer_id="Kunden-USt-ID", to="Kunde", net="Zwischensumme", total="Gesamtbetrag"),
    ("US", "A"): dict(title="INVOICE", number="Invoice Number:", date="Invoice Date:", due="Due Date:", po="PO Number:", tax_id="Tax ID:", customer_id="Customer Tax ID:", to="Bill To", net="Subtotal", total="Total Due"),
    ("US", "B"): dict(title="Invoice", number="Invoice #", date="Date", due="Payment Due", po="Purchase Order", tax_id="EIN", customer_id="Customer EIN", to="Sold To", net="Net Amount", total="Amount Due"),
}


def draw_invoice(s, path):
    german, style = s["german"], s.get("style", "A")
    lab = LABELS["DE" if german else "US", style]
    width, height = A4 if german else LETTER
    accent = colors.HexColor("#1f4e79" if style == "A" else "#3f3f3f")
    # invariant: the same input always gives the same bytes, so git shows no false changes
    pdf = canvas.Canvas(str(path), pagesize=(width, height), invariant=1)
    pdf.setTitle(f"{lab['title']} (test data)")
    left, right = 20 * mm, width - 20 * mm
    small = ParagraphStyle("s", fontName="Helvetica", fontSize=9, leading=11)
    show_date = (lambda d: d.strftime("%d.%m.%Y")) if german else (lambda d: d.strftime("%m/%d/%Y"))
    pages = 1 if len(s["items"]) <= 22 else 2

    def footer(page):
        pdf.setFont("Helvetica", 7.5)
        pdf.setFillColor(colors.grey)
        text = f"Seite {page} von {pages}" if german else f"Page {page} of {pages}"
        pdf.drawString(left, 12 * mm, "Fiktive Testrechnung" if german else "Fictional test invoice")
        pdf.drawRightString(right, 12 * mm, text)
        pdf.setFillColor(colors.black)

    name, address, tax_id = s["vendor"]
    y = height - 22 * mm
    pdf.setFillColor(accent)
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawString(left, y, name)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawRightString(right, y, lab["title"])
    pdf.setFillColor(colors.black)
    pdf.setFont("Helvetica", 9)
    for text in [*address, f"{lab['tax_id']} {tax_id}"]:
        y -= 4.6 * mm
        pdf.drawString(left, y, text)

    company = COMPANIES[s["company"]]
    top = y = height - 58 * mm
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(left, y, lab["to"])
    pdf.setFont("Helvetica", 9)
    for text in [company["name"], *company["address"], f"{lab['customer_id']} {company['tax_id']}"]:
        y -= 4.6 * mm
        pdf.drawString(left, y, text)
    fields = [(lab["number"], s["number"]), (lab["date"], show_date(s["date"])),
              (lab["due"], show_date(s["date"] + timedelta(days=30))), (lab["po"], s["printed_po"]),
              ("Währung:" if german else "Currency:", s["currency"])]
    y = top
    for label, value in fields:
        if label == lab["number"] and s.get("no_number"):
            continue
        pdf.setFont("Helvetica-Bold", 9)
        pdf.drawString(118 * mm, y, label)
        pdf.setFont("Helvetica", 9)
        pdf.drawString(152 * mm, y, value)
        y -= 5 * mm

    head = ["Pos.", "Beschreibung", "Menge", "Einheit", "Einzelpreis", "MwSt.", "Betrag"] if german else \
        ["Item", "Description", "Qty", "Unit", "Unit Price", "Taxable", "Amount"]
    rows = [[str(i["pos"]), Paragraph(i["text"], small), fmt(i["qty"], german, 0), i["unit"], fmt(i["price"], german),
             f"{pct(i['rate'], True)} %" if german else i["printed"], fmt(i["amount"], german)] for i in s["items"]]
    widths = [14 * mm, right - left - 104 * mm, 16 * mm, 17 * mm, 22 * mm, 15 * mm, 20 * mm]
    y = height - 92 * mm
    chunks = [rows] if pages == 1 else [rows[:22], rows[22:]]
    for page, chunk in enumerate(chunks, 1):
        table = Table([head, *chunk], colWidths=widths)
        rules = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("FONT", (0, 1), (-1, -1), "Helvetica", 9),
                 ("ALIGN", (2, 0), (2, -1), "RIGHT"), ("ALIGN", (4, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
        rules += [("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef5"))] if style == "A" \
            else [("LINEBELOW", (0, 0), (-1, 0), 1, accent)]
        table.setStyle(TableStyle(rules))
        _, used = table.wrap(right - left, height)
        table.drawOn(pdf, left, y - used)
        y -= used + 9 * mm
        footer(page)
        if page < pages:
            pdf.showPage()
            y = height - 25 * mm

    totals = [(lab["net"], s["net"])]
    for rate, base, tax in s["groups"]:
        if german:
            totals.append((f"MwSt. {pct(rate, True)} %" if style == "A" else f"zzgl. {pct(rate, True)} % USt", tax))
        elif rate or len(s["groups"]) == 1:
            totals.append((f"Sales Tax ({pct(rate, False)}%)", tax))
    totals.append((lab["total"], s["total"]))
    for n, (label, value) in enumerate(totals):
        pdf.setFont("Helvetica-Bold" if n == len(totals) - 1 else "Helvetica", 10)
        pdf.drawString(118 * mm, y, label)
        pdf.drawRightString(right, y, f"{fmt(value, german)} {s['currency']}")
        y -= 6 * mm
    pdf.save()


def draw_scan(s, path):
    """An image-only page, like a scanned invoice: there is no text to extract."""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    image = Image.new("L", (1000, 1300), 250)
    ink = ImageDraw.Draw(image)
    for n, text in enumerate([s["vendor"][0], "INVOICE", f"Invoice Number: {s['number']}", f"Total Due {s['total']} USD"]):
        ink.text((120, 140 + 60 * n), text, fill=40, font_size=32)
    pdf = canvas.Canvas(str(path), pagesize=LETTER, invariant=1)
    pdf.drawImage(ImageReader(image), 0, 0, *LETTER)
    pdf.save()


# ---------------------------------------------------------------- SAP extracts
def sap_date(d):
    return d.strftime("%Y%m%d")


def sap_tables(invoices):
    tables = {}

    def add(table, header, *rows):
        tables.setdefault(table, [["MANDT", *header.split()]]).extend([MANDT, *map(str, r)] for r in rows)

    add("T001", "BUKRS BUTXT ORT01 LAND1 WAERS STCEG", *[(k, c["name"], c["address"][1], c["country"], c["currency"], c["tax_id"] if c["country"] == "DE" else "") for k, c in COMPANIES.items()])
    add("T005", "LAND1 LANDK WAERS KALSM XEGLD", ("DE", "D", "EUR", "TAXD", "X"), ("US", "USA", "USD", "TAXUSJ", ""))
    add("T001W", "WERKS NAME1 LAND1 REGIO BUKRS TXJCD", *[(k, *p) for k, p in PLANTS.items()])
    add("LFA1", "LIFNR NAME1 LAND1 PSTLZ ORT01 REGIO STRAS STCEG STCD1 SPERR", *[(k, *v) for k, v in VENDORS.items()])
    add("LFB1", "LIFNR BUKRS AKONT ZTERM", *[(k, "DE01" if v[1] == "DE" else "US01", "0000160000", "Z030") for k, v in VENDORS.items()])
    add("T007A", "KALSM MWSKZ MWART", *[("TAXD", c, "V") for c in ("V0", "V1", "V2")], *[("TAXUSJ", c, "V") for c in ("I0", "I1")])
    add("T007S", "SPRAS KALSM MWSKZ TEXT1", ("D", "TAXD", "V0", "Vorsteuer 0%"), ("D", "TAXD", "V1", "Vorsteuer 19%"), ("D", "TAXD", "V2", "Vorsteuer 7%"),
        ("E", "TAXUSJ", "I0", "A/P sales tax exempt"), ("E", "TAXUSJ", "I1", "A/P sales tax, taxable"))
    add("TTXJT", "SPRAS KALSM TXJCD TEXT1", *[("E", "TAXUSJ", k, j[0]) for k, j in JURISDICTIONS.items()])
    # KONP stores a percentage times ten: 190.00 means 19 %
    number = 1
    for code, rate in (("V0", "0"), ("V1", "19"), ("V2", "7")):
        knumh = f"{number:010d}"; number += 1
        add("A003", "KAPPL KSCHL ALAND MWSKZ KNUMH", ("TX", "MWVS", "DE", code, knumh))
        add("KONP", "KNUMH KOPOS KAPPL KSCHL KRECH KBETR KONWA MWSKZ LOEVM_KO", (knumh, "01", "TX", "MWVS", "A", f"{D(rate) * 10:.2f}", "%", code, ""))
    for txjcd, (_, parts) in JURISDICTIONS.items():
        for code in ("I0", "I1"):
            for level, rate in enumerate(parts, 1):
                knumh = f"{number:010d}"; number += 1
                kschl = f"JP{level}I"
                add("A053", "KAPPL KSCHL ALAND MWSKZ TXJCD DATBI DATAB KNUMH", ("TX", kschl, "US", code, txjcd, "99991231", "20200101", knumh))
                add("KONP", "", (knumh, "01", "TX", kschl, "A", f"{(D(rate) if code == 'I1' else D(0)) * 10:.2f}", "%", code, ""))

    posted = 5105600001
    for s in invoices:
        vendor = s["v"] or s["po_vendor"]
        if "po" not in s:
            add("EKKO", "EBELN BUKRS BSTYP BSART LIFNR EKORG WAERS BEDAT", (s["po_number"], s["company"], "F", "NB", vendor, s["company"], COMPANIES[s["company"]]["currency"], sap_date(s["date"] - timedelta(days=21))))
            for i in s["items"]:
                price = D(s.get("po_price", i["price"]))
                add("EKPO", "EBELN EBELP TXZ01 WERKS MENGE MEINS NETPR PEINH NETWR MWSKZ TXJCD", (s["po_number"], f"{i['pos']:05d}", i["text"], s["plant"], f"{i['qty']:.3f}", i["unit"], f"{price:.2f}", 1, cents(price * i["qty"]), CODES[i["key"]], PLANTS[s["plant"]][4]))
        if s.get("posted"):
            add("RBKP", "BELNR GJAHR BUKRS LIFNR XBLNR BLDAT BUDAT WAERS RMWWR WMWST1 STBLG", (posted, 2026, s["company"], vendor, s["number"], sap_date(s["date"]), sap_date(s["date"] + timedelta(days=3)), s["currency"], s["total"], s["tax_total"], ""))
            posted += 1
    # Older documents, so that the tables are not limited to the test cases
    codes = {"DE01": ("V1", "0.19"), "US01": ("I1", None)}
    for n in range(24):
        vendor = [k for k, v in VENDORS.items() if not v[8]][n % 8]
        company = "DE01" if VENDORS[vendor][1] == "DE" else "US01"
        plant = "DE10" if company == "DE01" else ["US10", "US20", "US30"][n % 3]
        po, day = f"45100{n + 1:05d}", date(2026, 3, 2) + timedelta(days=n * 6)
        qty, price = 5 + n, D("40") + n * 3
        net = cents(price * qty)
        rate = D(codes[company][1]) if company == "DE01" else sum(D(x) for x in JURISDICTIONS[PLANTS[plant][4]][1]) / 100
        tax = cents(net * rate)
        add("EKKO", "", (po, company, "F", "NB", vendor, company, COMPANIES[company]["currency"], sap_date(day)))
        add("EKPO", "", (po, "00010", f"Material M-{n + 1:03d}", plant, f"{qty:.3f}", "ST" if company == "DE01" else "EA", f"{price:.2f}", 1, net, codes[company][0], PLANTS[plant][4]))
        add("RBKP", "", (posted, 2026, company, vendor, f"HIST-{n + 1:04d}", sap_date(day + timedelta(days=20)), sap_date(day + timedelta(days=22)), COMPANIES[company]["currency"], net + tax, tax, ""))
        posted += 1
    return tables


def main():
    for folder in (SAP_DIR, INVOICE_DIR, UPLOAD_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    invoices = [complete(n, s) for n, s in enumerate(SCENARIOS)]
    by_id = {s["id"]: s for s in invoices}
    expected = []
    for s in invoices:
        if "same_number_as" in s:
            s["number"] = by_id[s["same_number_as"]]["number"]
        upload = s.get("upload", False)
        path = (UPLOAD_DIR if upload else INVOICE_DIR) / f"TEST_{s['id']}.pdf"
        draw_invoice(s, path)
        expected.append(dict(file=path.name, folder=str(path.parent.relative_to(ROOT)), country="DE" if s["german"] else "US", vendor=s["vendor"][0],
                             invoice_number=None if s.get("no_number") else s["number"], invoice_date=s["day"], po_number=s["printed_po"], currency=s["currency"],
                             net_amount=str(s["net"]), tax_amount=str(s["tax_total"]), total_amount=str(s["total"]), lines=len(s["items"]),
                             expected_status=s["expect"], expected_issues=s["issues"], description=s["note"]))
    draw_scan(by_id["US_03_valid_chicago"], INVOICE_DIR / "TEST_US_13_scanned_image.pdf")
    expected.append(dict(file="TEST_US_13_scanned_image.pdf", folder="input_invoice", expected_status="NEEDS_REVIEW", expected_issues=["NO_TEXT"], lines=0,
                         description="Scanned image without text: reported for review, because OCR is not included"))
    (UPLOAD_DIR / "TEST_UPLOAD_not_a_pdf.pdf").write_text("This is a text file with a .pdf name. The upload must be refused.\n")
    (ROOT / "tests" / "expected_results.json").write_text(json.dumps(expected, indent=1, ensure_ascii=False) + "\n")
    for name, rows in sap_tables(invoices).items():
        buffer = io.StringIO()
        csv.writer(buffer, lineterminator="\n").writerows(rows)
        (SAP_DIR / f"{name}.csv").write_text(buffer.getvalue(), encoding="utf-8")
        print(f"{name}.csv: {len(rows) - 1} rows")
    print(f"{len(expected)} invoice PDFs")


if __name__ == "__main__":
    main()
