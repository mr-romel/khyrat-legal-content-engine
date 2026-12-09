from datetime import date
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from prepare_facebook_group_queue import build_queue, build_group_copy


def _group(name, tags="", **overrides):
    row = {
        "group_name": name,
        "group_url": f"https://www.facebook.com/groups/{name.replace(' ', '-')}",
        "area": "الهرم",
        "category": "general",
        "topic_tags": tags,
        "allow_external_links": "YES",
        "post_as": "PROFILE",
        "priority": "5",
        "min_gap_days": "7",
        "last_posted_at": "",
        "active": "YES",
        "rules": "محتوى توعوي مسموح",
    }
    row.update(overrides)
    return row


def test_group_queue_only_selects_topic_tag_matches_or_unrestricted_groups():
    groups = [
        _group("cyber-law", "الابتزاز الإلكتروني"),
        _group("employment-law", "قانون العمل, إنهاء الخدمة"),
        _group("general-community", ""),
    ]
    queue = build_queue(
        groups,
        "شرح مبسط عن الابتزاز الإلكتروني وحفظ الأدلة الرقمية.",
        "https://example.com/article",
        date(2026, 12, 9),
        limit=8,
        topic="الابتزاز الإلكتروني",
    )
    names = [item["group_name"] for item in queue]
    assert "cyber-law" in names
    assert "general-community" in names
    assert "employment-law" not in names


def test_group_copy_omits_external_link_when_group_rules_disallow_links():
    text = build_group_copy(
        _group("no-links", allow_external_links="NO"),
        "معلومة قانونية مختصرة.",
        "https://example.com/article",
    )
    assert "example.com" not in text
    assert "معلومة قانونية مختصرة" in text


def test_group_queue_respects_cooldown_and_daily_cap():
    groups = [
        _group("recently-posted", last_posted_at="2026-12-08", min_gap_days="7"),
        _group("eligible-1"),
        _group("eligible-2"),
    ]
    queue = build_queue(
        groups,
        "معلومة قانونية عامة.",
        "",
        date(2026, 12, 9),
        limit=1,
    )
    assert len(queue) == 1
    assert queue[0]["group_name"] == "eligible-1"
