from datetime import datetime
from zoneinfo import ZoneInfo

from facebook_story_worker import STORY_OFFSETS_HOURS, _parse_datetime, _question_set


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
