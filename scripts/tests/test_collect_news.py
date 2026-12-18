"""Offline tests for scripts/collect_news.py.

Run from the repo root:  python -m unittest discover -s scripts/tests -v
Nothing here touches the network: feeds come from tests/fixtures and the
robots.txt tests replace http_get with a stub.
"""

import contextlib
import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent
FIXTURES = TESTS_DIR / "fixtures"
CONFIG = SCRIPTS_DIR / "news_sources.json"
sys.path.insert(0, str(SCRIPTS_DIR))

import collect_news as cn  # noqa: E402

NOW = "2026-12-18T05:00:00Z"
UTC = timezone.utc


def utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def load_rules():
    cfg = cn.load_config(CONFIG)
    return cn.Rules(cfg, cn.load_places(FIXTURES / "places.json"))


def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


class TempDataDir(unittest.TestCase):
    """Each test gets a scratch data folder holding the small places.json."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        shutil.copy(FIXTURES / "places.json", self.data / "places.json")
        self.csv_path = self.data / cn.CSV_NAME
        self.status_path = self.data / cn.STATUS_NAME

    def tearDown(self):
        self._tmp.cleanup()

    def collect(self, now=NOW, config=CONFIG, offline=FIXTURES):
        out, err = io.StringIO(), io.StringIO()
        args = ["--config", str(config), "--data-dir", str(self.data), "--now", now]
        if offline is not None:
            args += ["--offline", str(offline)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cn.main(args)
        self.stdout, self.stderr = out.getvalue(), err.getvalue()
        return code

    def status(self):
        return json.loads(self.status_path.read_text(encoding="utf-8"))

    def config_with(self, **limits):
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        cfg["limits"].update(limits)
        path = self.data / "test_config.json"
        path.write_text(json.dumps(cfg), encoding="utf-8")
        return path


# ------------------------------------------------------------------ 1. parsing


class ParseFeedTests(unittest.TestCase):
    def parse(self, name):
        return cn.parse_feed((FIXTURES / name).read_bytes())

    def test_rss2_titles_links_and_rfc822_dates(self):
        items = self.parse("herald-goa.xml")
        self.assertEqual(len(items), 9)
        first = items[0]
        self.assertEqual(first["title"], "Police warn of fake job offers circulating on WhatsApp in Margao")
        self.assertEqual(
            first["link"],
            "https://www.heraldgoa.in/goa/fake-job-offers-warning/12345/?utm_source=rss&utm_medium=feed")
        self.assertEqual(first["published"], utc("2026-12-17T13:00:00Z"))
        # An item with no date is kept with published = None.
        self.assertIsNone(items[6]["published"])

    def test_rss2_dc_date_iso_with_offset(self):
        items = self.parse("goemkarponn.xml")
        self.assertEqual(items[1]["published"], utc("2026-12-17T03:45:00Z"))

    def test_atom_alternate_link_and_iso_dates(self):
        items = self.parse("alt-news.xml")
        self.assertEqual([i["title"] for i in items], [
            "Video of waterlogged street is not from Goa",
            "Goalpost image from football match is digitally altered",
            "Old Goa church photo shared with misleading claim",
        ])
        # rel="edit" comes first in the fixture and must be skipped.
        self.assertEqual(items[0]["link"], "https://www.altnews.in/video-waterlogged-street-not-goa/")
        self.assertEqual(items[2]["link"], "https://www.altnews.in/old-goa-church-photo/")
        self.assertEqual(items[0]["published"], utc("2026-12-16T10:00:00Z"))  # Z
        self.assertEqual(items[2]["published"], utc("2026-12-17T02:30:00Z"))  # +05:30, from <updated>
        self.assertIn("viral video", items[0]["description"])

    def test_rss1_rdf_and_date_without_zone_is_india_time(self):
        items = self.parse("factly.xml")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "Morphed image falsely claims Vasco da Gama station was renamed")
        self.assertEqual(items[0]["link"], "https://factly.in/morphed-image-vasco-station/")
        self.assertEqual(items[0]["published"], utc("2026-12-17T04:30:00Z"))
        # No <link>: falls back to rdf:about.
        self.assertEqual(items[1]["link"], "https://factly.in/exam-dates-claim/")

    def test_parse_date_formats(self):
        self.assertEqual(cn.parse_date("Wed, 16 Dec 2026 07:00:00 GMT"), utc("2026-12-16T07:00:00Z"))
        self.assertEqual(cn.parse_date("Thu, 17 Dec 2026 18:30:00 +0530"), utc("2026-12-17T13:00:00Z"))
        self.assertEqual(cn.parse_date("2026-12-17T10:00:00+05:30"), utc("2026-12-17T04:30:00Z"))
        self.assertEqual(cn.parse_date("2026-12-17T10:00:00Z"), utc("2026-12-17T10:00:00Z"))
        self.assertEqual(cn.parse_date("2026-12-17T10:00:00"), utc("2026-12-17T04:30:00Z"))
        self.assertIsNone(cn.parse_date(""))
        self.assertIsNone(cn.parse_date("sometime last week"))

    def test_entity_declaration_is_refused(self):
        with self.assertRaises(cn.SourceError) as ctx:
            self.parse("newschecker.xml")
        self.assertIn("ENTITY", str(ctx.exception))

    def test_html_page_is_not_a_feed(self):
        with self.assertRaises(cn.SourceError):
            cn.parse_feed(b"<html><body>Not a feed</body></html>")


# ------------------------------------------------------------------ 2-5. rules


class RuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def kept(self, title, source_type, description=""):
        return self.rules.assess(title, description, source_type) is not None

    def test_goa_source_needs_a_misinformation_keyword(self):
        self.assertFalse(self.kept("Goa beach clean-up drive this weekend", "goa"))
        self.assertTrue(self.kept("Department warns of fake notice on school holidays", "goa"))
        # The keyword may be in the description only.
        self.assertTrue(self.kept("Department issues clarification", "goa", "The circular is a hoax."))

    def test_factcheck_source_needs_a_goa_mention(self):
        self.assertFalse(self.kept("Viral video of flooded road is fake", "factcheck"))
        self.assertTrue(self.kept("Photo of crowded beach is not from Goa", "factcheck"))
        self.assertTrue(self.kept("Claim about Goan fishermen is false", "factcheck"))
        self.assertTrue(self.kept("Old photo shared as new from Margao", "factcheck"))
        self.assertTrue(self.kept("Old photo shared as new from Madgaon", "factcheck"))

    def test_national_source_needs_both(self):
        self.assertFalse(self.kept("Goa assembly session to begin", "national"))
        self.assertFalse(self.kept("Phishing links target bank users", "national"))
        self.assertTrue(self.kept("Phishing links target bank users in Goa", "national"))

    def test_whole_words_only(self):
        self.assertFalse(self.kept("Goal of the season is fake", "factcheck"))
        self.assertFalse(self.kept("Goalkeeper award announced", "factcheck"))
        self.assertTrue(self.kept("Goa's tourism claim is fake", "factcheck"))
        self.assertFalse(self.kept("Artist refakes old poster in Goa", "national"))
        self.assertFalse(self.kept("Antiscam drive in Goa", "national"))  # prefix needs a word start

    def test_prefix_keywords(self):
        for title in ("Police warn about people impersonating officials",
                      "Impersonation calls reported",
                      "Two hoaxes spread online",
                      "Rumours about exam dates",
                      "Scammers target tourists"):
            with self.subTest(title=title):
                self.assertTrue(self.kept(title, "goa"))

    def test_fact_check_spellings(self):
        for title in ("Fact check: bus fare claim", "Fact-check: bus fare claim",
                      "FACT  CHECK: bus fare claim", "Factcheck: bus fare claim"):
            with self.subTest(title=title):
                verdict = self.rules.assess(title, "", "goa")
                self.assertIsNotNone(verdict)
                self.assertTrue({"fact check", "factcheck"} & set(verdict["matched"].split("; ")))

    def test_exclusion_drops_the_item(self):
        for title in ("Fake profile used in molestation case in Goa",
                      "Goa police file POCSO case after fake account found",
                      "Rumour linked to suicide case in Goa"):
            for source_type in ("goa", "factcheck", "national"):
                with self.subTest(title=title, type=source_type):
                    self.assertFalse(self.kept(title, source_type))

    def test_matched_lists_keywords_and_goa_mention(self):
        verdict = self.rules.assess("Goa police bust online investment scam", "", "national")
        self.assertEqual(verdict["matched"], "scam*; Goa")
        verdict = self.rules.assess("Fake news hoax rumour debunked as baseless and fabricated in Goa", "", "factcheck")
        items = verdict["matched"].split("; ")
        self.assertEqual(len(items), 5)
        self.assertEqual(items[-1], "Goa")  # the Goa mention survives the cap

    def test_theme_first_match_wins(self):
        self.assertEqual(self.rules.theme("Deepfake video used in a betting scam"), "deepfake-ai")
        self.assertEqual(self.rules.theme("Fake recruitment letter used to cheat applicants"), "fake-govt-notice")
        self.assertEqual(self.rules.theme("Online scam targets tourists"), "scams-fraud")
        self.assertEqual(self.rules.theme("Viral claim about dengue outbreak"), "health")
        self.assertEqual(self.rules.theme("Old church photo shared with false claim"), "other")

    def test_place_from_title(self):
        place = self.rules.place
        self.assertEqual(place("Fake notice circulates in Mapusa"), "Mapusa")
        self.assertEqual(place("Fake notice circulates in Mapusa and Ponda"), "")
        self.assertEqual(place("Hoax about Madgaon market"), "Margao")       # places.json alias
        self.assertEqual(place("Panjim police warn of scam"), "Panaji")     # config alias
        self.assertEqual(place("Panaji and Panjim are one city"), "Panaji")  # same place twice
        self.assertEqual(place("Vasco da Gama station claim"), "Vasco da Gama")
        self.assertEqual(place("Fake notice about Goa schools"), "")

    def test_alias_to_unknown_place_is_ignored_with_a_warning(self):
        cfg = cn.load_config(CONFIG)
        cfg["place_aliases"] = {"Nowhereville": "Atlantis"}
        rules = cn.Rules(cfg, cn.load_places(FIXTURES / "places.json"))
        self.assertTrue(rules.warnings)
        self.assertEqual(rules.place("Nowhereville rumour"), "")


# ------------------------------------------------------------------ cleaning


class CleaningTests(unittest.TestCase):
    def test_title_html_and_entities(self):
        raw = "&lt;b&gt;Cyber fraud&lt;/b&gt; alert: Panaji &amp;amp; Mapusa &amp;#8220;KYC&amp;#8221;  calls"
        # This is what the XML parser hands over for the fixture title.
        parsed = cn.parse_feed((FIXTURES / "herald-goa.xml").read_bytes())[6]["title"]
        self.assertEqual(cn.clean_title(parsed),
                         "Cyber fraud alert: Panaji & Mapusa residents told to ignore “KYC” calls")
        self.assertEqual(cn.clean_title("<b>Cyber fraud</b> alert:&nbsp;Panaji"), "Cyber fraud alert: Panaji")
        self.assertNotIn("<", cn.clean_title(raw))

    def test_title_cannot_start_a_formula(self):
        self.assertEqual(cn.clean_title("=HYPERLINK(1) fake claim"), "HYPERLINK(1) fake claim")

    def test_long_title_cut_at_word_boundary(self):
        words = ("rumour about ferries " * 40).strip()
        short = cn.clean_title(words)
        self.assertLessEqual(len(short), 300)
        self.assertTrue(short.endswith("…"))
        body = short[:-1]
        self.assertTrue(words.startswith(body))
        self.assertEqual(words[len(body)], " ")  # cut before a space, not mid-word
        self.assertEqual(cn.clean_title("Short title"), "Short title")

    def test_clean_url_removes_tracking(self):
        self.assertEqual(
            cn.clean_url("https://example.com/a/?utm_source=x&id=7&fbclid=1&ref=home&gclid=2"),
            "https://example.com/a/?id=7")
        self.assertEqual(cn.clean_url("/relative/path"), "")
        self.assertEqual(cn.clean_url("javascript:alert(1)"), "")
        self.assertEqual(cn.clean_url("ftp://example.com/file"), "")

    def test_url_key(self):
        a = cn.url_key("https://www.heraldgoa.in/goa/story/12345/?utm_source=rss")
        b = cn.url_key("http://heraldgoa.in/goa/story/12345")
        c = cn.url_key("https://heraldgoa.in/goa/story/12345/amp/")
        self.assertEqual(a, b)
        self.assertEqual(a, c)
        self.assertEqual(cn.url_key("https://x.in/p?b=2&a=1"), cn.url_key("https://x.in/p?a=1&b=2"))
        self.assertNotEqual(cn.url_key("https://x.in/p?a=1"), cn.url_key("https://x.in/p?a=2"))

    def test_title_key(self):
        self.assertEqual(cn.title_key("Fact check!"), "")  # too short to trust
        self.assertEqual(cn.title_key("Police warn of FAKE job offers!"),
                         cn.title_key("police warn of fake job offers"))


# ------------------------------------------------------------------ 6-12. full runs


class RunTests(TempDataDir):
    def test_first_run_writes_both_files(self):
        self.assertEqual(self.collect(), 0)
        raw = self.csv_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r\n", raw)
        header = raw.decode("utf-8-sig").split("\n", 1)[0]
        self.assertEqual(header, ",".join(cn.COLUMNS))

        rows = read_rows(self.csv_path)
        titles = [r["title"] for r in rows]
        self.assertEqual(len(rows), 8, titles)
        self.assertTrue(all(r["status"] == "new" for r in rows))
        self.assertTrue(all(r["found_at"] == NOW for r in rows))
        self.assertNotIn("Calangute beach shacks to reopen next week", titles)
        self.assertNotIn("Goa assembly session to begin next month", titles)
        self.assertNotIn("Goalpost image from football match is digitally altered", titles)

        by_title = {r["title"]: r for r in rows}
        job = by_title["Police warn of fake job offers circulating on WhatsApp in Margao"]
        self.assertEqual(job["url"], "https://www.heraldgoa.in/goa/fake-job-offers-warning/12345/")
        self.assertEqual(job["published"], "2026-12-17T13:00:00Z")
        self.assertEqual(job["source"], "Herald Goa")
        self.assertEqual(job["source_type"], "goa")
        self.assertEqual(job["theme"], "fake-govt-notice")
        self.assertEqual(job["place"], "Margao")
        self.assertEqual(job["matched"], "fake job*")

        deepfake = by_title["Deepfake video of a minister promoting a betting scam is fake, says Panjim police"]
        self.assertEqual(deepfake["theme"], "deepfake-ai")
        self.assertEqual(deepfake["place"], "Panaji")

        vasco = by_title["Morphed image falsely claims Vasco da Gama station was renamed"]
        self.assertEqual(vasco["source_type"], "factcheck")
        self.assertEqual(vasco["place"], "Vasco da Gama")
        self.assertEqual(vasco["published"], "2026-12-17T04:30:00Z")
        self.assertEqual(vasco["matched"], "falsely; morphed; Vasco da Gama")

        self.assertEqual(by_title["Old Goa church photo shared with misleading claim"]["theme"], "other")

        # Newest first: same found_at, so published decides; undated last.
        published = [r["published"] for r in rows]
        self.assertEqual(published[0], "2026-12-17T13:00:00Z")
        self.assertEqual(published[-1], "")

        status = self.status()
        self.assertEqual(status["checked_at"], NOW)
        self.assertEqual(status["interval_minutes"], 30)
        self.assertEqual(status["sources_total"], 12)
        self.assertEqual(status["sources_ok"], 5)
        self.assertEqual(status["added"], 8)
        self.assertEqual(status["rows"], 8)
        herald = status["sources"][0]
        self.assertEqual(herald, {"id": "herald-goa", "name": "Herald Goa", "type": "goa", "ok": True,
                                  "items": 9, "matched": 4, "added": 3, "error": ""})
        self.assertIn("Total: 5/12 sources ok, 8 added, 8 rows", self.stdout)

    def test_html_and_long_titles_in_the_sheet(self):
        self.collect()
        titles = [r["title"] for r in read_rows(self.csv_path)]
        self.assertIn("Cyber fraud alert: Panaji & Mapusa residents told to ignore “KYC” calls", titles)
        cyber = next(r for r in read_rows(self.csv_path) if r["title"].startswith("Cyber fraud"))
        self.assertEqual(cyber["place"], "")  # two places in the title
        self.assertEqual(cyber["published"], "")
        self.assertEqual(cyber["theme"], "scams-fraud")
        long_title = next(t for t in titles if t.startswith("Officials say a rumour"))
        self.assertLessEqual(len(long_title), 300)
        self.assertTrue(long_title.endswith("…"))

    def test_duplicates_by_url_and_by_title(self):
        self.collect()
        rows = read_rows(self.csv_path)
        keys = [cn.url_key(r["url"]) for r in rows]
        self.assertEqual(keys.count("heraldgoa.in/goa/fake-job-offers-warning/12345"), 1)
        self.assertNotIn("Fake job offers: police issue advisory", [r["title"] for r in rows])
        same_title = [r for r in rows
                      if r["title"] == "Police warn of fake job offers circulating on WhatsApp in Margao"]
        self.assertEqual(len(same_title), 1)
        self.assertEqual(same_title[0]["source"], "Herald Goa")  # first source in config order wins
        goemkarponn = next(s for s in self.status()["sources"] if s["id"] == "goemkarponn")
        self.assertEqual((goemkarponn["matched"], goemkarponn["added"]), (2, 1))

    def test_second_run_is_byte_identical(self):
        self.collect()
        first = self.csv_path.read_bytes()
        mtime = self.csv_path.stat().st_mtime_ns
        self.assertEqual(self.collect(now="2026-12-18T05:30:00Z"), 0)
        self.assertEqual(self.csv_path.read_bytes(), first)
        self.assertEqual(self.csv_path.stat().st_mtime_ns, mtime)  # not even rewritten
        status = self.status()
        self.assertEqual(status["added"], 0)
        self.assertEqual(status["rows"], 8)
        self.assertEqual(status["checked_at"], "2026-12-18T05:30:00Z")

    def test_existing_rows_keep_status_and_extra_columns(self):
        header = cn.COLUMNS + ["notes", "checked_by"]
        existing = [
            # Same story as a fixture item (URL differs only by tracking and slash).
            ["2026-12-10T05:00:00Z", "2026-12-10T04:00:00Z", "Herald Goa", "goa",
             "Older headline for the same story", "https://heraldgoa.in/goa/fake-job-offers-warning/12345",
             "fake-govt-notice", "Margao", "fake", "hide", "not relevant", "team"],
            ["2026-12-11T05:00:00Z", "", "Alt News", "factcheck",
             "An item already copied into the dataset", "https://www.altnews.in/older-item/",
             "other", "", "Goa", "added", "copied on 12 Dec", ""],
        ]
        with open(self.csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(existing)

        self.assertEqual(self.collect(), 0)
        with open(self.csv_path, encoding="utf-8-sig", newline="") as f:
            table = list(csv.reader(f))
        self.assertEqual(table[0], header)
        rows = [dict(zip(header, r)) for r in table[1:]]
        # 2 kept + 8 new: the Herald fake-job link is a duplicate of the hidden row,
        # so this time the other outlet's copy of that headline is the one added.
        self.assertEqual(len(rows), 10)
        old = {r["url"]: r for r in rows}
        self.assertEqual(old["https://heraldgoa.in/goa/fake-job-offers-warning/12345"]["status"], "hide")
        self.assertEqual(old["https://heraldgoa.in/goa/fake-job-offers-warning/12345"]["notes"], "not relevant")
        self.assertEqual(old["https://www.altnews.in/older-item/"]["status"], "added")
        self.assertEqual(old["https://www.altnews.in/older-item/"]["notes"], "copied on 12 Dec")
        new = [r for r in rows if r["status"] == "new"]
        self.assertEqual(len(new), 8)
        self.assertIn("Goemkarponn", [r["source"] for r in new])
        self.assertTrue(all(r["notes"] == "" and r["checked_by"] == "" for r in new))
        # Existing rows are older, so they sort to the bottom.
        self.assertEqual([r["status"] for r in rows[-2:]], ["added", "hide"])

    def test_max_age_skips_old_items(self):
        self.collect()
        titles = [r["title"] for r in read_rows(self.csv_path)]
        self.assertNotIn("Hoax message about water cut in Ponda", titles)
        # The same item is kept when the limit is long enough.
        self.csv_path.unlink()
        self.collect(config=self.config_with(max_age_days=60))
        titles = [r["title"] for r in read_rows(self.csv_path)]
        self.assertIn("Hoax message about water cut in Ponda", titles)

    def test_max_rows_keeps_the_newest(self):
        with open(self.csv_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(cn.COLUMNS)
            writer.writerow(["2026-12-01T05:00:00Z", "", "Herald Goa", "goa", "An old collected headline",
                             "https://www.heraldgoa.in/old/1/", "other", "", "fake", "new"])
        self.collect(config=self.config_with(max_rows=3))
        rows = read_rows(self.csv_path)
        self.assertEqual(len(rows), 3)
        self.assertNotIn("An old collected headline", [r["title"] for r in rows])
        self.assertEqual([r["published"] for r in rows],
                         ["2026-12-17T13:00:00Z", "2026-12-17T04:30:00Z", "2026-12-17T03:45:00Z"])
        self.assertEqual(self.status()["rows"], 3)

    def test_failed_sources_are_recorded_and_the_run_succeeds(self):
        self.assertEqual(self.collect(), 0)
        sources = {s["id"]: s for s in self.status()["sources"]}
        self.assertFalse(sources["newschecker"]["ok"])
        self.assertIn("ENTITY", sources["newschecker"]["error"])
        self.assertFalse(sources["navhind-times"]["ok"])
        self.assertIn("not found", sources["navhind-times"]["error"])
        self.assertTrue(sources["herald-goa"]["ok"])
        self.assertTrue(sources["alt-news"]["ok"])
        self.assertIn("FAILED", self.stdout)

    def test_bad_xml_fails_only_that_source(self):
        feeds = self.data / "feeds"
        shutil.copytree(FIXTURES, feeds)
        (feeds / "factly.xml").write_text("<rss><channel><item>", encoding="utf-8")
        self.assertEqual(self.collect(offline=feeds), 0)
        sources = {s["id"]: s for s in self.status()["sources"]}
        self.assertFalse(sources["factly"]["ok"])
        self.assertIn("not valid XML", sources["factly"]["error"])
        self.assertTrue(sources["alt-news"]["ok"])

    def test_no_new_items_and_no_file_creates_a_header_only_sheet(self):
        empty = self.data / "empty-feeds"
        empty.mkdir()
        self.assertEqual(self.collect(offline=empty), 0)
        self.assertEqual(self.csv_path.read_bytes(), ("﻿" + ",".join(cn.COLUMNS) + "\n").encode("utf-8"))
        status = self.status()
        self.assertEqual((status["sources_ok"], status["added"], status["rows"]), (0, 0, 0))

    def test_invalid_config_exits_1(self):
        bad = self.data / "bad.json"
        bad.write_text('{"sources": []}', encoding="utf-8")
        self.assertEqual(self.collect(config=bad), 1)
        self.assertIn("config error", self.stderr)
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(self.collect(config=bad), 1)
        self.assertFalse(self.status_path.exists())

    def test_unreadable_sheet_exits_1(self):
        self.csv_path.write_bytes(b"found_at,title\n\xff\xfe broken \x81\n")
        self.assertEqual(self.collect(), 1)
        self.assertIn("UTF-8", self.stderr)

    def test_plain_csv_from_excel_is_read_and_saved_as_utf8(self):
        # Excel's "CSV (Comma delimited)" writes the Windows code page: ’ is byte 0x92, é is 0xe9.
        old = ("2026-12-01T05:00:00Z,,Herald Goa,goa,Goa’s café owners warned of a fake QR code,"
               "https://www.heraldgoa.in/older/,scams-fraud,,fake QR,hide")
        self.csv_path.write_bytes((",".join(cn.COLUMNS) + "\r\n" + old + "\r\n").encode("cp1252"))
        empty = self.data / "empty-feeds"
        empty.mkdir()
        self.assertEqual(self.collect(offline=empty), 0)  # nothing new, but the sheet is saved again
        raw = self.csv_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        rows = read_rows(self.csv_path)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Goa’s café owners warned of a fake QR code")
        self.assertEqual(rows[0]["status"], "hide")
        self.assertIn("Windows code page", self.stderr)
        # The next run finds UTF-8 and leaves the file alone.
        self.assertEqual(self.collect(offline=empty), 0)
        self.assertEqual(self.csv_path.read_bytes(), raw)

    def test_damaged_utf8_sheet_is_refused_not_garbled(self):
        # A UTF-8 sheet with one bad byte: read as Windows-1252, "café" would come back as
        # "cafÃ©" in every row, so the job stops and leaves the file as it is.
        good = ("2026-12-01T05:00:00Z,,Herald Goa,goa,Goa café owners warned of a fake QR code,"
                "https://www.heraldgoa.in/older/,scams-fraud,,fake QR,hide\n")
        bad = good.encode("utf-8").replace(b"QR code", b"QR \x97code")
        for start in (b"\xef\xbb\xbf", b""):  # with and without the BOM Excel's "CSV UTF-8" adds
            with self.subTest(bom=bool(start)):
                data = start + (",".join(cn.COLUMNS) + "\n").encode("utf-8") + bad
                self.csv_path.write_bytes(data)
                self.assertEqual(self.collect(), 1)
                self.assertIn("not UTF-8", self.stderr)
                self.assertEqual(self.csv_path.read_bytes(), data)
        # An ASCII sheet with a BOM and one Windows-1252 byte is refused too: the BOM says UTF-8.
        data = b"\xef\xbb\xbf" + (",".join(cn.COLUMNS) + "\n").encode("utf-8") + b"x,,y,goa,caf\xe9,u,t,,m,new\n"
        self.csv_path.write_bytes(data)
        self.assertEqual(self.collect(), 1)
        self.assertEqual(self.csv_path.read_bytes(), data)

    def assert_refused(self, data, message):
        """The run stops before writing anything, so the sheet stays exactly as it was."""
        self.csv_path.write_bytes(data)
        self.assertEqual(self.collect(), 1)
        self.assertIn(message, self.stderr)
        self.assertEqual(self.csv_path.read_bytes(), data)
        self.assertFalse(self.status_path.exists())

    def test_utf16_sheet_from_powershell_is_read_and_saved_as_utf8(self):
        # Windows PowerShell 5.1's Out-File and > write UTF-16 with a BOM (little-endian, FF FE).
        lines = [
            ",".join(cn.COLUMNS),
            "2026-12-01T05:00:00Z,,Herald Goa,goa,Fake ₹500 notes: police warn Margao traders,"
            "https://www.heraldgoa.in/older/1/,scams-fraud,Margao,fake,hide",
            "2026-12-02T05:00:00Z,,Alt News,factcheck,“Viral” video of Goa’s beach is old,"
            "https://www.altnews.in/older/2/,other,,Goa,added",
        ]
        expected = [
            ("https://www.altnews.in/older/2/", "“Viral” video of Goa’s beach is old", "added"),
            ("https://www.heraldgoa.in/older/1/", "Fake ₹500 notes: police warn Margao traders", "hide"),
        ]
        empty = self.data / "empty-feeds"
        empty.mkdir()
        for codec, bom in (("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff")):
            with self.subTest(codec=codec):
                self.csv_path.write_bytes(bom + ("\r\n".join(lines) + "\r\n").encode(codec))
                self.assertEqual(self.collect(offline=empty), 0)  # nothing new, but saved again
                raw = self.csv_path.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
                self.assertNotIn(b"\x00", raw)
                rows = read_rows(self.csv_path)
                self.assertEqual(list(rows[0]), cn.COLUMNS)  # no extra columns
                self.assertEqual([(r["url"], r["title"], r["status"]) for r in rows], expected)
                self.assertIn("UTF-16", self.stderr)
                self.assertNotIn("Windows code page", self.stderr)

    def test_tab_separated_utf16_sheet_is_refused(self):
        # Excel's "Unicode Text" save: UTF-16 with tabs between the columns.
        row = ["2026-12-01T05:00:00Z", "", "Herald Goa", "goa", "Older row",
               "https://www.heraldgoa.in/older/", "other", "", "fake", "hide"]
        text = "\t".join(cn.COLUMNS) + "\r\n" + "\t".join(row) + "\r\n"
        self.assert_refused(b"\xff\xfe" + text.encode("utf-16-le"), "first row must be the column names")

    def test_nul_byte_without_bom_is_refused(self):
        header = (",".join(cn.COLUMNS) + "\n").encode("utf-8")
        row = b"2026-12-01T05:00:00Z,,Herald Goa,goa,Older\x00row,https://www.heraldgoa.in/older/,other,,fake,hide\n"
        for name, data in (("utf-16 without BOM", (",".join(cn.COLUMNS) + "\n").encode("utf-16-le")),
                           ("utf-8 with a NUL", header + row)):
            with self.subTest(name):
                self.assert_refused(data, "NUL")

    def test_nul_character_in_utf16_sheet_is_refused(self):
        # Saved again as UTF-8, the NUL would make every later run refuse the collector's own file.
        text = (",".join(cn.COLUMNS) + "\r\n" + "2026-12-01T05:00:00Z,,Herald Goa,goa,Older\x00row,"
                "https://www.heraldgoa.in/older/,other,,fake,hide\r\n")
        self.assert_refused(b"\xff\xfe" + text.encode("utf-16-le"), "NUL")

    def test_empty_rows_above_the_column_names_are_skipped(self):
        # The page skips them too, so the check must not fail every 30 minutes over them.
        empty = self.data / "empty-feeds"
        empty.mkdir()
        row = "2026-12-01T05:00:00Z,,Herald Goa,goa,Older row,https://www.heraldgoa.in/older/,other,,fake,hide"
        for lead in ("\r\n", ",,,,,,,,,\r\n"):
            with self.subTest(lead=lead):
                self.csv_path.write_bytes(("\ufeff" + lead + ",".join(cn.COLUMNS) + "\r\n" + row + "\r\n").encode("utf-8"))
                self.assertEqual(self.collect(offline=empty), 0)
                self.assertEqual(json.loads(self.status_path.read_text(encoding="utf-8"))["rows"], 1)

    def test_semicolon_separated_sheet_is_refused(self):
        # Excel in some regions saves "CSV" with semicolons; read with commas, every row would be lost.
        row = ["2026-12-01T05:00:00Z", "", "Herald Goa", "goa", "Older row",
               "https://www.heraldgoa.in/older/", "other", "", "fake", "hide"]
        text = ";".join(cn.COLUMNS) + "\r\n" + ";".join(row) + "\r\n"
        self.assert_refused(b"\xef\xbb\xbf" + text.encode("utf-8"), "first row must be the column names")

    def test_empty_or_marker_only_sheet_gets_the_header_row(self):
        empty = self.data / "empty-feeds"
        empty.mkdir()
        header = ("﻿" + ",".join(cn.COLUMNS) + "\n").encode("utf-8")
        for data in (b"", b"\xef\xbb\xbf", b"\xef\xbb\xbf\r\n\r\n", b"\xff\xfe"):
            with self.subTest(data=data):
                self.csv_path.write_bytes(data)
                self.assertEqual(self.collect(offline=empty), 0)
                self.assertEqual(self.csv_path.read_bytes(), header)

    def write_cp1252_sheet(self, *titles):
        lines = [",".join(cn.COLUMNS)]
        for i, title in enumerate(titles, 1):
            lines.append(f'2026-12-0{i}T05:00:00Z,,Herald Goa,goa,"{title}",'
                         f"https://www.heraldgoa.in/older/{i}/,scams-fraud,,fake,hide")
        self.csv_path.write_bytes(("\r\n".join(lines) + "\r\n").encode("cp1252"))

    def test_plain_csv_whose_bytes_look_like_utf8_is_still_read(self):
        # In Windows-1252 "É’" is C9 92 and "é’”" is E9 92 94: byte pairs that are also UTF-8.
        # Counting bad bytes against good characters still tells the two apart.
        empty = self.data / "empty-feeds"
        empty.mkdir()
        cases = [
            ("FAKE PROFILE OF ‘JOSÉ’ USED IN GOA SCAM", "Goa’s café owners warned"),
            ("“the ‘café’”",),
            ("voilà…”",),
        ]
        for titles in cases:
            with self.subTest(titles=titles):
                self.write_cp1252_sheet(*titles)
                self.assertEqual(self.collect(offline=empty), 0)
                raw = self.csv_path.read_bytes()
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
                self.assertEqual(sorted(r["title"] for r in read_rows(self.csv_path)), sorted(titles))
                self.assertIn("Windows code page", self.stderr)

    def test_refused_sheet_message_says_how_to_fix_it(self):
        good = ("2026-12-01T05:00:00Z,,Herald Goa,goa,Goa café owners warned of a fake QR code,"
                "https://www.heraldgoa.in/older/,scams-fraud,,fake QR,hide\n")
        bad = (",".join(cn.COLUMNS) + "\n").encode("utf-8") + good.encode("utf-8").replace(b"QR code", b"QR \x97code")
        # With the marker Excel's "CSV UTF-8" adds, Excel opens it as UTF-8, so saving again is safe.
        self.assert_refused(b"\xef\xbb\xbf" + bad, 'save it as "CSV UTF-8" again')
        self.assertNotIn("restore", self.stderr)
        # Without it, Excel would read it in the Windows code page: restore the last good copy,
        # unless the owner's own plain "CSV" save is what was refused.
        self.assert_refused(bad, "restore the last good copy")
        self.assertIn('saved it from Excel as plain "CSV"', self.stderr)
        self.assertIn("History", self.stderr)
        self.assertIn("65001: Unicode (UTF-8)", self.stderr)
        self.assertNotIn("again", self.stderr)

    def test_command_line_as_documented(self):
        # The acceptance command, as a real process, so __main__ and stdout encoding run too.
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "collect_news.py"), "--offline", str(FIXTURES),
             "--data-dir", str(self.data), "--now", NOW],
            capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        out = result.stdout.decode("utf-8")
        self.assertIn("Total: 5/12 sources ok, 8 added, 8 rows", out)
        self.assertEqual(len(out.strip().splitlines()), 13)  # one line per source + total
        self.assertEqual(len(read_rows(self.csv_path)), 8)
        self.assertEqual(self.status()["added"], 8)

    def test_utf8_without_bom_and_crlf_sheet_is_read(self):
        # Excel on Windows may save \r\n; the next write normalises it.
        self.csv_path.write_bytes((",".join(cn.COLUMNS) + "\r\n"
                                   "2026-12-01T05:00:00Z,,Herald Goa,goa,Older row,"
                                   "https://www.heraldgoa.in/older/,other,,fake,hide\r\n").encode("utf-8"))
        self.assertEqual(self.collect(), 0)
        rows = read_rows(self.csv_path)
        self.assertEqual(rows[-1]["status"], "hide")
        self.assertEqual(len(rows), 9)


# ------------------------------------------------------------------ robots.txt (stubbed, no network)


class RobotsTests(unittest.TestCase):
    URL = "https://news.example/feed/"

    def verdict(self, fake_get):
        with mock.patch.object(cn, "http_get", side_effect=fake_get):
            return cn.robots_verdict(self.URL, 5, {})

    def test_404_means_allowed(self):
        def fake_get(url, *args, **kwargs):
            raise cn.SourceError("HTTP 404", status=404)
        self.assertEqual(self.verdict(fake_get), "")

    def test_5xx_or_network_error_means_skip(self):
        def server_error(url, *args, **kwargs):
            raise cn.SourceError("HTTP 503", status=503)

        def no_network(url, *args, **kwargs):
            raise cn.SourceError("timed out")
        self.assertEqual(self.verdict(server_error), "robots.txt unreachable")
        self.assertEqual(self.verdict(no_network), "robots.txt unreachable")

    def test_disallow_blocks_and_allow_passes(self):
        self.assertEqual(self.verdict(lambda *a, **k: b"User-agent: *\nDisallow: /feed/\n"),
                         "blocked by robots.txt")
        self.assertEqual(self.verdict(lambda *a, **k: b"User-agent: *\nDisallow: /private/\n"), "")

    def test_robots_fetched_once_per_host(self):
        calls = []

        def fake_get(url, *args, **kwargs):
            calls.append(url)
            return b""
        cache = {}
        with mock.patch.object(cn, "http_get", side_effect=fake_get):
            cn.robots_verdict("https://news.example/feed/", 5, cache)
            cn.robots_verdict("https://news.example/other/feed/", 5, cache)
        self.assertEqual(calls, ["https://news.example/robots.txt"])

    def test_live_fetch_skips_source_when_blocked(self):
        def fake_get(url, *args, **kwargs):
            if url.endswith("/robots.txt"):
                return b"User-agent: *\nDisallow: /\n"
            raise AssertionError("the feed must not be requested")
        src = {"id": "x", "name": "X", "url": self.URL, "type": "goa"}
        with mock.patch.object(cn, "http_get", side_effect=fake_get):
            with self.assertRaises(cn.SourceError) as ctx:
                cn.fetch_live(src, 1000, {})
        self.assertEqual(str(ctx.exception), "blocked by robots.txt")


class ConfigFileTests(unittest.TestCase):
    def test_shipped_config_is_valid_and_complete(self):
        cfg = cn.load_config(CONFIG)
        self.assertEqual(len(cfg["sources"]), 12)
        self.assertEqual(cn.get_limits(cfg), {"max_age_days": 21, "max_rows": 2000, "max_bytes": 5000000})
        themes = [r["theme"] for r in cfg["theme_rules"]]
        self.assertEqual(themes[0], "deepfake-ai")
        self.assertEqual(len(themes), 11)

    def test_config_aliases_exist_in_the_real_places_file(self):
        real = cn.DEFAULT_DATA_DIR / "places.json"
        if not real.is_file():
            self.skipTest("data/places.json not present")
        rules = cn.Rules(cn.load_config(CONFIG), cn.load_places(real))
        self.assertEqual(rules.warnings, [])


if __name__ == "__main__":
    unittest.main()
