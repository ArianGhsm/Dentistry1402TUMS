from __future__ import annotations

import logging
import os
import signal
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from .api import BotApiError
from .academic_term7_rich import decorate_academic_notification_screen
from .classops_runtime import run_classops_background_loop
from .theory_channel_digest import dispatch_final_exam_channel, dispatch_theory_channel_digest
from .cart import cart_media_requests
from .daily_content_digest import (
    DIGEST_HOUR,
    DIGEST_TIMEZONE,
    build_digest_payload,
    digest_window,
    split_long_message,
    eligible_digest_recipients,
    render_daily_content_digest,
)
from .app import DentBotApp
from .state import BotState
from .site_exam_purchases import dispatch_site_exam_purchases
from .hamiad_center import hamiad_center
from .account_cache import account_is_linked
from .site_api import SiteApiClient, SiteApiError, test_mode_enabled
from .subscriptions import billing_period_label
from .ui import (
    account_disconnect_notice_screen,
    navid_assignment_photo_caption,
    notification_push_screen,
    payment_success_push_screen,
    payment_owner_success_push_screen,
)
from .persian_datetime import gregorian_to_jalali, tehran_timezone, to_persian_digits
from .navid import decode_image_data_uri, local_now, send_daily_challenge
from .protected_media import ProtectedMediaDispatcher
from .subscription_booklet_delivery import dispatch_verified_subscription_booklets


def configure_profile_safely(api, platform_name: str) -> bool:
    """Profile metadata is useful, but a transient network cut must not kill polling."""
    try:
        api.configure_profile()
        return True
    except BotApiError as error:
        if not error.transient:
            raise
        logging.warning("%s profile configuration unavailable; polling will continue", platform_name)
        return False


def _seminar_notification_expired(notification: dict, now: datetime | None = None) -> bool:
    key = str(notification.get("sourceKey") or "")
    prefix = "oral-seminar-r2-department-20261118-v1:"
    if not key.startswith(prefix):
        return False
    parts = key[len(prefix):].split(":")
    if len(parts) != 3 or parts[2] not in {"month", "week", "day", "today"}:
        return False
    local = (now or datetime.now(tehran_timezone())).astimezone(tehran_timezone())
    today = "%04d/%02d/%02d" % gregorian_to_jalali(local.date())
    return parts[1] < today or (parts[1] == today and local.strftime("%H:%M") >= "08:15")


def dispatch_notification_batch(*, settings, api, state: BotState, site_api: SiteApiClient) -> dict[str, int]:
    counts = {"claimed": 0, "sent": 0, "acknowledged": 0, "failed": 0, "canceled": 0}
    result = site_api.claim_notification_deliveries(
        settings.owner_id,
        limit=int(getattr(settings, "notification_batch_size", 10)),
    )
    deliveries = [item for item in result.get("deliveries", []) if isinstance(item, dict)]
    counts["claimed"] = len(deliveries)
    acknowledgements = []
    def ack(delivery_id: str, delivered: bool, reason: str = "") -> None:
        if delivery_id:
            acknowledgements.append({"deliveryId": delivery_id, "delivered": delivered, "reasonCode": reason})

    for delivery in deliveries:
        delivery_id = str(delivery.get("deliveryId") or "")
        notification = dict(delivery.get("notification") or {})
        source = str(notification.get("source") or "").strip().lower()
        source_key = str(notification.get("sourceKey") or "").strip().lower()
        if delivery_id and state.has_notification_delivery(delivery_id):
            ack(delivery_id, True)
            continue
        if source == "exams" or source_key.startswith("exam-resume-"):
            counts["canceled"] += 1
            ack(delivery_id, False, "EXAM_REMINDER_RETIRED")
            continue
        if _seminar_notification_expired(notification):
            counts["canceled"] += 1
            ack(delivery_id, False, "SEMINAR_EXPIRED")
            continue
        try:
            chat_id = int(str(delivery.get("chatId") or ""))
        except ValueError:
            chat_id = 0
        if not delivery_id or chat_id <= 0 or not str(notification.get("id") or ""):
            counts["failed"] += 1
            ack(delivery_id, False, "INVALID_DELIVERY")
            continue
        try:
            ref = state.remember_notification(str(notification["id"]))
            screen = notification_push_screen(notification, ref, platform=settings.platform)
            screen = decorate_academic_notification_screen(screen, notification)
        except Exception:
            # One malformed notification must not hold back everyone else's.
            logging.exception("notification could not be drawn")
            counts["failed"] += 1
            ack(delivery_id, False, "INVALID_DELIVERY")
            continue
        try:
            api.send(chat_id, screen.text, screen.keyboard)
        except BotApiError:
            counts["failed"] += 1
            ack(delivery_id, False, "BOT_SEND_FAILED")
            continue
        state.mark_notification_delivery(delivery_id)
        counts["sent"] += 1
        ack(delivery_id, True)

    # Send all already-leased messages before touching the large shared ACK store.
    # Durable local receipts make retry after a failed website ACK idempotent.
    if acknowledgements:
        batch_ack = getattr(site_api, "ack_notification_deliveries", None)
        if callable(batch_ack):
            try:
                response = batch_ack(settings.owner_id, acknowledgements)
                counts["acknowledged"] = len({
                    str(item.get("deliveryId") or "") for item in response.get("results", [])
                    if isinstance(item, dict) and item.get("found") and item.get("delivered")
                })
            except SiteApiError as error:
                logging.warning("Notification batch ACK deferred code=%s", error.code)
        else:
            for item in acknowledgements:
                try:
                    site_api.ack_notification_delivery(settings.owner_id, item["deliveryId"],
                        delivered=item["delivered"], reason_code=item["reasonCode"])
                    if item["delivered"]:
                        counts["acknowledged"] += 1
                except SiteApiError as error:
                    logging.warning("Notification ACK deferred code=%s", error.code)
    return counts


def dispatch_account_disconnect_batch(*, settings, api, state: BotState, site_api: SiteApiClient) -> dict[str, int]:
    """Send durable website-originated unlink notices on their original platform."""
    counts = {"claimed": 0, "sent": 0, "acknowledged": 0, "failed": 0}
    claim = getattr(site_api, "claim_account_disconnect_deliveries", None)
    if not callable(claim):
        return counts
    result = claim(
        settings.owner_id,
        limit=int(getattr(settings, "notification_batch_size", 10)),
    )
    deliveries = [item for item in result.get("deliveries", []) if isinstance(item, dict)]
    counts["claimed"] = len(deliveries)
    for delivery in deliveries:
        delivery_id = str(delivery.get("deliveryId") or "")
        try:
            chat_id = int(str(delivery.get("chatId") or ""))
        except ValueError:
            chat_id = 0
        valid = (
            bool(delivery_id)
            and chat_id > 0
            and str(delivery.get("platform") or "") == str(settings.platform)
            and bool(str(delivery.get("disconnectedAt") or ""))
        )
        receipt_id = f"account-disconnect:{delivery_id}"
        if not valid:
            counts["failed"] += 1
            if delivery_id:
                site_api.ack_account_disconnect_delivery(
                    settings.owner_id,
                    delivery_id,
                    delivered=False,
                    reason_code="INVALID_DELIVERY",
                )
            continue
        if state.has_notification_delivery(receipt_id):
            site_api.ack_account_disconnect_delivery(settings.owner_id, delivery_id, delivered=True)
            counts["acknowledged"] += 1
            continue
        try:
            screen = account_disconnect_notice_screen(
                delivery.get("disconnectedAt"),
                platform=settings.platform,
            )
            api.send(chat_id, screen.text, screen.keyboard)
            # Persist before ACK so a website timeout cannot duplicate the notice.
            state.mark_notification_delivery(receipt_id)
            counts["sent"] += 1
            try:
                site_api.ack_account_disconnect_delivery(settings.owner_id, delivery_id, delivered=True)
                counts["acknowledged"] += 1
            except SiteApiError as error:
                logging.warning("account disconnect ACK deferred code=%s", error.code)
        except BotApiError:
            counts["failed"] += 1
            try:
                site_api.ack_account_disconnect_delivery(
                    settings.owner_id,
                    delivery_id,
                    delivered=False,
                    reason_code="BOT_SEND_FAILED",
                )
            except SiteApiError:
                pass
    return counts


def dispatch_payment_result_batch(*, settings, api, state: BotState, site_api: SiteApiClient, media_dispatcher=None) -> dict[str, int]:
    """Deliver canonical verified-success receipts only on the originating platform."""
    counts = {"claimed": 0, "sent": 0, "acknowledged": 0, "failed": 0, "activated": 0}
    if not bool(getattr(settings, "payment_result_push_enabled", False)):
        return counts
    result = site_api.claim_payment_result_deliveries(
        settings.owner_id,
        limit=int(getattr(settings, "payment_result_batch_size", 10)),
    )
    deliveries = [item for item in result.get("deliveries", []) if isinstance(item, dict)]
    counts["claimed"] = len(deliveries)
    acknowledgements: list[dict] = []
    for delivery in deliveries:
        delivery_id = str(delivery.get("deliveryId") or "")
        order = dict(delivery.get("order") or {})
        try:
            chat_id = int(str(delivery.get("chatId") or ""))
        except ValueError:
            chat_id = 0
        order_token = str(order.get("orderToken") or "")
        valid = (
            bool(delivery_id)
            and chat_id > 0
            and str(delivery.get("platform") or "") == str(settings.platform)
            and str(order.get("status") or "") == "success"
            and 20 <= len(order_token) <= 46
        )
        receipt_id = f"payment-result:{delivery_id}"
        if not valid:
            counts["failed"] += 1
            if delivery_id:
                acknowledgements.append({"deliveryId": delivery_id, "delivered": False, "reasonCode": "INVALID_DELIVERY"})
            continue
        delivery_kind = str(delivery.get("deliveryKind") or "user")
        ai_checkout = None
        cart_checkout = state.commerce_cart_checkout_by_order(order_token)
        if cart_checkout is not None and delivery_kind == "owner":
            # Owner delivery must never activate the buyer's entitlements, but
            # it still needs the immutable checkout snapshot for a meaningful
            # financial notification instead of the generic "سبد خرید" label.
            order["cartItems"] = [
                dict(item)
                for item in cart_checkout.get("items", [])
                if isinstance(item, dict)
            ]
            cart_checkout = None
        if cart_checkout is not None:
            cart_valid = (
                str(cart_checkout.get("platform") or "") == str(settings.platform)
                and str(order.get("verifiedAt") or "").strip() != ""
                and int(order.get("amountRials") or 0) == int(cart_checkout.get("amountRials") or -1)
                and int(cart_checkout.get("platformUserId") or 0) == chat_id
            )
            if not cart_valid:
                counts["failed"] += 1
                acknowledgements.append({
                    "deliveryId": delivery_id,
                    "delivered": False,
                    "reasonCode": "INVALID_DELIVERY",
                })
                continue
            try:
                activated = state.activate_commerce_cart_checkout(
                    order_token=order_token,
                    delivery_id=delivery_id,
                    platform=str(cart_checkout["platform"]),
                    platform_user_id=int(cart_checkout["platformUserId"]),
                    amount_rials=int(order["amountRials"]),
                    verified_at=str(order["verifiedAt"]),
                    payment_order_ref=str(order.get("orderId") or order.get("trackingRef") or ""),
                )
                counts["activated"] += 1
                cart_items = [
                    dict(item) for item in activated.get("items", []) if isinstance(item, dict)
                ]
                jobs = cart_media_requests(state, cart_items)
                statuses: list[str] = []
                # The website offers the same result again until it is acknowledged:
                # files that were already queued for this order are not sent twice.
                handled = {
                    item_key
                    for item_key, entry in state.commerce_cart_fulfillments(order_token).items()
                    if entry.get("status") in {"queued", "complete"} and entry.get("kind") == "media"
                }
                already_queued = [job for job in jobs if job[0] in handled]
                has_files = bool(jobs)
                jobs = [job for job in jobs if job[0] not in handled]
                if jobs and media_dispatcher is not None and str(settings.platform) == "telegram":
                    statuses = media_dispatcher.enqueue_batch(
                        chat_id,
                        [(source_type, source_id) for _item_key, source_type, source_id in jobs],
                    )
                    grouped: dict[str, list[str]] = {}
                    for (item_key, _source_type, _source_id), job_status in zip(jobs, statuses):
                        grouped.setdefault(item_key, []).append(job_status)
                    for item_key, item_statuses in grouped.items():
                        state.mark_commerce_cart_fulfillment(
                            order_token,
                            item_key,
                            kind="media",
                            status=(
                                "queued"
                                if any(job_status in {"queued", "duplicate"} for job_status in item_statuses)
                                else "activated"
                            ),
                            detail={
                                "queued": sum(job_status == "queued" for job_status in item_statuses),
                                "duplicate": sum(job_status == "duplicate" for job_status in item_statuses),
                                "full": sum(job_status == "full" for job_status in item_statuses),
                            },
                        )
                queued = len(already_queued) + sum(job_status == "queued" for job_status in statuses)
                deferred = sum(
                    job_status in {"full", "rate-limited", "cooldown", "missing", "denied", "unavailable"}
                    for job_status in statuses
                )
                order["cartItems"] = cart_items
                order["fulfillment"] = {
                    "kind": "cart",
                    "text": (
                        f"{to_persian_digits(queued)} فایل خریدت همین حالا برایت ارسال می‌شود."
                        if queued and not deferred
                        else (
                            "خریدت فعال شد. فایل‌ها کم‌کم می‌رسند؛ اگر چیزی نرسید دکمهٔ زیر را بزن."
                            if has_files
                            else "همهٔ دسترسی‌های سبد خرید فعال شد."
                        )
                    ),
                    **({"action": f"cart-deliver:{order_token}"} if has_files else {}),
                }
            except (TypeError, ValueError, RuntimeError):
                counts["failed"] += 1
                acknowledgements.append({
                    "deliveryId": delivery_id,
                    "delivered": False,
                    "reasonCode": "INVALID_DELIVERY",
                })
                continue
        else:
            ai_checkout = state.ai_booklet_checkout_by_order(order_token)
        if ai_checkout is not None and delivery_kind == "owner":
            ai_checkout = None
        if ai_checkout is not None:
            ai_valid = (
                str(ai_checkout.get("platform") or "") == str(settings.platform)
                and str(order.get("verifiedAt") or "").strip() != ""
                and int(order.get("amountRials") or 0) == int(ai_checkout.get("amountRials") or -1)
                and int(ai_checkout.get("platformUserId") or 0) == chat_id
            )
            if not ai_valid:
                counts["failed"] += 1
                acknowledgements.append({
                    "deliveryId": delivery_id,
                    "delivered": False,
                    "reasonCode": "INVALID_DELIVERY",
                })
                continue
            try:
                entitlement = state.activate_paid_ai_booklet(
                    order_token=order_token,
                    delivery_id=delivery_id,
                    platform=str(ai_checkout["platform"]),
                    platform_user_id=int(ai_checkout["platformUserId"]),
                    amount_rials=int(order["amountRials"]),
                    verified_at=str(order["verifiedAt"]),
                    payment_order_ref=str(order.get("orderId") or order.get("trackingRef") or ""),
                )
                counts["activated"] += 1
                order["fulfillment"] = {
                    "text": "دسترسی جزوه هوش مصنوعی همین جلسه فعال شد.",
                    "action": (
                        f"booklet-ai-get:{entitlement.get('courseCode')}:"
                        f"{int(entitlement.get('sessionNo') or 0)}"
                    ),
                }
            except (TypeError, ValueError, RuntimeError):
                counts["failed"] += 1
                acknowledgements.append({
                    "deliveryId": delivery_id,
                    "delivered": False,
                    "reasonCode": "INVALID_DELIVERY",
                })
                continue
        else:
            checkout = state.term_subscription_checkout_by_order(order_token)
            if checkout is not None and delivery_kind == "owner":
                checkout = None
            if checkout is not None:
                subscription_valid = (
                    str(checkout.get("platform") or "") == str(settings.platform)
                    and str(order.get("verifiedAt") or "").strip() != ""
                    and int(order.get("amountRials") or 0) == int(checkout.get("amountRials") or -1)
                    and int(checkout.get("platformUserId") or 0) == chat_id
                )
                if not subscription_valid:
                    counts["failed"] += 1
                    acknowledgements.append({
                        "deliveryId": delivery_id,
                        "delivered": False,
                        "reasonCode": "INVALID_DELIVERY",
                    })
                    continue
                try:
                    entitlement = state.activate_paid_term_subscription(
                        order_token=order_token,
                        delivery_id=delivery_id,
                        platform=str(checkout["platform"]),
                        platform_user_id=int(checkout["platformUserId"]),
                        amount_rials=int(order["amountRials"]),
                        verified_at=str(order["verifiedAt"]),
                        payment_order_ref=str(order.get("orderId") or order.get("trackingRef") or ""),
                    )
                    counts["activated"] += 1
                    order["fulfillment"] = {
                        "kind": "term_subscription",
                        "text": f"اشتراک {billing_period_label(entitlement.get('billingPeriod'))} فعال شد.",
                        "action": "notes",
                    }
                except (TypeError, ValueError, RuntimeError):
                    counts["failed"] += 1
                    acknowledgements.append({
                        "deliveryId": delivery_id,
                        "delivered": False,
                        "reasonCode": "INVALID_DELIVERY",
                    })
                    continue
        if state.has_notification_delivery(receipt_id):
            acknowledgements.append({"deliveryId": delivery_id, "delivered": True, "reasonCode": ""})
            continue
        try:
            screen = (
                payment_owner_success_push_screen(order)
                if str(delivery.get("deliveryKind") or "user") == "owner"
                else payment_success_push_screen(order, platform=settings.platform)
            )
            api.send(chat_id, screen.text, screen.keyboard)
            # Persist before ACK: if the website ACK times out, the lease retry is
            # acknowledged without sending the financial confirmation twice.
            state.mark_notification_delivery(receipt_id)
            counts["sent"] += 1
            acknowledgements.append({"deliveryId": delivery_id, "delivered": True, "reasonCode": ""})
        except BotApiError:
            counts["failed"] += 1
            acknowledgements.append({"deliveryId": delivery_id, "delivered": False, "reasonCode": "BOT_SEND_FAILED"})
    if acknowledgements:
        if hasattr(site_api, "ack_payment_result_deliveries"):
            ack_result = site_api.ack_payment_result_deliveries(settings.owner_id, acknowledgements)
            acknowledged_ids = {
                str(item.get("deliveryId") or "")
                for item in ack_result.get("results", [])
                if isinstance(item, dict) and item.get("found") and item.get("delivered")
            }
            counts["acknowledged"] += len(acknowledged_ids)
        else:
            # Compatibility for old adapters/tests during rolling deployment.
            for item in acknowledgements:
                site_api.ack_payment_result_delivery(
                    settings.owner_id,
                    str(item["deliveryId"]),
                    delivered=bool(item["delivered"]),
                    reason_code=str(item["reasonCode"]),
                )
                if item["delivered"]:
                    counts["acknowledged"] += 1
    return counts


def dispatch_term_renewal_batch(*, settings, api, state: BotState, now: datetime | None = None) -> dict[str, int]:
    """Send one deduplicated, same-platform reminder near the start of a Jalali month."""
    counts = {"claimed": 0, "sent": 0, "failed": 0}
    notices = state.claim_term_renewal_notices(platform=str(settings.platform), now=now, limit=20)
    counts["claimed"] = len(notices)
    for notice in notices:
        period = notice.get("period")
        term = int(notice.get("term") or 0)
        user_id = int(notice.get("platformUserId") or 0)
        try:
            api.send(
                user_id,
                f"<b>🔔 تمدید اشتراک جزوات</b>\n\n"
                f"اشتراک ماه قبل پایان یافته است. برای دسترسی به جزوات ترم {to_persian_digits(term)} در "
                f"<b>{to_persian_digits(period.month_label if period is not None else '')}</b>، اشتراک این ماه را فعال کن.\n\n"
                "<blockquote>تمدید خودکار نیست و فقط با پرداخت جدید خودت انجام می‌شود.</blockquote>",
                {"inline_keyboard": [[{
                    "text": "💳 مشاهده و تمدید",
                    "callback_data": f"v1:term-subscription:{term}",
                }]]},
            )
            state.finish_term_renewal_notice(
                term=term, billing_period=str(notice.get("billingPeriod") or ""),
                platform=str(settings.platform), platform_user_id=user_id, sent=True,
            )
            counts["sent"] += 1
        except BotApiError as error:
            state.finish_term_renewal_notice(
                term=term, billing_period=str(notice.get("billingPeriod") or ""),
                platform=str(settings.platform), platform_user_id=user_id, sent=False,
                error=type(error).__name__,
            )
            counts["failed"] += 1
    return counts


def dispatch_navid_daily(*, settings, api, state: BotState, site_api: SiteApiClient, now: datetime | None = None) -> str:
    if not bool(getattr(settings, "navid_daily_enabled", False)):
        return "disabled"
    current = now or local_now(str(getattr(settings, "navid_daily_timezone", "Asia/Tehran")))
    daily_date = current.strftime("%Y-%m-%d")
    if current.hour < int(getattr(settings, "navid_daily_hour", 9)):
        return "not-due"
    if state.runtime_value("navid_completed_date") == daily_date:
        return "completed"
    last_date = state.runtime_value("navid_attempt_date")
    try:
        last_epoch = float(state.runtime_value("navid_attempt_epoch") or "0")
    except ValueError:
        last_epoch = 0.0
    retry_seconds = int(getattr(settings, "navid_retry_seconds", 3600))
    if last_date == daily_date and time.time() - last_epoch < retry_seconds:
        return "throttled"

    state.set_runtime_value("navid_attempt_date", daily_date)
    state.set_runtime_value("navid_attempt_epoch", str(int(time.time())))
    result = send_daily_challenge(
        api=api,
        state=state,
        site_api=site_api,
        owner_id=settings.owner_id,
        daily_date=daily_date,
        refresh=False,
    )
    return str(result.get("status") or "challenge-ready")


def dispatch_navid_group_batch(*, settings, api, state: BotState, site_api: SiteApiClient) -> dict[str, int]:
    counts = {"claimed": 0, "sent": 0, "acknowledged": 0, "failed": 0}
    if not bool(getattr(settings, "navid_group_enabled", False)):
        return counts
    chat_id = int(getattr(settings, "navid_group_chat_id", 0) or 0)
    if chat_id == 0:
        return counts
    result = site_api.claim_navid_group_deliveries(settings.owner_id, limit=3)
    deliveries = [item for item in result.get("deliveries", []) if isinstance(item, dict)]
    counts["claimed"] = len(deliveries)
    for delivery in deliveries:
        delivery_id = str(delivery.get("deliveryId") or "")
        receipt_id = f"navid-group:{delivery_id}"
        assignment = dict(delivery.get("assignment") or {})
        event_type = str(delivery.get("eventType") or "")
        if not delivery_id or event_type not in {"new", "week", "day"} or not assignment.get("title"):
            counts["failed"] += 1
            if delivery_id:
                site_api.ack_navid_group_delivery(
                    settings.owner_id, delivery_id, delivered=False, reason_code="INVALID_DELIVERY"
                )
            continue
        if state.has_notification_delivery(receipt_id):
            site_api.ack_navid_group_delivery(settings.owner_id, delivery_id, delivered=True)
            counts["acknowledged"] += 1
            continue
        try:
            image = decode_image_data_uri(delivery.get("screenshotDataUri"))
            api.send_photo_bytes(
                chat_id,
                image,
                caption=navid_assignment_photo_caption(
                    assignment, event_type=event_type, platform=settings.platform
                ),
                reply_markup={"inline_keyboard": []},
                filename="navid-assignment.png",
            )
            state.mark_notification_delivery(receipt_id)
            counts["sent"] += 1
            try:
                # Already in the group: a lost ACK must never become a "failed".
                site_api.ack_navid_group_delivery(settings.owner_id, delivery_id, delivered=True)
                counts["acknowledged"] += 1
            except SiteApiError as error:
                logging.warning("Navid group ACK deferred code=%s", error.code)
        except (BotApiError, SiteApiError, ValueError):
            counts["failed"] += 1
            try:
                site_api.ack_navid_group_delivery(
                    settings.owner_id, delivery_id, delivered=False, reason_code="BOT_SEND_FAILED"
                )
            except SiteApiError:
                pass
    return counts


DIGEST_MAX_ATTEMPTS = 3
DIGEST_SEND_GAP_SECONDS = 0.05


def dispatch_daily_content_digest(
    *,
    settings,
    api,
    state: BotState,
    site_api: SiteApiClient,
    now: datetime | None = None,
    force: bool = False,
) -> dict[str, int | str]:
    """Prepare the Telegram-backed daily snapshot once and deliver it idempotently per platform."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local = current.astimezone(ZoneInfo(DIGEST_TIMEZONE))
    result: dict[str, int | str] = {
        "status": "not-due",
        "recipients": 0,
        "sent": 0,
        "skipped": 0,
        "failed": 0,
    }
    if not force and local.hour < DIGEST_HOUR:
        return result

    digest_date = local.strftime("%Y-%m-%d")
    done_key = f"daily_content_digest_done:{settings.platform}"
    if not force and state.runtime_value(done_key) == digest_date:
        # Checked every minute until midnight: nothing left to read or send.
        result["status"] = "already-done"
        return result
    payload = state.daily_content_digest(digest_date)
    if payload is None:
        if str(settings.platform) != "telegram":
            result["status"] = "waiting-source"
            return result
        previous_cutoff = state.latest_daily_content_digest_cutoff()
        window_start, window_end = digest_window(now=current, previous_cutoff=previous_cutoff)
        catalog = site_api.booklet_catalog(settings.owner_id)
        rows = state.protected_media_created_between(window_start, window_end)
        payload = build_digest_payload(
            rows=rows,
            catalog=catalog,
            digest_date=digest_date,
            window_start=window_start,
            window_end=window_end,
        )
        payload = state.create_daily_content_digest(
            digest_date,
            payload=payload,
            window_start=window_start,
            window_end=window_end,
        )

    directory = site_api.payment_directory(settings.owner_id, limit=500)
    recipients = eligible_digest_recipients(directory)
    result["recipients"] = len(recipients)
    screen = render_daily_content_digest(payload)
    retry_later = 0
    for user_id in recipients:
        if state.daily_content_digest_delivery_sent(digest_date, str(settings.platform), user_id):
            result["skipped"] = int(result["skipped"]) + 1
            continue
        if state.daily_content_digest_attempts(digest_date, str(settings.platform), user_id) >= DIGEST_MAX_ATTEMPTS:
            result["skipped"] = int(result["skipped"]) + 1
            continue
        started = False
        try:
            for part in split_long_message(screen.text):
                api.send(user_id, part, screen.keyboard)
                started = True
        except BotApiError as error:
            if started:
                # Sending it all again would repeat the part already read.
                state.record_daily_content_digest_delivery(
                    digest_date, str(settings.platform), user_id, sent=True
                )
                result["sent"] = int(result["sent"]) + 1
                continue
            # A blocked bot or closed account stays that way tonight.
            attempts = 1 if error.transient else DIGEST_MAX_ATTEMPTS
            for _attempt in range(attempts):
                state.record_daily_content_digest_delivery(
                    digest_date,
                    str(settings.platform),
                    user_id,
                    sent=False,
                    error=type(error).__name__,
                )
            retry_later += 1 if error.transient else 0
            result["failed"] = int(result["failed"]) + 1
            continue
        state.record_daily_content_digest_delivery(
            digest_date, str(settings.platform), user_id, sent=True
        )
        result["sent"] = int(result["sent"]) + 1
        time.sleep(DIGEST_SEND_GAP_SECONDS)
    if not retry_later:
        state.set_runtime_value(done_key, digest_date)
    result["status"] = "completed" if not result["failed"] else "partial"
    return result


def run_service(*, settings, api, platform_name: str) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = BotState(settings.state_db, payment_offers_path=getattr(settings, "payment_offers_db", None))
    site_api = SiteApiClient(
        settings.site_api_url,
        settings.site_service_secret,
        platform=settings.platform,
        timeout=getattr(settings, "site_timeout_seconds", 6.0),
        relay_secret=getattr(settings, "site_relay_secret", ""),
    )
    background_site_api = SiteApiClient(
        settings.site_api_url,
        settings.site_service_secret,
        platform=settings.platform,
        timeout=getattr(settings, "site_timeout_seconds", 6.0),
        relay_secret=getattr(settings, "site_relay_secret", ""),
        share_connections_with=site_api,
    )
    app = DentBotApp(
        api,
        state,
        owner_id=settings.owner_id,
        site_url=settings.site_url,
        site_api=site_api,
        platform=settings.platform,
        bot_username=getattr(settings, "bot_username", "Dent1402Bot"),
        exams_v1_enabled=bool(getattr(settings, "exams_v1_enabled", False)),
        payment_return_v1_enabled=bool(getattr(settings, "payment_result_push_enabled", False)),
        student_assistant_v1_enabled=bool(getattr(settings, "student_assistant_v1_enabled", False)),
        required_channel_username=str(getattr(settings, "required_channel_username", "")),
        booklet_source_channel_id=int(getattr(settings, "booklet_source_channel_id", 0)),
        power_source_channel_id=int(getattr(settings, "power_source_channel_id", 0)),
    )
    media_dispatcher = None
    if settings.platform == "telegram":
        media_dispatcher = ProtectedMediaDispatcher(
            api=api,
            state=state,
            authorize=app.protected_media_access_allowed,
            original_booklet_delivery=os.getenv("DENT_BOT_ORIGINAL_BOOKLET_DELIVERY", "").strip() == "1",
            original_booklet_source_chat_id=int(getattr(settings, "booklet_source_channel_id", 0)),
            workers=int(getattr(settings, "booklet_media_workers", 1)),
            max_queue=int(getattr(settings, "booklet_media_queue_size", 24)),
            rate_window_seconds=int(getattr(settings, "booklet_rate_window_seconds", 60)),
            rate_max_requests=int(getattr(settings, "booklet_rate_max_requests", 12)),
            same_document_cooldown_seconds=int(
                getattr(settings, "booklet_same_document_cooldown_seconds", 3)
            ),
        )
        app.media_dispatcher = media_dispatcher
    stop_event = threading.Event()
    unexpected_exit = threading.Event()

    def stop(_signum, _frame) -> None:
        stop_event.set()

    previous_sigterm = signal.signal(signal.SIGTERM, stop)
    previous_sigint = signal.signal(signal.SIGINT, stop)
    configure_profile_safely(api, platform_name)
    logging.info("Dent1402Bot %s polling service started", platform_name)
    failures = 0
    background = threading.Thread(
        target=_run_background_tasks,
        kwargs={
            "settings": settings,
            "api": api,
            "state": state,
            "site_api": background_site_api,
            "platform_name": platform_name,
            "stop_event": stop_event,
            "unexpected_exit": unexpected_exit,
            "media_dispatcher": media_dispatcher,
            "app": app,
        },
        name="dent-bot-background",
        daemon=True,
    )
    pending: deque[tuple[int, Future[None]]] = deque()
    fetch_offset = state.offset()
    if test_mode_enabled():
        # Rehearsal bot: no site queue claims, reminders, digests or retries.
        logging.warning("Dent1402Bot TEST MODE: background tasks disabled, site API read-only")
    else:
        background.start()
    try:
        with ThreadPoolExecutor(max_workers=getattr(settings, "update_workers", 8), thread_name_prefix="dent-bot-update") as executor:
            while not stop_event.is_set():
                _persist_completed_updates(pending, state, platform_name)
                while len(pending) >= 64 and not stop_event.is_set():
                    try:
                        pending[0][1].result(timeout=1)
                    except FutureTimeoutError:
                        continue
                    _persist_completed_updates(pending, state, platform_name)
                try:
                    updates = api.get_updates(fetch_offset, settings.poll_timeout)
                    for update in updates:
                        update_id = int(update.get("update_id", -1))
                        if update_id < fetch_offset:
                            continue
                        fetch_offset = update_id + 1
                        if settings.platform == "telegram":
                            app.invalidate_menu_membership(update)
                        pending.append((update_id, executor.submit(app.handle, update)))
                    failures = 0
                except BotApiError as error:
                    failures += 1
                    delay = min(30, 2 ** min(failures, 5))
                    logging.warning("%s polling failed detail=%s; retrying in %s seconds", platform_name, str(error)[:200], delay)
                    stop_event.wait(delay)
            for _update_id, future in pending:
                try:
                    future.result()
                except Exception:
                    pass
            _persist_completed_updates(pending, state, platform_name)
    finally:
        stop_event.set()
        if background.ident is not None:
            background.join(timeout=5)
        if media_dispatcher is not None:
            media_dispatcher.close()
        state.close()
        close_api = getattr(api, "close", None)
        if callable(close_api):
            close_api()
        signal.signal(signal.SIGTERM, previous_sigterm)
        signal.signal(signal.SIGINT, previous_sigint)
        logging.info("Dent1402Bot %s polling service stopped", platform_name)
    return 1 if unexpected_exit.is_set() else 0


def _persist_completed_updates(
    pending: deque[tuple[int, Future[None]]],
    state: BotState,
    platform_name: str,
) -> None:
    while pending and pending[0][1].done():
        update_id, future = pending.popleft()
        try:
            future.result()
        except BotApiError:
            logging.exception("%s update handling failed for update_id=%s", platform_name, update_id)
        except Exception:
            logging.exception("%s unexpected update failure for update_id=%s", platform_name, update_id)
        finally:
            state.save_offset(update_id + 1)


# Each known user's account and purchases are read again this often, a few at a time.
SITE_MEMORY_SECONDS = 12 * 3600
SITE_MEMORY_BATCH = 8


def _run_background_tasks_core(*, settings, api, state, site_api, platform_name: str, stop_event: threading.Event, media_dispatcher=None, app=None) -> None:
    """Run every periodic job on its own timer.

    Each job returns how many seconds to wait before its next run. Whatever a
    job raises is logged and only that job is delayed: a locked database or one
    odd answer from the website used to end this thread and with it the bot.
    """
    is_telegram = getattr(settings, "platform", "") == "telegram"
    poll = int(getattr(settings, "notification_poll_seconds", 30))
    free_sync = {"ready": False}

    def report(label: str, counts: dict, *keys: str) -> None:
        logging.info("%s %s %s", platform_name, label, " ".join(f"{key}={counts[key]}" for key in keys))

    def account_disconnects() -> float:
        counts = dispatch_account_disconnect_batch(settings=settings, api=api, state=state, site_api=site_api)
        if counts["claimed"]:
            report("account disconnect", counts, "claimed", "sent", "acknowledged", "failed")
        return poll

    def notifications() -> float:
        counts = dispatch_notification_batch(settings=settings, api=api, state=state, site_api=site_api)
        if counts["claimed"]:
            report("notification dispatch", counts, "claimed", "sent", "acknowledged", "failed")
        return poll

    def payment_results() -> float:
        counts = dispatch_payment_result_batch(
            settings=settings, api=api, state=state, site_api=site_api, media_dispatcher=media_dispatcher,
        )
        if counts["claimed"]:
            report("payment result", counts, "claimed", "sent", "acknowledged", "failed")
        return int(getattr(settings, "payment_result_poll_seconds", 30))

    def subscription_booklets() -> float:
        # Durable customer-requested delivery: only paid, active subscriptions
        # pass the shared entitlement and media authorization gates.
        counts = dispatch_verified_subscription_booklets(
            settings=settings, api=api, state=state, site_api=site_api, media_dispatcher=media_dispatcher,
        )
        if counts["queued"]:
            report("verified subscription booklet", counts, "queued")
        return int(getattr(settings, "payment_result_poll_seconds", 30))

    def site_exam_purchases() -> float:
        status = dispatch_site_exam_purchases(settings=settings, api=api, state=state, site_api=site_api)
        if status in {"sent", "refreshed"}:
            logging.info("%s site exam purchase list %s", platform_name, status)
        return 30

    def booklet_free_sync() -> float:
        free_sync["ready"] = False
        roster = site_api.booklet_free_roster(settings.owner_id)
        eligible = [dict(item) for item in roster.get("eligible", []) if isinstance(item, dict)]
        sync = state.sync_automatic_booklet_entitlements(eligible, term=7)
        free_sync["ready"] = True
        if sync.get("effective"):
            logging.info(
                "%s booklet free access synced eligible=%s revoked=%s",
                platform_name, sync.get("eligible", 0), sync.get("revoked", 0),
            )
        return 3600

    def term_renewals() -> float:
        if free_sync["ready"]:
            counts = dispatch_term_renewal_batch(settings=settings, api=api, state=state)
            if counts["claimed"]:
                report("term renewal", counts, "claimed", "sent", "failed")
        return 3600

    def final_exam_channel() -> float:
        status = dispatch_final_exam_channel(settings=settings, api=api, state=state, site_api=site_api)
        if status == "sent":
            logging.info("%s final exam timetable channel sent", platform_name)
        return 3600 if status in {"sent", "already-sent", "disabled", "unconfigured"} else 60

    def theory_channel() -> float:
        status = dispatch_theory_channel_digest(settings=settings, api=api, state=state, site_api=site_api)
        if status == "sent":
            logging.info("%s public theory channel digest sent", platform_name)
        return 60

    def daily_content_digest() -> float:
        counts = dispatch_daily_content_digest(settings=settings, api=api, state=state, site_api=site_api)
        if int(counts.get("sent") or 0) or int(counts.get("failed") or 0):
            report("daily content digest", counts, "recipients", "sent", "skipped", "failed", "status")
        return 300 if int(counts.get("failed") or 0) else 60

    def booklet_retries() -> float:
        counts = media_dispatcher.retry_failed_deliveries(limit=20)
        if counts["queued"] or counts["errors"]:
            report("booklet retry", counts, "queued", "skipped", "errors")
        return 180

    def navid_daily() -> float:
        status = dispatch_navid_daily(settings=settings, api=api, state=state, site_api=site_api)
        if status not in {"disabled", "not-due", "completed", "throttled"}:
            logging.info("%s Navid daily status=%s", platform_name, status)
        return 60

    def navid_group() -> float:
        counts = dispatch_navid_group_batch(settings=settings, api=api, state=state, site_api=site_api)
        if counts["claimed"]:
            report("Navid group", counts, "claimed", "sent", "acknowledged", "failed")
        return int(getattr(settings, "navid_group_poll_seconds", 60))

    def hamiad_daily() -> float:
        # Only starts the read; its own thread waits for the university.
        hamiad_center(app).read_daily(platform=str(getattr(settings, "platform", "")))
        return 60

    site_memory_checked: dict[int, float] = {}

    def site_memory() -> float:
        # Keeps the copies the bot works with while the website is unreachable.
        now = time.monotonic()
        if len(site_memory_checked) > 5000:
            site_memory_checked.clear()
        due_users = []
        for user_id in state.known_private_bot_users():
            if now - site_memory_checked.get(user_id, -SITE_MEMORY_SECONDS) < SITE_MEMORY_SECONDS:
                continue
            age = app._site_memory.account_age(user_id)
            if age is not None and age < SITE_MEMORY_SECONDS and user_id in site_memory_checked:
                continue
            due_users.append(user_id)
        refs = [
            str(item.get("ref") or "") for item in state.payment_offers(include_inactive=True)
            if str(dict(item.get("fulfillment") or {}).get("kind") or "") == "paid_file"
        ] if is_telegram else []
        for user_id in due_users[:SITE_MEMORY_BATCH]:
            account = app._account_cache.get(user_id, site_api.account, refresh=True)
            if refs and account_is_linked(account):
                answer = site_api.payment_product_states(user_id, refs[:200])
                app._site_memory.save_product_states(user_id, dict(answer.get("states") or {}))
            site_memory_checked[user_id] = now
        if due_users and len(due_users) <= SITE_MEMORY_BATCH:
            logging.info("%s site memory is complete users=%s", platform_name, len(site_memory_checked))
        return 15 if len(due_users) > SITE_MEMORY_BATCH else 600

    # (name, job, seconds to wait after a failure)
    jobs: list[tuple[str, Callable[[], float], float]] = [
        ("account disconnect", account_disconnects, poll),
        ("notification dispatch", notifications, poll),
        ("payment result", payment_results, 30),
        ("verified subscription booklet", subscription_booklets, 30),
        ("site exam purchase list", site_exam_purchases, 120),
    ]
    if is_telegram:
        jobs += [("booklet free access sync", booklet_free_sync, 600), ("term renewal", term_renewals, 600)]
    jobs += [
        ("final exam channel", final_exam_channel, 60),
        ("theory channel digest", theory_channel, 60),
        ("daily content digest", daily_content_digest, 300),
    ]
    if media_dispatcher is not None:
        jobs.append(("booklet delivery retry", booklet_retries, 180))
    jobs += [("Navid daily", navid_daily, 60), ("Navid group", navid_group, 60)]
    if app is not None:
        jobs.append(("Hamiad daily read", hamiad_daily, 600))
        if getattr(app, "_site_memory", None) is not None:
            jobs.append(("site memory", site_memory, 120))

    due = {name: 0.0 for name, _job, _delay in jobs}
    while not stop_event.is_set():
        for name, job, failure_delay in jobs:
            if stop_event.is_set():
                break
            if time.monotonic() < due[name]:
                continue
            try:
                wait = float(job())
            except (SiteApiError, BotApiError) as error:
                wait = failure_delay
                logging.warning(
                    "%s %s unavailable type=%s code=%s",
                    platform_name, name, type(error).__name__, getattr(error, "code", ""),
                )
            except Exception:
                wait = failure_delay
                logging.exception("%s %s failed", platform_name, name)
            due[name] = time.monotonic() + wait
        stop_event.wait(1)


def _run_background_tasks(*, settings, api, state, site_api, platform_name: str, stop_event: threading.Event, unexpected_exit: threading.Event, media_dispatcher=None, app=None) -> None:
    classops_background = threading.Thread(
        target=run_classops_background_loop,
        kwargs={
            "settings": settings,
            "api": api,
            "state": state,
            "site_api": site_api,
            "platform_name": platform_name,
            "stop_event": stop_event,
        },
        name="dent-bot-classops",
        daemon=True,
    )
    classops_background.start()
    try:
        _run_background_tasks_core(
            settings=settings,
            api=api,
            state=state,
            site_api=site_api,
            platform_name=platform_name,
            stop_event=stop_event,
            media_dispatcher=media_dispatcher,
            app=app,
        )
    finally:
        if not stop_event.is_set():
            # Nobody asked to stop: end the process with an error so that
            # systemd starts it again instead of leaving a silent half-bot.
            logging.error("%s background jobs ended unexpectedly", platform_name)
            unexpected_exit.set()
        stop_event.set()
        classops_background.join(timeout=5)
