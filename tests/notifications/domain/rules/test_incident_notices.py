from uuid import uuid4

from app.modules.notifications.domain.rules.incident_notices import (
    batch_queueing_lock,
    creates_items,
    needs_delivery,
    notice_channels,
    notice_text,
)


def test_channels_keep_the_known_values_in_a_stable_order() -> None:
    assert notice_channels(["sms", "in_app", "fax", "sms"]) == ("in_app", "sms")
    assert notice_channels([]) == ()


def test_items_exist_for_in_app_or_push_and_delivery_runs_for_push_or_sms() -> None:
    assert creates_items(["in_app"]) and creates_items(["push"])
    assert not creates_items(["sms"])
    assert needs_delivery(["push"]) and needs_delivery(["sms"])
    assert not needs_delivery(["in_app"])


def test_the_text_is_in_the_recipient_language_else_russian_else_any() -> None:
    texts = {"ru": "Текст", "kk": "Мәтін"}

    assert notice_text(texts, "kk") == "Мәтін"
    assert notice_text(texts, "en") == "Текст"
    assert notice_text(texts, None) == "Текст"
    assert notice_text({"en": "Text"}, "kk") == "Text"
    assert notice_text({}, "ru") is None


def test_each_batch_of_one_notice_has_its_own_lock() -> None:
    notice_id = uuid4()

    assert batch_queueing_lock(notice_id, 2) == (
        f"notifications.deliver_incident_notice_batch:{notice_id}:2"
    )
