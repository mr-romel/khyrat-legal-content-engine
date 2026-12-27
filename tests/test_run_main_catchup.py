from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))



def test_catch_up_detects_swallowed_image_qa_failure():
    import run_main

    before = {"الحالة": "READY", "Facebook Post ID": "", "LinkedIn Post ID": ""}
    after = {
        "الحالة": "FAILED",
        "آخر خطأ": "IMAGE_QA_BLOCKED: no image passed semantic QA",
        "Facebook Post ID": "",
        "LinkedIn Post ID": "",
    }
    assert run_main._catch_up_row_failure(before, after) == "IMAGE_QA_BLOCKED: no image passed semantic QA"


def test_catch_up_detects_return_without_new_social_post_id():
    import run_main

    before = {"الحالة": "READY", "Facebook Post ID": "", "LinkedIn Post ID": ""}
    after = {"الحالة": "PROCESSING", "Facebook Post ID": "", "LinkedIn Post ID": ""}
    assert "without a newly confirmed" in run_main._catch_up_row_failure(before, after)


def test_catch_up_accepts_only_new_social_post_ids():
    import run_main

    before = {"Facebook Post ID": "old-fb", "LinkedIn Post ID": ""}
    after = {"Facebook Post ID": "old-fb", "LinkedIn Post ID": "new-li"}
    assert run_main._new_social_post_ids(before, after) == {"new-li"}
    assert run_main._catch_up_row_failure(
        {"الحالة": "READY", "Facebook Post ID": "", "LinkedIn Post ID": ""},
        {"الحالة": "PUBLISHED", "Facebook Post ID": "new-fb", "LinkedIn Post ID": ""},
    ) == ""



def test_reel_source_context_rejects_published_topic_copy_mismatch(monkeypatch, tmp_path):
    import run_main

    row = {
        "ID": "row-123",
        "الموضوع": "عقد تقديم خدمات",
        "المحتوى": "المرافق العامة والخدمات العامة.",
        "Facebook Status": "PUBLISHED",
        "Facebook Post ID": "post-123",
        "LinkedIn Status": "",
        "LinkedIn Post ID": "",
        "الحالة": "PUBLISHED",
    }
    source_path = tmp_path / "reel_source.json"
    source_path.write_text('{"stale": true}', encoding="utf-8")
    monkeypatch.setattr(run_main, "REEL_SOURCE_PATH", source_path)
    monkeypatch.setattr(run_main, "get_values", lambda *args, **kwargs: [["header"], ["row"]])
    monkeypatch.setattr(run_main, "row_to_dict", lambda raw: row)
    monkeypatch.setattr(run_main.production_main, "_is_bad_published_image", lambda value: False)
    monkeypatch.setattr(run_main.production_main, "_topic_post_aligned", lambda topic, post: False)

    run_main._write_reel_source_context(
        service=object(),
        config={"sheet_id": "sheet", "sheet_range": "Content!A:BG"},
        sheet_name="Content",
        row_number=2,
    )

    assert not source_path.exists()


def test_reel_source_context_keeps_matching_published_topic_copy(monkeypatch, tmp_path):
    import json
    import run_main

    row = {
        "ID": "row-456",
        "الموضوع": "تعويض نزع الملكية",
        "المحتوى": "تعويض نزع الملكية يرتبط بتقدير قيمة العقار.",
        "Facebook Status": "PUBLISHED",
        "Facebook Post ID": "post-456",
        "LinkedIn Status": "",
        "LinkedIn Post ID": "",
        "الحالة": "PUBLISHED",
    }
    source_path = tmp_path / "reel_source.json"
    monkeypatch.setattr(run_main, "REEL_SOURCE_PATH", source_path)
    monkeypatch.setattr(run_main, "get_values", lambda *args, **kwargs: [["header"], ["row"]])
    monkeypatch.setattr(run_main, "row_to_dict", lambda raw: row)
    monkeypatch.setattr(run_main.production_main, "_is_bad_published_image", lambda value: False)
    monkeypatch.setattr(run_main.production_main, "_topic_post_aligned", lambda topic, post: True)

    run_main._write_reel_source_context(
        service=object(),
        config={"sheet_id": "sheet", "sheet_range": "Content!A:BG"},
        sheet_name="Content",
        row_number=2,
    )

    saved = json.loads(source_path.read_text(encoding="utf-8"))
    assert saved["source_id"] == "row-456"
    assert saved["topic"] == row["الموضوع"]
    assert saved["post"] == row["المحتوى"]
