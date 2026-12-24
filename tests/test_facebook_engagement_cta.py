from social_content import append_facebook_engagement_cta, facebook_engagement_question


def test_privacy_topics_get_binary_evidence_question():
    question = facebook_engagement_question("انتهاك حرمة الحياة الخاصة ونشر الصور")
    assert "أحتفظ أو أمسح" in question
    assert "الدليل" in question


def test_employment_topics_get_written_decision_question():
    question = facebook_engagement_question("الفصل التعسفي في قانون العمل")
    assert "هطلب أو همشي" in question
    assert "شفهيًا" in question


def test_cta_is_added_before_existing_hashtags_and_is_idempotent():
    original = "معلومة قانونية مهمة\n\n#قانون #محامي"
    result = append_facebook_engagement_cta(original, "انتهاك الخصوصية")
    assert result.index("أحتفظ أو أمسح") < result.index("#قانون")
    assert result.count("هتابع أول 5 تعليقات") == 1
    assert append_facebook_engagement_cta(result, "انتهاك الخصوصية") == result


def test_empty_copy_stays_empty_and_generic_topic_has_question():
    assert append_facebook_engagement_cta("", "موضوع عام") == ""
    assert "كلمة واحدة" in facebook_engagement_question("موضوع عام")
