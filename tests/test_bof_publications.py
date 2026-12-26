import csv
import importlib.util
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / "examples/bof_publications.py"
spec = importlib.util.spec_from_file_location("bof_publications", SOURCE)
bof = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bof)


def element(path, value):
    names = path.split(".")
    opened = "".join(f'<element name="{name}">' for name in names)
    return f'{opened}<field name="value">{value}</field>{"</element>" * len(names)}'


def record(number, title, issued, language="none"):
    return f"""<record><header><identifier>oai:publications.bof.fi:11111/{number}</identifier></header>
    <metadata><metadata xmlns="http://www.lyncode.com/xoai">
    {element("dc.title." + language, title)}{element("dc.title.alternative.fi", "다른 제목")}
    {element("dc.contributor.author.en-US", "Kim")}{element("dc.contributor.author.none", "Lee")}
    {element("dc.date.issued.none", issued)}
    <element name="bundles">
      <element name="bundle"><field name="name">TEXT</field><element name="bitstreams"><element name="bitstream">
        <field name="format">application/pdf</field><field name="url">https://example.org/text</field>
      </element></element></element>
      <element name="bundle"><field name="name">ORIGINAL</field><element name="bitstreams"><element name="bitstream">
        <field name="name">a.pdf</field><field name="format">application/pdf</field>
        <field name="url">https://example.org/a</field><field name="checksum">abc</field>
        <element name="resourcePolicies"><element name="resourcePolicy"><field name="group">Anonymous</field></element></element>
      </element></element></element>
    </element></metadata></metadata></record>"""


def page(records, token=""):
    text = f"""<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><ListRecords>{records}
    <resumptionToken completeListSize="3">{token}</resumptionToken></ListRecords></OAI-PMH>"""
    return Mock(status_code=200, headers={}, content=text.encode())


class BofPublicationsTests(unittest.TestCase):
    def test_pages_languages_dates_and_csv(self):
        deleted = '<record><header status="deleted"><identifier>oai:x:11111/9</identifier></header></record>'
        session = Mock()
        session.get.side_effect = [
            page(record(1, "첫째, 간행물", "2026-12-18", "-") + deleted, "next"),
            page(record(2, "둘째", "2026", "en-US") + record(3, "이전", "2026-11-30")),
        ]
        with patch.object(bof.time, "sleep"):
            rows = bof.collect(session, "com_11111_3", date(2026, 12, 1))
        self.assertEqual([row["id"] for row in rows], ["11111/1", "11111/2"])
        self.assertEqual(rows[0]["title"], "첫째, 간행물")
        self.assertEqual(rows[1]["title"], "둘째")
        self.assertEqual(rows[0]["authors"], "Kim; Lee")
        self.assertEqual((rows[0]["pdf_url"], rows[0]["pdf_public"]), ("https://example.org/a", "Y"))
        self.assertEqual(
            session.get.call_args.kwargs["params"], {"verb": "ListRecords", "resumptionToken": "next"}
        )
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out/list.csv"
            bof.save(rows, target)
            with target.open(encoding="utf-8-sig", newline="") as stream:
                self.assertEqual(list(csv.DictReader(stream)), rows)

    def test_challenge_stops_after_one_request(self):
        for status, headers in ((403, {"cf-mitigated": "challenge"}), (429, {})):
            session = Mock()
            session.get.return_value = Mock(status_code=status, headers=headers)
            with self.assertRaisesRegex(RuntimeError, "접속 제한"):
                bof.collect(session, "com_11111_3")
            session.get.assert_called_once()

    def test_no_match_and_repeated_token(self):
        empty = b'<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"><error code="noRecordsMatch"/></OAI-PMH>'
        session = Mock()
        session.get.return_value = Mock(status_code=200, headers={}, content=empty)
        self.assertEqual(bof.collect(session, "com_11111_3"), [])
        session.get.return_value = page(record(1, "a", "2026"), "same")
        with patch.object(bof.time, "sleep"), self.assertRaisesRegex(RuntimeError, "반복"):
            bof.collect(session, "com_11111_3")


if __name__ == "__main__":
    unittest.main()
