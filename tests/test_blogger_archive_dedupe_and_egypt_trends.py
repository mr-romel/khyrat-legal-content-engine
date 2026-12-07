from blogger_worker import dedupe_blogger_topics, duplicate_blogger_hero_image_post_ids
from egypt_trends import map_trend_to_legal_topic


class _Request:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


class _Posts:
    def __init__(self, items):
        self.items = items
        self.deleted = []

    def list(self, **kwargs):
        return _Request({"items": self.items})

    def delete(self, blogId, postId):
        self.deleted.append(postId)
        return _Request({})


class _Service:
    def __init__(self, items):
        self.resource = _Posts(items)

    def posts(self):
        return self.resource


def test_blogger_archive_dedupe_preserves_same_title_with_different_article_body():
    service = _Service([
        {"id": "old", "title": "حقوق العامل في الأجر", "content": '<img src="https://img.test/a.jpg"> نص قديم', "published": "2026-11-01T10:00:00Z"},
        {"id": "new", "title": "حقوق العامل في الأجر", "content": '<img src="https://img.test/b.jpg"> نص جديد', "published": "2026-12-01T10:00:00Z"},
        {"id": "other", "title": "النفقة الزوجية", "content": "موضوع مختلف", "published": "2026-12-02T10:00:00Z"},
    ])

    deleted = dedupe_blogger_topics(service, "blog", [])

    # Same title with a different article body is not proof of duplication.
    assert deleted == 0
    assert service.resource.deleted == []


def test_blogger_archive_detects_reused_live_hero_image_urls():
    service = _Service([
        {"id": "first", "title": "عنوان أول", "content": '<figure><img src="https://img.test/shared.jpg"></figure>', "published": "2026-11-01T10:00:00Z"},
        {"id": "second", "title": "عنوان ثان", "content": '<figure><img src="https://img.test/shared.jpg?size=large"></figure>', "published": "2026-11-02T10:00:00Z"},
        {"id": "third", "title": "عنوان ثالث", "content": '<img src="https://img.test/unique.jpg">', "published": "2026-11-03T10:00:00Z"},
    ])

    duplicates = duplicate_blogger_hero_image_post_ids(service, "blog")

    assert duplicates == {"second"}


def test_egypt_trend_mapper_turns_salary_and_weather_trends_into_egyptian_legal_angles():
    salary = map_trend_to_legal_topic("زيادة المرتبات في مصر")
    weather = map_trend_to_legal_topic("أمطار نوة قاسم في الإسكندرية")

    assert salary and "الأجر" in salary["topic"]
    assert weather and "التعويض" in weather["topic"]
    assert map_trend_to_legal_topic("نتيجة مباراة كرة قدم") is None
