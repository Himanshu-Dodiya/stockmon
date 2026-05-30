"""Tests for the BSE announcement parser."""
from bsewatch.models import parse_announcement, Announcement


# A realistic row as returned by the live BSE announcements API.
REAL_ROW = {
    "NEWSID": "c1237fef-d6eb-44e6-9238-caba2dccf571",
    "SCRIP_CD": 506109,
    "NEWSSUB": "Board Comments On Fine Levied By The Exchange",
    "DT_TM": "2026-05-30T13:37:25.91",
    "NEWS_DT": "2026-05-30T13:37:25.91",
    "ATTACHMENTNAME": "0f7b8cf0-867e-4d1f-b17b-7e57fc6bcdc8.pdf",
    "MORE": "",
    "HEADLINE": "In continuation of our letter dated May 28, 2026, please find enclosed Board comments.",
    "CATEGORYNAME": "Company Update",
    "SLONGNAME": "Genesys International Corporation Ltd",
    "SUBCATNAME": "General",
}


def test_parse_real_row():
    ann = parse_announcement(REAL_ROW, fallback_scrip="506109")
    assert ann.news_id == "c1237fef-d6eb-44e6-9238-caba2dccf571"
    assert ann.scrip_code == "506109"
    assert ann.company == "Genesys International Corporation Ltd"
    assert ann.headline == "In continuation of our letter dated May 28, 2026, please find enclosed Board comments."
    assert ann.subject == "Board Comments On Fine Levied By The Exchange"
    assert ann.category == "Company Update"
    assert ann.subcategory == "General"
    assert ann.pdf_url == "https://www.bseindia.com/xml-data/corpfiling/AttachLive/0f7b8cf0-867e-4d1f-b17b-7e57fc6bcdc8.pdf"
    assert ann.news_dt == "2026-05-30T13:37:25.91"


def test_scrip_cd_integer_coerced_to_string():
    """SCRIP_CD comes as an int from the API; must be stored as string."""
    ann = parse_announcement({"NEWSID": "x", "SCRIP_CD": 532540}, fallback_scrip="")
    assert ann.scrip_code == "532540"


def test_missing_newsid_gets_synthetic_id():
    row = {
        "SCRIP_CD": "506109",
        "HEADLINE": "Test headline",
        "NEWS_DT": "2026-01-01",
    }
    ann = parse_announcement(row)
    assert ann.news_id.startswith("syn_")
    # Same inputs produce the same synthetic id (deterministic).
    ann2 = parse_announcement(row)
    assert ann.news_id == ann2.news_id


def test_empty_attachment_gives_empty_pdf_url():
    row = {**REAL_ROW, "ATTACHMENTNAME": "", "NEWSID": "y"}
    ann = parse_announcement(row)
    assert ann.pdf_url == ""


def test_no_attachment_key_gives_empty_pdf_url():
    row = {k: v for k, v in REAL_ROW.items() if k != "ATTACHMENTNAME"}
    row["NEWSID"] = "z"
    ann = parse_announcement(row)
    assert ann.pdf_url == ""


def test_html_tags_stripped_from_fields():
    row = {**REAL_ROW, "SLONGNAME": "<b>Some &amp; Company</b>", "NEWSID": "a"}
    ann = parse_announcement(row)
    assert ann.company == "Some & Company"


def test_fallback_scrip_used_when_scrip_cd_missing():
    row = {"NEWSID": "b", "HEADLINE": "Test"}
    ann = parse_announcement(row, fallback_scrip="999999")
    assert ann.scrip_code == "999999"


def test_raw_json_is_valid():
    import json
    ann = parse_announcement(REAL_ROW)
    data = json.loads(ann.raw_json)
    assert data["NEWSID"] == REAL_ROW["NEWSID"]
