"""Tests for the notification formatter and the summary/labelling helpers."""
from bsewatch.models import Announcement
from bsewatch.notifier import format_announcement
from bsewatch.summary import build_summary, derive_update_type, format_published


def ann(**kwargs) -> Announcement:
    defaults = dict(
        news_id="x",
        scrip_code="506109",
        company="Test Co",
        headline="",
        subject="",
        category="",
        subcategory="",
        detail="",
        pdf_url="",
        news_dt="",
    )
    defaults.update(kwargs)
    return Announcement(**defaults)


# ---- derive_update_type --------------------------------------------------
def test_update_type_combines_category_and_subcategory():
    a = ann(category="Board Meeting", subcategory="Outcome of Board Meeting")
    assert derive_update_type(a) == "Board Meeting › Outcome of Board Meeting"


def test_update_type_drops_noise_subcategory():
    a = ann(category="Company Update", subcategory="General")
    assert derive_update_type(a) == "Company Update"


def test_update_type_falls_back_when_empty():
    a = ann(category="", subcategory="")
    assert derive_update_type(a) == "Disclosure"


# ---- build_summary -------------------------------------------------------
def test_summary_combines_distinct_fields():
    a = ann(subject="Outcome of Board Meeting",
            headline="Audited Financial Results for FY26")
    s = build_summary(a)
    assert "Outcome of Board Meeting" in s
    assert "Audited Financial Results for FY26" in s


def test_summary_dedupes_substring_fields():
    a = ann(subject="Credit Rating", headline="Credit Rating")
    assert build_summary(a) == "Credit Rating"


def test_summary_handles_no_text():
    a = ann()
    assert "No summary" in build_summary(a)


def test_summary_truncates():
    a = ann(subject="x" * 900)
    assert build_summary(a, max_len=100).endswith("…")


# ---- format_published ----------------------------------------------------
def test_published_normalised():
    assert format_published("2026-05-30T13:37:25.91") == "2026-05-30 13:37"


def test_published_passthrough_on_garbage():
    assert format_published("not a date") == "not a date"


def test_published_empty():
    assert format_published("") == ""


# ---- format_announcement (full template) ---------------------------------
def test_template_has_all_labelled_fields():
    a = ann(
        company="Affordable Robotic & Automation Ltd",
        subject="Outcome of Board Meeting",
        category="Board Meeting",
        subcategory="Outcome of Board Meeting",
        pdf_url="https://www.bseindia.com/xml-data/corpfiling/AttachLive/f.pdf",
        news_dt="2026-05-30T18:42:11.5",
    )
    text = format_announcement(a)
    assert "Affordable Robotic" in text
    assert "<b>Update Type:</b> Board Meeting › Outcome of Board Meeting" in text
    assert "<b>Summary:</b>" in text
    assert "<b>Source:</b> BSE" in text
    assert "<b>Announcement:</b>" in text
    assert "<b>Published:</b> 2026-05-30 18:42" in text


def test_template_omits_link_when_no_pdf():
    a = ann(subject="Dividend", category="Corp. Action", subcategory="Dividend")
    text = format_announcement(a)
    assert "<b>Announcement:</b>" not in text
    assert "<b>Source:</b> BSE" in text


def test_html_in_company_name_escaped():
    a = ann(company="<script>alert(1)</script>", subject="Test")
    text = format_announcement(a)
    assert "<script>" not in text
    assert "&lt;script&gt;" in text
