from __future__ import annotations

import csv
import hashlib
import html
import tempfile
import time
from datetime import timedelta, timezone
from pathlib import Path

from .api import BotApiError
from .app_shell_screens import home
from .message_frames import frame_error
from .navid import local_now
from .payments import identity_from_account
from .persian_datetime import to_persian_digits
from .account_cache import site_is_unreachable
from .site_api import SiteApiError
from .subscriptions import billing_period_label
from .ui import (
    Screen,
    bot_start_url,
    button,
    format_rials,
    keyboard,
    payment_control_center_screen,
    payment_offer_wizard_screen,
    payment_offer_preview_screen,
    payment_offer_admin_detail_screen,
    owner_payment_offers_screen,
    payment_confirm_screen,
    payment_created_screen,
    payment_status_screen,
    account_screen,
    payment_phone_required_screen,
)


class PaymentAppWorkflows:
    """Payment/report workflows mixed into DentBotApp without owning app state."""

    def _account_snapshot(self, user_id: int, *, refresh: bool = False, offline_ok: bool = False) -> dict:
        if self.site_api is None or not hasattr(self.site_api, "account"):
            raise SiteApiError("بررسی امن اتصال حساب در دسترس نیست.", code="SITE_UNAVAILABLE")
        return self._account_cache.get(
            user_id, self.site_api.account, refresh=refresh, offline_ok=offline_ok,
        )

    def _site_is_down(self) -> bool:
        check = getattr(self.site_api, "site_down", None)
        return bool(check()) if callable(check) else False

    @staticmethod
    def _is_purchase_action(name: str) -> bool:
        """Buttons that need the website and its gateway; the rest works without them."""
        return name == "cart" or (name.startswith((
            "cart-", "payment-create:", "payment-create-link:", "term-subscription-buy:",
            "booklet-ai-buy:", "study-pack:", "ai-",
        )) and not name.startswith("cart-deliver:"))

    @staticmethod
    def _purchase_unavailable_screen() -> Screen:
        return Screen(
            "<b>🛒 خرید موقتاً ممکن نیست</b>\n\n"
            "ارتباط ربات با سایت و درگاه پرداخت قطع است و خودش دوباره وصل می‌شود.\n\n"
            "<blockquote>جزوه‌ها، ویس‌ها و فایل‌هایی که قبلاً به آن‌ها دسترسی داشتی باز است.</blockquote>",
            keyboard([button("📚 جزوات", action="notes", style="primary"), button("🏠 خانه", action="home")]),
        )

    def _account_changed(self, user_id: int) -> dict:
        """Read the account again after this user linked, verified or edited it."""
        self._account_cache.pop(user_id, None)
        self._product_state_cache.pop(user_id, None)
        return self._account_snapshot(user_id, refresh=True)

    def _eligible_products(self, user_id: int, *, via_link: bool = False) -> list[dict]:
        account = self._account_snapshot(user_id)
        identity = identity_from_account(account)
        offers = [
            item for item in self.state.eligible_payment_offers(identity, via_link=via_link)
            if (
                not self._is_term_subscription_offer(item)
                and (self.platform == "telegram" or not self._is_paid_file_offer(item))
            )
        ]
        if not offers or self.site_api is None or not hasattr(self.site_api, "payment_product_states"):
            return offers
        states = self._payment_product_states(user_id, offers)
        result: list[dict] = []
        for offer in offers:
            state = dict(states.get(str(offer.get("ref") or "")) or {})
            max_per_user = max(0, int(offer.get("maxPurchasesPerUser") or 0))
            if max_per_user and int(state.get("successCount") or 0) >= max_per_user:
                # A paid one-time product remains visible in the product page so
                # the student can retrieve the canonical receipt.
                result.append(offer)
                continue
            capacity = max(0, int(offer.get("capacity") or 0))
            if capacity and int(state.get("reservedCount") or 0) >= capacity:
                continue
            result.append(offer)
        return result

    @staticmethod
    def _is_term_subscription_offer(offer: dict | None) -> bool:
        fulfillment = dict((offer or {}).get("fulfillment") or {})
        return str(fulfillment.get("kind") or "") == "term_subscription"

    @staticmethod
    def _is_paid_file_offer(offer: dict | None) -> bool:
        fulfillment = dict((offer or {}).get("fulfillment") or {})
        return str(fulfillment.get("kind") or "") == "paid_file"

    @staticmethod
    def _paid_file_asset_is_pdf(asset: dict | None) -> bool:
        value = dict(asset or {})
        return (
            str(value.get("telegramMethod") or "") == "sendDocument"
            and (
                str(value.get("mimeType") or "").lower() == "application/pdf"
                or str(value.get("fileName") or "").lower().endswith(".pdf")
            )
        )

    def _paid_file_access_allowed(self, user_id: int, asset: dict) -> bool:
        if self.platform != "telegram":
            return False
        if int(user_id) == int(self.owner_id):
            return True
        if self.site_api is None or not hasattr(self.site_api, "payment_product_states"):
            return False
        asset_ref = str(asset.get("assetRef") or "").strip()
        if not asset_ref:
            return False
        offer_refs = self.state.paid_file_offer_refs(asset_ref)
        if not offer_refs:
            return False
        try:
            # SiteApiError is not a "no": callers tell the buyer to try again.
            fresh = self.site_api.payment_product_states(int(user_id), offer_refs)
            states = dict(fresh.get("states") or {}) if isinstance(fresh, dict) else {}
            self._site_memory.save_product_states(user_id, states)
        except SiteApiError as error:
            # A purchase the website confirmed earlier stays valid without it.
            states = self._site_memory.product_states(user_id) if site_is_unreachable(error) else {}
            if not any(int(dict(states.get(ref) or {}).get("successCount") or 0) > 0 for ref in offer_refs):
                raise
        except (AttributeError, TypeError, ValueError):
            return False
        return any(
            int(dict(states.get(ref) or {}).get("successCount") or 0) > 0
            for ref in offer_refs
        )

    def protected_media_access_allowed(self, user_id: int, source: dict) -> bool:
        """Live permission check. Raises SiteApiError/BotApiError when it could not be made."""
        if str(source.get("contentKind") or "") == "paid_file":
            return self._paid_file_access_allowed(user_id, source)
        return self._booklet_access_decision(user_id, source)

    def _paid_file_telegram_screen(self, offer: dict | None = None) -> Screen:
        share_url = ""
        if self.platform == "telegram" and isinstance(offer, dict):
            token = str(offer.get("shareToken") or "")
            if token:
                share_url = bot_start_url(
                    self.bot_username,
                    f"product_{token}",
                    platform="telegram",
                )
        rows = []
        if share_url:
            rows.append([button("باز کردن در تلگرام", url=share_url, style="success")])
        rows.append([button("🏠 خانه", action="home")])
        return Screen(
            "<b>📁 فروش فایل در تلگرام</b>\n\n"
            "این فایل فقط در ربات تلگرام خریده و ارسال می‌شود.",
            keyboard(*rows),
        )

    @staticmethod
    def _paid_file_enqueue_screen(status: str) -> Screen:
        messages = {
            "queued": "✅ فایل در صف ارسال است و تا چند لحظهٔ دیگر می‌رسد.",
            "duplicate": "همین فایل هم‌اکنون در صف ارسال توست.",
            "full": "صف ارسال پر است؛ کمی بعد دوباره تلاش کن.",
            "rate-limited": "⏳ درخواست‌ها خیلی سریع تکرار شدند؛ کمی بعد دوباره امتحان کن.",
            "cooldown": "⏳ همین فایل چند لحظه پیش درخواست شده؛ کمی بعد دوباره امتحان کن.",
            "denied": "⚠️ پرداخت معتبر برای این فایل پیدا نشد.",
            "missing": "⚠️ فایل فروش پیدا نشد یا دیگر فعال نیست.",
            "unavailable": "⚠️ ارتباط با سایت قطع است و خریدت بررسی نشد؛ چند دقیقه بعد دوباره بزن.",
        }
        text_value = messages.get(status, "⚠️ فایل قابل ارسال پیدا نشد.")
        return Screen(
            f"<b>📥 دریافت فایل</b>\n\n{text_value}",
            keyboard([button("🛍 محصولات", action="payments"), button("🏠 خانه", action="home")]),
        )

    def _start_paid_file_sale_screen(self, user_id: int) -> Screen:
        if self.platform != "telegram":
            return self._paid_file_telegram_screen()
        dialog = self.state.start_dialog(
            user_id,
            "payment-offer",
            "file",
            {"saleType": "file"},
        )
        return payment_offer_wizard_screen("file", dialog["payload"])

    def _paid_file_delivery_screen(self, user_id: int, asset_ref: str) -> Screen:
        asset = self.state.paid_file_asset(asset_ref)
        if asset is None:
            return self._paid_file_enqueue_screen("missing")
        if self.platform != "telegram":
            offer = None
            for offer_ref in self.state.paid_file_offer_refs(asset_ref):
                offer = self.state.payment_offer(offer_ref, require_active=False)
                if offer is not None:
                    break
            return self._paid_file_telegram_screen(offer)
        try:
            if not self._paid_file_access_allowed(user_id, asset):
                return self._paid_file_enqueue_screen("denied")
        except SiteApiError:
            return self._paid_file_enqueue_screen("unavailable")
        if self.media_dispatcher is None:
            return Screen(
                frame_error("ارسال فایل فعلاً ممکن نیست؛ چند دقیقه بعد دوباره امتحان کن."),
                self._screen("home", user_id).keyboard,
            )
        status = self.media_dispatcher.enqueue_paid_file(user_id, int(asset["id"]))
        return self._paid_file_enqueue_screen(status)

    def _paid_file_purchase_blocker(self, user_id: int, offer: dict) -> Screen | None:
        if not self._is_paid_file_offer(offer):
            return None
        if self.platform != "telegram":
            return self._paid_file_telegram_screen(offer)
        fulfillment = dict(offer.get("fulfillment") or {})
        asset = self.state.paid_file_asset(str(fulfillment.get("assetRef") or ""))
        if asset is None:
            return Screen(
                frame_error("فایل این محصول پیدا نشد؛ خرید موقتاً متوقف است."),
                self._screen("home", user_id).keyboard,
            )
        if not self._paid_file_asset_is_pdf(asset):
            return None
        # PDFs are delivered as the canonical Telegram file (no per-buyer
        # personalization), so no extra identity prerequisite is needed.
        return None

    def _payment_offer_mode_wizard_screen(self, name: str, user_id: int) -> Screen:
        dialog = self.state.dialog(user_id)
        if not dialog or dialog.get("kind") != "payment-offer" or dialog.get("step") != "quantity-mode":
            return Screen(frame_error("فرایند ساخت محصول منقضی شده است."), owner_payment_offers_screen(self._ordinary_payment_offers()).keyboard)
        selected = name.rsplit(":", 1)[1]
        if selected not in {"single", "multiple"}:
            return payment_offer_wizard_screen("quantity-mode", dict(dialog.get("payload") or {}))
        payload = dict(dialog.get("payload") or {})
        payload["allowMultiple"] = selected == "multiple"
        self.state.update_dialog(user_id, step="preview", payload=payload)
        return payment_offer_preview_screen(payload)

    def _payment_offer_quantity_owner_screen(self, name: str, user_id: int) -> Screen:
        if name.startswith("payment-offer-quantity-settings:") and user_id == self.owner_id:
            offer_ref = name.rsplit(":", 1)[1]
            offer = self._ordinary_payment_offer(offer_ref)
            if not offer:
                return Screen(frame_error("محصول پیدا نشد."), owner_payment_offers_screen(self._ordinary_payment_offers()).keyboard)
            return Screen(
                "<b>⚙️ شیوهٔ خرید</b>\n\n"
                f"<b>{html.escape(str(offer.get('title') or 'محصول'))}</b>\n"
                f"<blockquote>وضعیت فعلی: {'چندتایی' if offer.get('allowMultiple') else 'تکی'}\n"
                "تکی: هر سفارش یک عدد. چندتایی: انتخاب تا ۲۰ عدد در هر سفارش؛ "
                "ظرفیت و سقف خرید هر نفر نیز اعمال می‌شوند.</blockquote>",
                keyboard(
                    [button("تکی (هر نفر یک عدد)", action=f"payment-offer-mode-set:{offer_ref}:single")],
                    [button("چندتایی (انتخاب تعداد)", action=f"payment-offer-mode-set:{offer_ref}:multiple", style="success")],
                    [button("↩️ محصول", action=f"payment-offer:{offer_ref}")],
                ),
            )
        if name.startswith("payment-offer-mode-set:") and user_id == self.owner_id:
            parts = name.split(":")
            if len(parts) != 3 or parts[2] not in {"single", "multiple"}:
                return Screen(frame_error("شیوهٔ خرید معتبر نیست."), owner_payment_offers_screen(self._ordinary_payment_offers()).keyboard)
            offer = self._ordinary_payment_offer(parts[1])
            if not offer:
                return Screen(frame_error("محصول پیدا نشد."), owner_payment_offers_screen(self._ordinary_payment_offers()).keyboard)
            try:
                updated = self.state.update_payment_offer(
                    parts[1], {"allowMultiple": parts[2] == "multiple"},
                    actor_user_id=user_id, actor_platform=self.platform,
                )
            except ValueError:
                updated = None
            return payment_offer_admin_detail_screen(updated, bot_username=self.bot_username, platform=self.platform) if updated else Screen(frame_error("برای این محصول امکان تغییر به خرید چندتایی وجود ندارد."), owner_payment_offers_screen(self._ordinary_payment_offers()).keyboard)

    def _payment_quantity_picker_screen(self, name: str, user_id: int) -> Screen:
        via_link = name.startswith("payment-quantity-link:")
        parts = name.split(":")
        if len(parts) != 3 or not parts[2].isdigit() or int(parts[2]) > 20:
            return Screen(frame_error("تعداد انتخابی معتبر نیست."), self._screen("payments", user_id).keyboard)
        account = self._account_snapshot(user_id)
        candidate = self.state.payment_offer_by_share_token(parts[1]) if via_link else None
        offer_ref = str(candidate.get("ref") or "") if candidate else parts[1]
        item = self.state.payment_offer_for_user(offer_ref, identity_from_account(account), via_link=via_link)
        if item is None:
            return Screen(frame_error("محصول در دسترس نیست."), self._screen("payments", user_id).keyboard)
        states = self._payment_product_states(user_id, [item])
        return payment_confirm_screen(
            item,
            action_ref=f"payment-create-link:{parts[1]}" if via_link else "",
            state=dict(states.get(str(item.get("ref") or "")) or {}),
            quantity=int(parts[2]),
        )

    def _payment_multiunit_checkout_screen(self, name: str, user_id: int, request_id: str) -> Screen:
        via_link = name.startswith("payment-create-link:")
        parts = name.split(":")
        if len(parts) not in {2, 3} or (len(parts) == 3 and not parts[2].isdigit()):
            return Screen(frame_error("درخواست خرید معتبر نیست."), self._screen("payments", user_id).keyboard)
        quantity = int(parts[2]) if len(parts) == 3 else 1
        account = self._account_snapshot(user_id, refresh=True)
        if via_link:
            raw_token = parts[1]
            candidate = self.state.payment_offer_by_share_token(raw_token)
            offer = self.state.payment_offer_for_user(str(candidate.get("ref") or ""), identity_from_account(account), via_link=True) if candidate else None
        else:
            offer = self.state.payment_offer_for_user(parts[1], identity_from_account(account))
        if offer is None:
            return Screen(frame_error("این محصول در دسترس این حساب نیست یا اعتبارش پایان یافته است."), self._screen("home", user_id).keyboard)
        if quantity < 1 or quantity > 20 or (quantity > 1 and not offer.get("allowMultiple")):
            return Screen(frame_error("تعداد برای این محصول مجاز نیست."), self._screen("payments", user_id).keyboard)
        blocked = self._paid_file_purchase_blocker(user_id, offer)
        if blocked is not None:
            return blocked
        stable_request_id = hashlib.sha256(request_id.encode("utf-8")).hexdigest()
        try:
            return self._payment_ready_screen(
                user_id,
                self.site_api.create_bot_payment(
                    user_id,
                    offer_ref=str(offer["ref"]),
                    title=str(offer["title"]),
                    description=str(offer["description"]),
                    amount_rials=int(offer["amountRials"]),
                    request_id=stable_request_id,
                    product_version=int(offer.get("version") or 1),
                    available_from=str(offer.get("availableFrom") or ""),
                    expires_at=str(offer.get("expiresAt") or ""),
                    capacity=int(offer.get("capacity") or 0),
                    max_per_user=int(offer.get("maxPurchasesPerUser") or 0),
                    quantity=quantity,
                    allow_multiple=bool(offer.get("allowMultiple")),
                    fulfillment=dict(offer.get("fulfillment") or {}),
                ),
            )
        except SiteApiError as error:
            if error.code == "ACCOUNT_LINK_REQUIRED":
                return account_screen(self.site_url, platform=self.platform)
            if error.code == "PAYMENT_PHONE_REQUIRED":
                return payment_phone_required_screen()
            return Screen(frame_error(str(error)), home(self.site_url, is_owner=user_id == self.owner_id).keyboard)

    def _ordinary_payment_offers(self, *, include_inactive: bool = True) -> list[dict]:
        return [
            item for item in self.state.payment_offers(include_inactive=include_inactive)
            if not self._is_term_subscription_offer(item)
        ]

    def _ordinary_payment_offer(self, offer_ref: str) -> dict | None:
        item = self.state.payment_offer(offer_ref, require_active=False)
        return None if self._is_term_subscription_offer(item) else item

    def _payment_ready_screen(self, user_id: int, result: dict) -> Screen:
        """The gateway button, also kept for «بررسی وضعیت پرداخت» of the same order."""
        order_token = str(result.get("orderToken") or "")
        redirect_url = str(result.get("redirectUrl") or "")
        if order_token and redirect_url.startswith("https://"):
            self.state.remember_payment_link(order_token, user_id, redirect_url)
        return payment_created_screen(
            result,
            platform=self.platform,
            return_to_bot_enabled=self.payment_return_v1_enabled,
        )

    def _payment_status_view(self, user_id: int, order_token: str, payload: dict) -> Screen:
        payload = self._activate_subscription_from_payment_status(user_id, order_token, dict(payload))
        return payment_status_screen(
            payload,
            platform=self.platform,
            order_token=order_token,
            return_to_bot_enabled=self.payment_return_v1_enabled,
            continue_url=self.state.payment_link(order_token, user_id),
        )

    def _payment_product_states(self, user_id: int, offers: list[dict]) -> dict:
        refs = tuple(sorted(str(item.get("ref") or "") for item in offers if item.get("ref")))
        if not refs or self.site_api is None or not hasattr(self.site_api, "payment_product_states"):
            return {}
        now = time.monotonic()
        cached = self._product_state_cache.get(int(user_id))
        if cached is not None and now - cached[0] < 12 and cached[1] == refs:
            return dict(cached[2])
        try:
            payload = self.site_api.payment_product_states(user_id, list(refs))
        except SiteApiError as error:
            if not site_is_unreachable(error):
                raise
            # Only for showing; buying asks the website itself.
            known = self._site_memory.product_states(user_id)
            return {ref: known[ref] for ref in refs if ref in known}
        states = dict(payload.get("states") or {})
        self._site_memory.save_product_states(user_id, states)
        self._product_state_cache[int(user_id)] = (now, refs, states)
        return states

    def _activate_subscription_from_payment_status(
        self, user_id: int, order_token: str, payload: dict
    ) -> dict:
        """Activate only from canonical provider-verified website state."""
        if str(payload.get("status") or "") != "success":
            return payload

        cart_checkout = self.state.commerce_cart_checkout_by_order(order_token)
        if cart_checkout is not None:
            if (
                str(cart_checkout.get("platform") or "") != self.platform
                or int(cart_checkout.get("platformUserId") or 0) != int(user_id)
                or not str(payload.get("verifiedAt") or "").strip()
                or int(payload.get("amountRials") or 0) != int(cart_checkout.get("amountRials") or -1)
            ):
                return payload
            proof_id = "status-" + hashlib.sha256(order_token.encode("ascii")).hexdigest()[:48]
            try:
                activated = self.state.activate_commerce_cart_checkout(
                    order_token=order_token,
                    delivery_id=proof_id,
                    platform=self.platform,
                    platform_user_id=user_id,
                    amount_rials=int(payload["amountRials"]),
                    verified_at=str(payload["verifiedAt"]),
                    payment_order_ref=str(payload.get("orderId") or payload.get("trackingRef") or ""),
                )
            except (TypeError, ValueError, RuntimeError):
                return payload
            deliverable = any(
                (
                    str(item.get("kind") or "") == "ai_booklet"
                    or str(dict(item.get("fulfillment") or {}).get("kind") or "") == "paid_file"
                )
                for item in activated.get("items", [])
                if isinstance(item, dict)
            )
            result = dict(payload)
            result["cartItems"] = [dict(item) for item in activated.get("items", []) if isinstance(item, dict)]
            result["fulfillment"] = {
                "kind": "cart",
                "text": (
                    "همهٔ دسترسی‌های سبد فعال شد. فایل‌های خریداری‌شده را از دکمهٔ زیر دریافت کن."
                    if deliverable
                    else "همهٔ دسترسی‌های سبد خرید فعال شد."
                ),
                **({"action": f"cart-deliver:{order_token}"} if deliverable else {}),
            }
            return result

        ai_checkout = self.state.ai_booklet_checkout_by_order(order_token)
        if ai_checkout is not None:
            if (
                str(ai_checkout.get("platform") or "") != self.platform
                or int(ai_checkout.get("platformUserId") or 0) != int(user_id)
                or not str(payload.get("verifiedAt") or "").strip()
                or int(payload.get("amountRials") or 0) != int(ai_checkout.get("amountRials") or -1)
            ):
                return payload
            proof_id = "status-" + hashlib.sha256(order_token.encode("ascii")).hexdigest()[:48]
            try:
                entitlement = self.state.activate_paid_ai_booklet(
                    order_token=order_token,
                    delivery_id=proof_id,
                    platform=self.platform,
                    platform_user_id=user_id,
                    amount_rials=int(payload["amountRials"]),
                    verified_at=str(payload["verifiedAt"]),
                    payment_order_ref=str(payload.get("orderId") or payload.get("trackingRef") or ""),
                )
            except (TypeError, ValueError, RuntimeError):
                return payload
            result = dict(payload)
            result["fulfillment"] = {
                "text": "دسترسی جزوه هوش مصنوعی همین جلسه فعال شد.",
                "action": (
                    f"booklet-ai-get:{entitlement.get('courseCode')}:"
                    f"{int(entitlement.get('sessionNo') or 0)}"
                ),
            }
            return result

        checkout = self.state.term_subscription_checkout_by_order(order_token)
        if checkout is None:
            return payload
        if (
            str(checkout.get("platform") or "") != self.platform
            or int(checkout.get("platformUserId") or 0) != int(user_id)
            or not str(payload.get("verifiedAt") or "").strip()
            or int(payload.get("amountRials") or 0) != int(checkout.get("amountRials") or -1)
        ):
            return payload
        proof_id = "status-" + hashlib.sha256(order_token.encode("ascii")).hexdigest()[:48]
        try:
            entitlement = self.state.activate_paid_term_subscription(
                order_token=order_token, delivery_id=proof_id, platform=self.platform,
                platform_user_id=user_id, amount_rials=int(payload["amountRials"]),
                verified_at=str(payload["verifiedAt"]),
                payment_order_ref=str(payload.get("orderId") or payload.get("trackingRef") or ""),
            )
        except (TypeError, ValueError, RuntimeError):
            return payload
        result = dict(payload)
        result["fulfillment"] = {
            "kind": "term_subscription",
            "text": f"اشتراک {billing_period_label(entitlement.get('billingPeriod'))} فعال شد.",
            "action": "notes",
        }
        return result

    def _owner_payment_summary(self, user_id: int) -> dict:
        if self.site_api is None or not hasattr(self.site_api, "payment_owner_dashboard"):
            return {}
        try:
            return self.site_api.payment_owner_dashboard(user_id)
        except SiteApiError:
            return {}

    def _term_subscription_report(self, user_id: int, term: int) -> dict:
        report = self.state.term_subscription_report(term)
        if self.site_api is None or not hasattr(self.site_api, "payment_directory"):
            return report
        try:
            directory = [
                item for item in self.site_api.payment_directory(user_id, limit=500).get("items", [])
                if isinstance(item, dict) and str(item.get("studentNumber") or "").isdigit()
            ]
            total = len({str(item.get("studentNumber")) for item in directory})
            report["directoryCount"] = total
            report["withoutSubscription"] = max(0, total - int(report.get("totalActiveAccess") or 0))
        except SiteApiError:
            pass
        return report

    def _payment_people_report(
        self, user_id: int, item: dict, *, date_from: str = "", date_to: str = ""
    ) -> dict:
        if self.site_api is None or not hasattr(self.site_api, "payment_product_report"):
            raise SiteApiError("گزارش پرداخت در دسترس نیست.", code="PAYMENT_REPORT_UNAVAILABLE")
        report = dict(self.site_api.payment_product_report(
            user_id, offer_ref=str(item.get("ref") or ""), date_from=date_from, date_to=date_to
        ))
        audience = dict(item.get("audience") or {})
        mode = str(audience.get("mode") or "all")
        targets: list[dict] = []
        if mode in {"cohorts", "users", "lists"} and hasattr(self.site_api, "payment_directory"):
            directory = [entry for entry in self.site_api.payment_directory(user_id, limit=500).get("items", []) if isinstance(entry, dict)]
            student_numbers = set(str(value) for value in audience.get("studentNumbers", []))
            if mode == "lists":
                student_numbers = set(self.state.saved_audience_members(list(audience.get("listRefs") or [])))
            cohorts = set(str(value) for value in audience.get("cohorts", []))
            for entry in directory:
                student = str(entry.get("studentNumber") or "")
                if (mode == "cohorts" and str(entry.get("cohortKey") or "") in cohorts) or (mode != "cohorts" and student in student_numbers):
                    targets.append(entry)
        payer_numbers = {str(entry.get("studentNumber") or "") for entry in report.get("payers", []) if isinstance(entry, dict)}
        report["unpaid"] = [entry for entry in targets if str(entry.get("studentNumber") or "") not in payer_numbers]
        report["targets"] = targets
        report["targetCount"] = len(targets) if mode in {"cohorts", "users", "lists"} else None
        report["unpaidCount"] = len(report["unpaid"]) if report["targetCount"] is not None else None
        return report

    @staticmethod
    def _payment_period_bounds(period: str) -> tuple[str, str]:
        now = local_now("Asia/Tehran")
        if period == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "7":
            start = now - timedelta(days=7)
        elif period == "30":
            start = now - timedelta(days=30)
        else:
            return "", ""
        return start.astimezone(timezone.utc).isoformat(), now.astimezone(timezone.utc).isoformat()

    def _payment_transaction_filter_state(self, user_id: int) -> dict:
        return dict(self._payment_filters.get(int(user_id)) or {})

    def _payment_transactions_payload(self, user_id: int, *, page: int = 0, limit: int = 10) -> dict:
        if self.site_api is None or not hasattr(self.site_api, "payment_transactions"):
            raise SiteApiError("گزارش تراکنش در دسترس نیست.", code="PAYMENT_REPORT_UNAVAILABLE")
        filters = self._payment_transaction_filter_state(user_id)
        return self.site_api.payment_transactions(
            user_id,
            query=str(filters.get("query") or ""),
            offer_ref=str(filters.get("offerRef") or ""),
            status=str(filters.get("status") or ""),
            platform=str(filters.get("platform") or ""),
            gateway=str(filters.get("gateway") or ""),
            date_from=str(filters.get("dateFrom") or ""),
            date_to=str(filters.get("dateTo") or ""),
            page=max(0, int(page)), limit=max(1, min(100, int(limit))),
        )

    def _all_payment_transactions(self, user_id: int, *, filtered: bool, offer_ref: str = "") -> list[dict]:
        if self.site_api is None or not hasattr(self.site_api, "payment_transactions"):
            raise SiteApiError("خروجی تراکنش در دسترس نیست.", code="PAYMENT_EXPORT_UNAVAILABLE")
        filters = self._payment_transaction_filter_state(user_id) if filtered else {}
        if offer_ref:
            filters["offerRef"] = offer_ref
        rows: list[dict] = []
        for page in range(100):
            payload = self.site_api.payment_transactions(
                user_id,
                query=str(filters.get("query") or ""), offer_ref=str(filters.get("offerRef") or ""),
                status=str(filters.get("status") or ""), platform=str(filters.get("platform") or ""),
                gateway=str(filters.get("gateway") or ""), date_from=str(filters.get("dateFrom") or ""),
                date_to=str(filters.get("dateTo") or ""), page=page, limit=100,
            )
            chunk = [item for item in payload.get("items", []) if isinstance(item, dict)]
            rows.extend(chunk)
            total = max(0, int(payload.get("total") or len(rows)))
            if not chunk or len(rows) >= total:
                break
        return rows

    def _payment_audience_search_results(self, payload: dict) -> Screen:
        selected = {str(value) for value in payload.get("selected", [])}
        candidates = [item for item in payload.get("candidates", []) if isinstance(item, dict)][:12]
        lines = ["<b>👥 انتخاب مخاطبان</b>", "", f"انتخاب‌شده: <b>{to_persian_digits(len(selected))}</b> نفر"]
        rows: list[list[dict]] = []
        for item in candidates:
            student = str(item.get("studentNumber") or "")
            if not student.isdigit():
                continue
            marker = "✅" if student in selected else "◻️"
            name = str(item.get("name") or student)
            rows.append([button(f"{marker} {name[:24]} · {to_persian_digits(student)}", action=f"payment-audience-select:{student}")])
        if not candidates:
            lines.append("نتیجه‌ای پیدا نشد.")
        rows.extend((
            [button("🔎 جستجوی بیشتر", action="payment-audience-search-more")],
            [button("💾 ذخیره فهرست", action="payment-audience-selection-save", style="success")],
            [button("انصراف", action="payment-audiences")],
        ))
        return Screen("\n".join(lines), keyboard(*rows))

    def _payment_export_rows(self, user_id: int, scope: str, kind: str) -> list[dict]:
        if scope in {"all", "filtered"}:
            return self._all_payment_transactions(user_id, filtered=scope == "filtered")
        item = self._ordinary_payment_offer(scope)
        if item is None:
            raise SiteApiError("محصول پیدا نشد.", code="PRODUCT_NOT_FOUND")
        if kind in {"paid", "unpaid"}:
            report = self._payment_people_report(user_id, item)
            people = report.get("payers" if kind == "paid" else "unpaid", [])
            return [
                {
                    "payerName": str(person.get("name") or ""),
                    "studentNumber": str(person.get("studentNumber") or ""),
                    "title": str(item.get("title") or ""),
                    "amountRials": int(person.get("amountRials") or item.get("amountRials") or 0) if kind == "paid" else 0,
                    "status": "success" if kind == "paid" else "unpaid",
                    "createdAt": str(person.get("paidAt") or ""),
                    "trackingRef": "",
                    "originPlatform": self.platform,
                    "gateway": "",
                }
                for person in people if isinstance(person, dict)
            ]
        return self._all_payment_transactions(user_id, filtered=False, offer_ref=scope)

    def _send_payment_export(self, chat_id: int, user_id: int, scope: str, kind: str) -> None:
        rows = self._payment_export_rows(user_id, scope, kind)
        fields = [
            ("نام", "payerName"), ("شماره دانشجویی", "studentNumber"), ("محصول", "title"),
            ("مبلغ ریال", "amountRials"), ("وضعیت", "status"), ("ایجاد", "createdAt"),
            ("پرداخت", "paidAt"), ("تأیید", "verifiedAt"), ("کد پیگیری", "trackingRef"),
            ("پلتفرم", "originPlatform"), ("درگاه", "gateway"),
        ]
        with tempfile.TemporaryDirectory(prefix="dent-payment-export-") as temp_dir:
            output = Path(temp_dir) / f"dent-payments-{kind}-{int(time.time())}.csv"
            with output.open("w", encoding="utf-8-sig", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow([label for label, _key in fields])
                for row in rows:
                    writer.writerow([row.get(key, "") for _label, key in fields])
            self.api.send_document_path(
                chat_id, output, caption=f"<b>📤 خروجی پرداخت‌ها</b>\n\n{to_persian_digits(len(rows))} ردیف · CSV سازگار با Excel",
                filename=output.name, content_type="text/csv; charset=utf-8",
            )
        self.state.record_payment_action(
            "payment-exported", actor_user_id=user_id, actor_platform=self.platform,
            offer_ref="" if scope in {"all", "filtered"} else scope, note=f"{scope}:{kind}:{len(rows)}",
        )

    def _send_term_subscription_export(self, chat_id: int, user_id: int, term: int, kind: str) -> None:
        rows = self.state.term_access_export_rows(term)
        with tempfile.TemporaryDirectory(prefix="dent-subscription-export-") as temp_dir:
            suffix = "csv" if kind == "csv" else "txt"
            output = Path(temp_dir) / f"term-{term}-subscription-{int(time.time())}.{suffix}"
            if kind == "csv":
                fields = (
                    ("نام", "displayName"), ("شماره دانشجویی", "studentNumber"),
                    ("نوع دسترسی", "accessType"), ("دوره", "billingPeriod"),
                    ("وضعیت", "status"), ("اعطا", "grantedAt"), ("انقضا", "expiresAt"),
                    ("یادداشت", "note"),
                )
                with output.open("w", encoding="utf-8-sig", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow([label for label, _key in fields])
                    for row in rows:
                        writer.writerow([row.get(key, "") for _label, key in fields])
            else:
                lines = [f"اشتراک جزوات ترم {term}", ""]
                for index, row in enumerate(rows, 1):
                    lines.append(
                        f"{index}. {row.get('displayName') or '—'} | {row.get('studentNumber') or '—'} | "
                        f"{row.get('accessType') or '—'} | {row.get('billingPeriod') or 'دسترسی رایگان'} | "
                        f"{row.get('status') or '—'}"
                    )
                output.write_text("\n".join(lines), encoding="utf-8")
            self.api.send_document_path(
                chat_id, output,
                caption=f"<b>📤 خروجی اشتراک جزوات ترم {to_persian_digits(term)}</b>\n\n{to_persian_digits(len(rows))} ردیف",
                filename=output.name,
                content_type="text/csv; charset=utf-8" if kind == "csv" else "text/plain; charset=utf-8",
            )

    def _send_payment_reminder_batch(self, chat_id: int, user_id: int, offer_ref: str, batch_ref: str) -> None:
        batch = self.state.payment_reminder(batch_ref)
        item = self._ordinary_payment_offer(offer_ref)
        if not batch or batch.get("status") != "preview" or batch.get("offerRef") != offer_ref or item is None:
            self.api.send(chat_id, frame_error("پیش‌نمایش یادآوری منقضی یا قبلاً استفاده شده است."), payment_control_center_screen([]).keyboard)
            return
        report = self._payment_people_report(user_id, item)
        recipients = [person for person in report.get("unpaid", []) if str(person.get("platformUserId") or "").isdigit()][:50]
        self.state.finish_payment_reminder(batch_ref, status="sending", sent_count=0)
        sent = 0
        for person in recipients:
            try:
                self.api.send(
                    int(person["platformUserId"]),
                    f"<b>🔔 یادآوری پرداخت</b>\n\n<b>{html.escape(str(item.get('title') or 'محصول'))}</b>\n"
                    f"مبلغ: <code>{html.escape(format_rials(item.get('amountRials')))}</code>\n"
                    "اگر قبلاً پرداخت کرده‌ای، این پیام را نادیده بگیر.",
                    keyboard([button("مشاهده محصول", action=f"payment-confirm:{offer_ref}", style="success")]),
                )
                sent += 1
                time.sleep(0.05)
            except BotApiError:
                continue
        self.state.finish_payment_reminder(batch_ref, status="sent" if sent == len(recipients) else "failed", sent_count=sent)
        self.state.record_payment_action(
            "payment-reminder-sent", actor_user_id=user_id, actor_platform=self.platform,
            offer_ref=offer_ref, note=f"{sent}/{len(recipients)}",
        )
        self.api.send(
            chat_id,
            f"<b>🔔 یادآوری‌ها پردازش شد</b>\n\nارسال موفق: <b>{to_persian_digits(sent)}</b> از <b>{to_persian_digits(len(recipients))}</b>",
            keyboard([button("↩️ آمار", action=f"payment-offer-stats:{offer_ref}")]),
        )

    def _send_payment_product_batch(self, chat_id: int, user_id: int, offer_ref: str, batch_ref: str) -> None:
        batch = self.state.payment_reminder(batch_ref)
        item = self._ordinary_payment_offer(offer_ref)
        if not batch or batch.get("status") != "preview" or batch.get("offerRef") != offer_ref or item is None:
            self.api.send(chat_id, frame_error("پیش‌نمایش ارسال منقضی یا قبلاً استفاده شده است."), payment_control_center_screen([]).keyboard)
            return
        if self._is_paid_file_offer(item) and self.platform != "telegram":
            self.state.finish_payment_reminder(batch_ref, status="failed", sent_count=0)
            self.api.send(
                chat_id,
                frame_error("ارسال لینک فروش فایل از بخش تلگرام انجام می‌شود."),
                keyboard([button("↩️ محصول", action=f"payment-offer:{offer_ref}")]),
            )
            return
        report = self._payment_people_report(user_id, item)
        recipients = [person for person in report.get("targets", []) if str(person.get("platformUserId") or "").isdigit()][:50]
        share_url = bot_start_url(
            self.bot_username,
            f"product_{str(item.get('shareToken') or '')}",
            platform=self.platform,
        )
        if not share_url:
            self.state.finish_payment_reminder(batch_ref, status="failed", sent_count=0)
            self.api.send(chat_id, frame_error("لینک امن محصول ساخته نشد."), payment_control_center_screen([]).keyboard)
            return
        self.state.finish_payment_reminder(batch_ref, status="sending", sent_count=0)
        sent = 0
        for person in recipients:
            try:
                self.api.send(
                    int(person["platformUserId"]),
                    f"<b>🛍 محصول جدید</b>\n\n<b>{html.escape(str(item.get('title') or 'محصول'))}</b>\n"
                    f"مبلغ: <code>{html.escape(format_rials(item.get('amountRials')))}</code>\n"
                    "برای خرید، دکمهٔ زیر را بزن.",
                    keyboard([button("مشاهده محصول", url=share_url, style="success")]),
                )
                sent += 1
                time.sleep(0.05)
            except BotApiError:
                continue
        self.state.finish_payment_reminder(batch_ref, status="sent" if sent == len(recipients) else "failed", sent_count=sent)
        self.state.record_payment_action(
            "payment-product-shared", actor_user_id=user_id, actor_platform=self.platform,
            offer_ref=offer_ref, note=f"{sent}/{len(recipients)}",
        )
        self.api.send(
            chat_id,
            f"<b>📤 ارسال محصول پردازش شد</b>\n\nارسال موفق: <b>{to_persian_digits(sent)}</b> از <b>{to_persian_digits(len(recipients))}</b>",
            keyboard([button("↩️ محصول", action=f"payment-offer:{offer_ref}")]),
        )
