import json
from types import SimpleNamespace

import pytest

from dent_bot.api import BaleBotApi, BotApiError, TelegramBotApi
from dent_bot.site_exam_purchases import RENEW_AFTER_SECONDS, STATE_KEY, dispatch_site_exam_purchases

SETTINGS = SimpleNamespace(owner_id=12, platform="telegram")


class FakeState:
    def __init__(self):
        self.values = {}

    def runtime_value(self, key):
        return self.values.get(key, "")

    def set_runtime_value(self, key, value):
        self.values[key] = value

    @property
    def saved(self):
        return json.loads(self.values[STATE_KEY])


class FakeApi:
    def __init__(self):
        self.chat = {}
        self.sent = []
        self.edits = []
        self.next_id = 100
        self.send_error = None
        self.delete_error = None

    def send(self, chat_id, text, keyboard, *, silent=False):
        if self.send_error:
            raise self.send_error
        self.next_id += 1
        self.chat[self.next_id] = text
        self.sent.append((chat_id, text, silent))
        return {"message_id": self.next_id}

    def call(self, method, payload):
        assert method == "deleteMessage" and payload["chat_id"] == 12
        if self.delete_error:
            raise self.delete_error
        self.chat.pop(payload["message_id"], None)
        return True

    def edit(self, chat_id, message_id, text, keyboard):
        self.chat[message_id] = text
        self.edits.append(message_id)
        return {}


class FakeSite:
    def __init__(self, *orders):
        self.orders = list(orders)

    def site_exam_purchases(self, owner_id, *, known_revision="", limit=15):
        assert owner_id == 12
        revision = str([o["orderId"] for o in self.orders])
        if known_revision == revision:
            return {"success": True, "revision": revision, "unchanged": True}
        items = sorted(self.orders, key=lambda o: -o["verifiedEpoch"])[:limit]
        bucket = {"count": len(self.orders), "amountRials": 450000 * len(self.orders)}
        return {"success": True, "revision": revision, "unchanged": False, "items": items, "today": bucket, "total": bucket}


def order(order_id, epoch=None, name=None):
    return {
        "orderId": order_id, "title": "اندو نظری ۱", "payerName": name or f"خریدار{order_id}",
        "studentNumber": "40211272991", "amountRials": 450000, "trackingRef": f"ref{order_id}",
        "verifiedAt": "2026-12-25T10:00:00+03:30", "verifiedEpoch": epoch or order_id * 10,
    }


def run(api, state, site, now=1000.0):
    return dispatch_site_exam_purchases(settings=SETTINGS, api=api, state=state, site_api=site, now=now)


def test_only_the_latest_list_stays_in_the_chat():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    assert run(api, state, site) == "refreshed"
    assert api.sent[-1][2] is True and "🆕" not in api.sent[-1][1]
    assert run(api, state, site) == "unchanged"
    for order_id in (2, 3):
        site.orders.append(order(order_id))
        assert run(api, state, site) == "sent"
        assert len(api.chat) == 1
    chat_id, text, silent = api.sent[-1]
    assert chat_id == 12 and silent is False
    assert "خرید جدید آزمون سایت" in text and "ref3" in text
    assert text.count("🆕") == 1
    assert all(name in text for name in ("خریدار1", "خریدار2", "خریدار3"))
    assert "۴۵٬۰۰۰ تومان" in text
    assert "۱۱ دی: " in text and "امروز" not in text


def test_several_purchases_between_polls_share_one_message():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    run(api, state, site)
    site.orders += [order(2), order(3)]
    assert run(api, state, site) == "sent"
    assert "۲ خرید جدید" in api.sent[-1][1] and api.sent[-1][1].count("🆕") == 2


def test_late_verified_lower_order_id_is_new_but_refund_backfill_is_not():
    api, state = FakeApi(), FakeState()
    site = FakeSite(*[order(i) for i in range(5, 21)])
    run(api, state, site)
    site.orders.append(order(2, epoch=500))
    assert run(api, state, site) == "sent"
    site.orders = [o for o in site.orders if o["orderId"] != 20]
    assert run(api, state, site) == "no-new-purchase"
    assert len(api.sent) == 2


def test_failed_send_is_retried_and_keeps_the_old_list():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    run(api, state, site)
    site.orders.append(order(2))
    api.send_error = BotApiError("timeout", transient=True)
    with pytest.raises(BotApiError):
        run(api, state, site)
    assert len(api.chat) == 1
    api.send_error = None
    assert run(api, state, site) == "sent"
    assert len(api.chat) == 1


def test_temporary_delete_failure_is_retried_without_a_new_purchase():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    run(api, state, site)
    site.orders.append(order(2))
    api.delete_error = BotApiError("Too Many Requests", transient=True)
    assert run(api, state, site) == "sent"
    assert len(api.chat) == 2
    api.delete_error = None
    assert run(api, state, site) == "unchanged"
    assert len(api.chat) == 1 and state.saved["oldMessageIds"] == []


def test_undeletable_message_is_shrunk_and_missing_one_is_forgotten():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    run(api, state, site)
    site.orders.append(order(2))
    api.delete_error = BotApiError("Bad Request: message can't be deleted")
    run(api, state, site)
    assert api.edits == [101] and state.saved["oldMessageIds"] == []
    site.orders.append(order(3))
    api.delete_error = BotApiError("Bad Request: message to delete not found")
    run(api, state, site)
    assert api.edits == [101] and state.saved["oldMessageIds"] == []


def test_list_is_silently_renewed_before_the_delete_limit():
    api, state, site = FakeApi(), FakeState(), FakeSite(order(1))
    run(api, state, site, now=1000)
    assert run(api, state, site, now=1000 + RENEW_AFTER_SECONDS - 1) == "unchanged"
    assert run(api, state, site, now=1000 + RENEW_AFTER_SECONDS) == "refreshed"
    assert len(api.chat) == 1 and api.sent[-1][2] is True


@pytest.mark.parametrize("silent", [True, False])
def test_silent_flag_reaches_the_messenger(silent):
    for api in (TelegramBotApi("t"), BaleBotApi("t")):
        calls = []
        api.call = lambda method, payload=None, **_kw: calls.append((method, payload)) or {"message_id": 1}
        api.send(12, "<b>x</b>", {"inline_keyboard": []}, silent=silent)
        assert calls[0][0] == "sendMessage"
        assert calls[0][1].get("disable_notification", False) is silent


def test_list_stays_inside_the_message_limit():
    api, state = FakeApi(), FakeState()
    site = FakeSite(*[dict(order(i, name="نام خیلی طولانی " * 9), title="عنوان طولانی " * 20) for i in range(1, 40)])
    run(api, state, site)
    assert len(api.sent[-1][1]) < 4096
