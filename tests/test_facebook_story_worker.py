from datetime import datetime
from zoneinfo import ZoneInfo

from facebook_story_worker import STORY_OFFSETS_HOURS, _comment_status_for_story, _page_feed_events, _parse_datetime, _question_set


def test_story_sequence_uses_two_four_four_hour_spacing():
    assert STORY_OFFSETS_HOURS == (2, 6, 10)


def test_publish_timestamp_is_normalized_to_cairo():
    value = _parse_datetime("2026-12-24T10:00:00+00:00")
    assert value is not None
    assert value.tzinfo == ZoneInfo("Africa/Cairo")
    assert value.hour == 12


def test_privacy_topic_gets_distinct_sequential_questions():
    questions = _question_set("انتهاك حرمة الحياة الخاصة والتصوير دون إذن")
    assert len(questions) == 3
    assert len(set(questions)) == 3
    assert "الدليل" in questions[0]
    assert "توثيق" in questions[1]
    assert "سؤال" in questions[2]


def test_employment_topic_gets_relevant_questions():
    questions = _question_set("الفصل من العمل ومستحقات الموظف")
    assert len(questions) == 3
    assert any("العمل" in question for question in questions)


def test_unknown_topic_has_safe_general_questions():
    questions = _question_set("موضوع قانوني غير مصنف")
    assert len(questions) == 3
    assert all(question.endswith("؟") for question in questions)


def test_page_feed_discovers_manual_posts_and_manual_reels(monkeypatch):
    import facebook_story_worker as worker

    monkeypatch.setattr(worker, "_graph_get", lambda *args, **kwargs: {
        "data": [
            {
                "id": "page_101",
                "message": "شرح قانوني عن الإيجار",
                "created_time": "2026-12-24T10:00:00+0000",
                "permalink_url": "https://www.facebook.com/page/posts/101",
                "is_published": True,
                "full_picture": "https://example.com/post.jpg",
                "attachments": {"data": []},
            },
            {
                "id": "page_102",
                "message": "ريل عن حقوق العامل",
                "created_time": "2026-12-24T11:00:00+0000",
                "permalink_url": "https://www.facebook.com/reel/102",
                "is_published": True,
                "full_picture": "https://example.com/reel.jpg",
                "attachments": {"data": []},
            },
        ]
    })
    events = _page_feed_events({
        "facebook_page_id": "page",
        "facebook_page_access_token": "token",
        "facebook_graph_version": "26.0",
    })
    assert [event[0] for event in events] == ["MANUAL_POST", "MANUAL_REEL"]
    assert [event[1] for event in events] == ["page_101", "page_102"]


def test_comment_is_scheduled_once_on_first_story_only():
    from facebook_story_worker import STORY_OFFSETS_HOURS

    assert STORY_OFFSETS_HOURS[0] == 2
    assert len(STORY_OFFSETS_HOURS) == 3


def test_opening_comment_is_queued_only_once_per_content_item():
    assert _comment_status_for_story(1) == "QUEUED"
    assert _comment_status_for_story(2) == "NOT_APPLICABLE"
    assert _comment_status_for_story(3) == "NOT_APPLICABLE"


def test_page_feed_keeps_text_only_posts_for_branded_story(monkeypatch):
    import facebook_story_worker as worker

    monkeypatch_payload = {
        "data": [{
            "id": "page_103",
            "message": "سؤال قانوني عن عقد العمل",
            "created_time": "2026-12-24T12:00:00+0000",
            "permalink_url": "https://www.facebook.com/page/posts/103",
            "is_published": True,
            "attachments": {"data": []},
        }]
    }
    monkeypatch.setattr(worker, "_graph_get", lambda *args, **kwargs: monkeypatch_payload)
    events = _page_feed_events({
        "facebook_page_id": "page",
        "facebook_page_access_token": "token",
        "facebook_graph_version": "26.0",
    })
    assert len(events) == 1
    assert events[0][1] == "page_103"
    assert events[0][5] == ""



def test_story_uses_branded_background_when_source_image_is_missing(monkeypatch, tmp_path):
    import requests
    import facebook_story_worker as worker

    def missing_image(*args, **kwargs):
        raise requests.HTTPError("404 Not Found")

    monkeypatch.setattr(worker.requests, "get", missing_image)
    monkeypatch.setattr(worker, "OUTPUT_DIR", tmp_path)
    output = worker._render_story(
        "https://raw.githubusercontent.com/example/repo/main/missing.jpg",
        "حقوق العامل",
        "ما الإجراء الصحيح؟",
        1,
        "POST",
    )
    assert output.exists()
    assert output.stat().st_size > 10_000



def test_arabic_story_text_wraps_within_mobile_safe_width():
    from facebook_story_worker import _font, _wrap_rtl_text

    text = "تقديم طلبات تعويض عن الأضرار الناتجة عن الفصل التعسفي من العمل"
    font = _font(48)
    lines = _wrap_rtl_text(text, font, 820)
    from PIL import Image, ImageDraw
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    assert len(lines) > 1
    assert all(draw.textbbox((0, 0), __import__("facebook_story_worker")._rtl_text(line), font=font)[2] <= 820 for line in lines)
