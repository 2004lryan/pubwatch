import datetime as dt
import io
import re
import json
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET

import pytest

from pubwatch import State, load_config, merge_versions
from pubwatch.cli import main
from pubwatch.core import parse_work
from pubwatch.openalex import Client, OpenAlexError

TODAY = dt.date(2026, 12, 15)


def work(wid, title, date, venue="Journal of Tests", type_="article", doi=None, pdf=None, authors=("Ada Lovelace",)):
    return {
        "id": f"https://openalex.org/{wid}",
        "doi": doi,
        "display_name": title,
        "publication_date": date,
        "type": type_,
        "primary_location": {"source": {"display_name": venue} if venue else None, "landing_page_url": f"https://x/{wid}"},
        "best_oa_location": {"pdf_url": pdf} if pdf else None,
        "open_access": {"oa_url": None},
        "authorships": [{"author": {"display_name": a}} for a in authors],
    }


class FakeOpenAlex:
    """Answers /works by author filter and /authors searches; records every URL."""

    def __init__(self, by_author, authors=()):
        self.by_author = by_author
        self.authors = list(authors)
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        parsed = urllib.parse.urlparse(url)
        query = dict(urllib.parse.parse_qsl(parsed.query))
        if parsed.path == "/authors":
            return {"results": self.authors}
        author_filter = query["filter"].split(",")[0]
        results = []
        for key in author_filter.split(":", 1)[1].split("|"):
            results += self.by_author.get(key, [])
        since = query["filter"].split("from_publication_date:")[1]
        results = [r for r in results if r["publication_date"] >= since]
        return {"results": results, "meta": {"next_cursor": None}}


def client(fake):
    return Client(fetch=fake, sleep=lambda s: None, interval=0)


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "pubwatch.toml"
    path.write_text(
        """
[settings]
title = "Watch list"
lookback_days = 60

[[person]]
name = "Ada"
openalex = ["https://openalex.org/A111", "A112"]

[[person]]
name = "Bo"
orcid = "https://orcid.org/0000-0002-9322-3515"
""",
        encoding="utf-8",
    )
    return path


FAKE = {
    "A111": [
        work("W1", "Calibration transfer under drift", "2026-12-01", doi="https://doi.org/10.1/x", pdf="https://p/1.pdf"),
        work("W2", "Calibration Transfer under Drift", "2026-11-02", venue="arXiv (Cornell University)", type_="preprint"),
        work("W9", "An old paper", "2025-01-01"),
    ],
    "A112": [work("W3", "Spectra & <markup>", "2026-11-20", venue=None)],
    "0000-0002-9322-3515": [work("W1", "Calibration transfer under drift", "2026-12-01", doi="https://doi.org/10.1/x")],
}


def test_load_config_normalises_ids(config):
    cfg = load_config(str(config))
    assert [p.openalex for p in cfg.people] == [["A111", "A112"], []]
    assert cfg.people[1].orcid == "0000-0002-9322-3515"
    assert cfg.people[0].filter() == "author.id:A111|A112"
    assert cfg.lookback_days == 60


@pytest.mark.parametrize(
    "body,message",
    [
        ('[[person]]\nname = "X"\n', "OpenAlex author id or an ORCID"),
        ('[[person]]\nname = "X"\nopenalex = "W123"\n', "not an OpenAlex author id"),
        ('[[person]]\nname = "X"\norcid = "123"\n', "not an ORCID"),
        ("[settings]\n", "no [[person]]"),
    ],
)
def test_config_errors(tmp_path, body, message):
    path = tmp_path / "bad.toml"
    path.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=re.escape(message)):
        load_config(str(path))


def test_published_version_absorbs_preprint_and_people_merge():
    works = [
        parse_work(FAKE["A111"][1], "Ada"),
        parse_work(FAKE["A111"][0], "Ada"),
        parse_work(FAKE["0000-0002-9322-3515"][0], "Bo"),
    ]
    merged = merge_versions(works)
    assert len(merged) == 1
    (paper,) = merged
    assert paper.id == "W1" and not paper.is_preprint
    assert paper.versions == ["W2"]
    assert paper.people == ["Ada", "Bo"]
    assert paper.pdf == "https://p/1.pdf"


def test_check_lists_new_works_once(config, tmp_path, capsys):
    fake = FakeOpenAlex(FAKE)
    state = tmp_path / "state.json"
    args = ["check", "-c", str(config), "--state", str(state), "--format", "json"]
    assert main(args, today=TODAY, client=client(fake)) == 0
    first = json.loads(capsys.readouterr().out)
    assert [w["id"] for w in first] == ["W1", "W3"]  # newest first; the 2025 paper is outside the window
    assert first[0]["people"] == ["Ada", "Bo"] and first[0]["versions"] == ["W2"]
    assert all("from_publication_date:" in urllib.parse.unquote(u) for u in fake.urls if "/works" in u)

    assert main(args, today=TODAY, client=client(fake)) == 0
    assert json.loads(capsys.readouterr().out) == []
    saved = json.loads(state.read_text())["seen"]
    assert set(saved) == {"W1", "W2", "W3"}

    assert main(args + ["--all"], today=TODAY, client=client(fake)) == 0
    assert len(json.loads(capsys.readouterr().out)) == 2


def test_preprint_seen_earlier_hides_published_version(config, tmp_path, capsys):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({"seen": {"W2": "2026-11-03"}}))
    assert main(["check", "-c", str(config), "--state", str(state), "--format", "json"], today=TODAY, client=client(FakeOpenAlex(FAKE))) == 0
    assert [w["id"] for w in json.loads(capsys.readouterr().out)] == ["W3"]


def test_markdown_and_rss(config, tmp_path, capsys):
    fake = FakeOpenAlex(FAKE)
    assert main(["check", "-c", str(config), "--state", "none"], today=TODAY, client=client(fake)) == 0
    md = capsys.readouterr().out
    assert md.startswith("# Watch list")
    assert "## Ada & Bo" in md and "[PDF](https://p/1.pdf)" in md
    assert "[Calibration transfer under drift](https://doi.org/10.1/x)" in md

    out = tmp_path / "feed.xml"
    assert main(["check", "-c", str(config), "--state", "none", "--format", "rss", "-o", str(out)], today=TODAY, client=client(fake)) == 0
    channel = ET.parse(out).getroot().find("channel")
    titles = [i.findtext("title") for i in channel.findall("item")]
    assert titles == ["Calibration transfer under drift", "Spectra & <markup>"]
    # The merged record keeps the guid of its earliest version (the preprint), so feed readers see one entry.
    assert channel.findall("item")[0].findtext("guid") == "W2"


def test_dry_run_leaves_state(config, tmp_path, capsys):
    state = tmp_path / "state.json"
    main(["check", "-c", str(config), "--state", str(state), "--dry-run"], today=TODAY, client=client(FakeOpenAlex(FAKE)))
    assert not state.exists()


def test_retries_rate_limits_then_succeeds():
    calls = []
    slept = []

    def flaky(url):
        calls.append(url)
        if len(calls) < 3:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {"Retry-After": "2"}, io.BytesIO())
        return {"results": [], "meta": {}}

    c = Client(fetch=flaky, sleep=slept.append, interval=0)
    assert c.get("/works", {"filter": "x"}) == {"results": [], "meta": {}}
    assert len(calls) == 3 and slept == [2.0, 2.0]


def test_gives_up_with_clear_error():
    def down(url):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO())

    with pytest.raises(OpenAlexError, match="HTTP 403"):
        Client(fetch=down, sleep=lambda s: None, interval=0).get("/works", {})


def test_api_key_is_sent(monkeypatch):
    seen = []
    monkeypatch.setenv("OPENALEX_API_KEY", "k123")
    Client(fetch=lambda u: seen.append(u) or {"results": []}, sleep=lambda s: None).get("/authors", {"search": "x"})
    assert "api_key=k123" in seen[0]


def test_find_prints_candidates_and_snippet(capsys):
    fake = FakeOpenAlex(
        {},
        authors=[
            {
                "id": "https://openalex.org/A5086198262",
                "display_name": "Yoshua Bengio",
                "orcid": "https://orcid.org/0000-0002-9322-3515",
                "works_count": 1383,
                "last_known_institutions": [{"display_name": "Mila"}],
                "topics": [{"display_name": "Deep learning"}],
            }
        ],
    )
    assert main(["find", "Yoshua Bengio"], client=client(fake)) == 0
    out = capsys.readouterr().out
    assert "A5086198262  Yoshua Bengio  works=1383  orcid=0000-0002-9322-3515" in out
    assert 'openalex = ["A5086198262"]' in out


def test_missing_config_is_reported(tmp_path, capsys):
    assert main(["check", "-c", str(tmp_path / "nope.toml")]) == 1
    assert "pubwatch:" in capsys.readouterr().err


def test_preprint_reported_before_the_window_hides_the_journal_version(config, tmp_path, capsys):
    """The preprint was reported months ago and has left the look-back window; its journal version appears now."""
    state = tmp_path / "state.json"
    early = {"A111": [work("W2", "Calibration Transfer under Drift", "2026-05-01", venue="arXiv", type_="preprint")]}
    args = ["check", "-c", str(config), "--state", str(state), "--format", "json"]
    assert main(args + ["--lookback", "400"], today=TODAY, client=client(FakeOpenAlex(early))) == 0
    assert [w["id"] for w in json.loads(capsys.readouterr().out)] == ["W2"]

    later = {"A111": [work("W1", "Calibration transfer under drift", "2026-12-01", doi="https://doi.org/10.1/x")]}
    assert main(args, today=TODAY, client=client(FakeOpenAlex(later))) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert "calibrationtransferunderdrift" in json.loads(state.read_text())["titles"]


def test_distinct_works_with_generic_titles_stay_apart(tmp_path):
    works = [parse_work(work("W7", "Editorial", "2026-12-01"), "Ada"), parse_work(work("W8", "Editorial", "2026-11-01"), "Ada")]
    assert [w.id for w in merge_versions(works)] == ["W7", "W8"]
    state = State(str(tmp_path / "s.json"))
    state.mark(works[:1])
    assert state.is_new(works[1])


def test_same_doi_merges_even_with_different_titles():
    a = parse_work(work("W1", "A study of spectra", "2026-12-01", doi="https://doi.org/10.1/X"), "Ada")
    b = parse_work(work("W5", "A study of spectra (corrected)", "2026-12-02", doi="https://doi.org/10.1/x"), "Bo")
    (paper,) = merge_versions([a, b])
    assert paper.people == ["Ada", "Bo"]


def test_rss_drops_characters_xml_forbids(tmp_path):
    from pubwatch.render import rss

    bad = parse_work(work("W1", "Bad \x01 title \x0b here", "2026-12-01"), "Ada")
    text = rss([bad], "Feed \x02", "https://x", dt.datetime(2026, 12, 15, tzinfo=dt.timezone.utc))
    root = ET.fromstring(text)
    assert root.find("channel/item/title").text == "Bad  title here"


def test_requests_are_spaced():
    slept = []
    c = Client(fetch=lambda u: {"results": []}, sleep=slept.append, interval=0.5)
    c.get("/works", {})
    c.get("/works", {})
    assert len(slept) == 1 and 0.45 < slept[0] <= 0.5


def test_server_errors_back_off_exponentially():
    calls, slept = [], []

    def unavailable(url):
        calls.append(url)
        if len(calls) <= 3:
            raise urllib.error.HTTPError(url, 503, "Unavailable", {}, io.BytesIO())
        return {"results": []}

    Client(fetch=unavailable, sleep=slept.append, interval=0).get("/works", {})
    assert slept == [1.0, 2.0, 4.0] and len(calls) == 4


def test_output_is_utf8_whatever_the_console_encoding(config, monkeypatch):
    """A redirected stdout on Windows uses the ANSI code page; the RSS feed says UTF-8, so write UTF-8."""
    raw = io.BytesIO()
    monkeypatch.setattr("sys.stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.setattr("sys.stderr", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))
    fake = FakeOpenAlex({"A111": [work("W9", "Spektren aus Łódź", "2026-12-01", authors=("Ewa Zimoń",))]})
    assert main(["check", "-c", str(config), "--state", "none", "--format", "rss"], today=TODAY, client=client(fake)) == 0
    import sys

    sys.stdout.flush()
    channel = ET.fromstring(raw.getvalue()).find("channel")
    assert channel.find("item").findtext("title") == "Spektren aus Łódź"


def test_feed_entry_keeps_its_guid_when_the_journal_version_appears(config, tmp_path):
    """A whole-window feed regenerated each week: the preprint's entry must not come back as a new item."""
    args = ["check", "-c", str(config), "--all", "--dry-run", "--format", "rss", "-o", str(tmp_path / "feed.xml")]

    def guids(by_author):
        assert main(args, today=TODAY, client=client(FakeOpenAlex(by_author))) == 0
        return [i.findtext("guid") for i in ET.parse(tmp_path / "feed.xml").getroot().iter("item")]

    preprint = work("W2", "Calibration Transfer under Drift", "2026-11-02", venue="arXiv", type_="preprint")
    published = work("W1", "Calibration transfer under drift", "2026-12-01", doi="https://doi.org/10.1/x")
    assert guids({"A111": [preprint]}) == ["W2"]
    assert guids({"A111": [published, preprint]}) == ["W2"]
