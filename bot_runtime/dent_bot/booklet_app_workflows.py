from __future__ import annotations

import html
import logging
import threading
import time
from datetime import date, datetime

from .account_cache import account_entry_allowed, site_is_unreachable
from .ai_booklets import (
    AI_BOOKLET_CONTENT_KIND,
    AI_BOOKLET_PRICE_RIALS,
    ai_booklet_offer_ref,
    ai_booklet_request_id,
)
from .api import BotApiError
from .booklets import (
    RESOURCE_LABELS,
    ai_booklet_bulk_selection_screen,
    ai_booklet_purchase_screen,
    bale_unavailable_screen,
    course_by_key,
    courses_screen as booklet_courses_screen,
    resources_screen as booklet_resources_screen,
    session_by_number,
    sessions_screen as booklet_sessions_screen,
    source_records_from_channel_post,
)
from .booklet_sources import source_policy_for_channel
from .cart import CHECKOUT_FAILED_TEXT, cart_checkout_request_id
from .message_frames import frame_error
from .payments import identity_from_account
from .persian_datetime import tehran_timezone, to_persian_digits
from .site_api import SiteApiError
from .regular_booklet_sources import course_regular_booklets
from .subscriptions import policy_is_effective, subscription_identity_from_account
from .study_campaign import (
    BUNDLES, ENDO_COURSE_KEY, ENDO_SESSIONS,
    PATHOLOGY_COURSE_KEY, DENTNOTE_ANCHOR_SESSION,
)
from .ui import (
    Screen,
    button,
    keyboard,
    payment_created_screen,
    payment_phone_required_screen,
    payment_confirm_screen,
    term_subscription_screen,
)


# One live permission check covers the files of one tap (a 12-file package used
# to repeat the same website and channel requests up to 36 times).
DELIVERY_CHECK_SECONDS = 30.0
# The syllabus is the same for everyone and changes a few times a week.
CATALOG_FRESH_SECONDS = 120.0
CATALOG_STALE_SECONDS = 3600.0
CATALOG_OUTAGE_SECONDS = 86400.0
# The request surely never reached the website (unlike SITE_OUTCOME_UNKNOWN).
SITE_CLOSED_CODES = frozenset({"SITE_UNAVAILABLE", "SITE_CIRCUIT_OPEN"})


STUDY_PACK_EXAMS = (
    (date(2026, 11, 1), "🦷 کوییز پنجم مبانی اندو ۲ · یکشنبه ۱۰ آبان"),
    (date(2026, 11, 3), "🔬 امتحان پاتولوژی عملی ۱ · سه‌شنبه ۱۲ آبان"),
)


def _upcoming_exam_lines(today: date) -> str:
    lines = [text for day, text in STUDY_PACK_EXAMS if day >= today]
    return "<blockquote>" + "\n".join(lines) + "</blockquote>\n\n" if lines else ""


class BookletAppWorkflows:
    """Shared-syllabus Booklets flow, isolated from the central bot router."""

    _catalog_snapshot: tuple[float, dict] | None = None
    _catalog_refreshing = False

    @staticmethod
    def _is_booklet_action(name: str) -> bool:
        return name == "notes" or name.startswith(
            (
                "booklet-course:",
                "booklet-dentnotes:",
                "booklet-fastreviews:",
                "booklet-bulk:",
                "booklet-session:",
                "booklet-resource:",
                "booklet-ai-buy:",
                "booklet-ai-get:",
                "ai-all:",
                "ai-pick:",
                "ai-more:",
                "ai-toggle:",
                "ai-page:",
                "ai-select-all",
                "ai-select-none",
                "ai-checkout",
                "study-pack",
            )
        )

    def _booklet_catalog(self, user_id: int, *, refresh: bool = False) -> dict:
        """Shared, read-only syllabus: one copy per process instead of one request per tap."""
        snapshot = self._catalog_snapshot
        age = time.monotonic() - snapshot[0] if snapshot is not None else 0.0
        if snapshot is not None and not refresh:
            if age < CATALOG_FRESH_SECONDS:
                return snapshot[1]
            if age < CATALOG_STALE_SECONDS:
                self._refresh_catalog_behind(user_id)
                return snapshot[1]
        try:
            return self._load_booklet_catalog(user_id)
        except SiteApiError as error:
            if snapshot is not None and age < CATALOG_OUTAGE_SECONDS:
                logging.warning("booklet catalog served from memory code=%s", error.code)
                return snapshot[1]
            saved = self._site_memory.catalog() if site_is_unreachable(error) else None
            if saved is not None:
                logging.warning("booklet catalog served from the saved copy code=%s", error.code)
                return saved
            raise

    def _refresh_catalog_behind(self, user_id: int) -> None:
        if self._catalog_refreshing:
            return
        self._catalog_refreshing = True

        def run() -> None:
            try:
                self._load_booklet_catalog(user_id)
            except Exception as error:
                logging.info("booklet catalog refresh skipped type=%s", type(error).__name__)
            finally:
                self._catalog_refreshing = False

        threading.Thread(target=run, name="dent-catalog-refresh", daemon=True).start()

    def _load_booklet_catalog(self, user_id: int) -> dict:
        if self.site_api is None:
            raise SiteApiError("منبع مشترک طرح درس فعلاً در دسترس نیست.", code="SITE_UNAVAILABLE")
        catalog = dict(self.site_api.booklet_catalog(user_id) or {})
        if (
            str(catalog.get("contractVersion") or "") != "term7-booklet-catalog-v1"
            or int(catalog.get("term") or 0) != 7
            or not isinstance(catalog.get("courses"), list)
        ):
            raise SiteApiError("نسخهٔ طرح درس جزوات معتبر نیست.", code="INVALID_BOOKLET_CATALOG")
        self._catalog_snapshot = (time.monotonic(), catalog)
        try:
            self._site_memory.save_catalog(catalog)
        except Exception:
            logging.exception("booklet catalog copy was not saved")
        return catalog

    def _booklet_access_screen(self, user_id: int) -> tuple[bool, Screen | None]:
        if user_id == self.owner_id:
            return True, None
        policy = self.state.term_access_policy(7) or {}
        account = self._account_snapshot(user_id) if self.site_api is not None else {}
        identity = subscription_identity_from_account(account)
        booklet_profile = (
            dict(account.get("bookletProfile") or {})
            if isinstance(account.get("bookletProfile"), dict)
            else {}
        )
        free_system_access = identity is not None and booklet_profile.get("freeSubscriptionEligible") is True
        if free_system_access:
            self.state.ensure_automatic_booklet_entitlement(
                student_number=identity.student_number,
                display_name=identity.display_name,
                term=7,
            )
            return True, None
        if identity is not None:
            self.state.revoke_automatic_booklet_entitlement(
                student_number=identity.student_number,
                term=7,
            )
        decision = self.state.term_access_decision(identity.subject_key if identity else "", 7)
        decision["freeSubscriptionEligible"] = booklet_profile.get("freeSubscriptionEligible") is True
        if policy_is_effective(policy) and identity is None:
            return False, self._unlinked_access_screen(user_id, account)
        if decision.get("allowed"):
            return True, None
        return False, term_subscription_screen(policy, decision, term=7)

    def _render_booklet_screen(self, chat_id: int, message_id: int, screen: Screen) -> None:
        if message_id > 0:
            try:
                self.api.edit(chat_id, message_id, screen.text, screen.keyboard)
                return
            except BotApiError as error:
                lowered = str(error).lower()
                if "message is not modified" in lowered:
                    return
                if not any(
                    marker in lowered
                    for marker in (
                        "message to edit not found",
                        "message can't be edited",
                        "message can not be edited",
                    )
                ):
                    raise
        self.api.send(chat_id, screen.text, screen.keyboard)

    def _handle_booklet_source_post(self, message: dict) -> None:
        if self.platform != "telegram":
            return
        chat = dict(message.get("chat") or {})
        source_chat_id = int(chat.get("id") or 0)
        policy = source_policy_for_channel(
            source_chat_id,
            booklet_source_channel_id=self.booklet_source_channel_id,
            power_source_channel_id=self.power_source_channel_id,
        )
        if policy is None:
            return
        message_id = int(message.get("message_id") or 0)
        if message_id <= 0:
            return
        try:
            catalog = self._booklet_catalog(self.owner_id, refresh=True)
        except SiteApiError as error:
            logging.warning("booklet source catalog refresh skipped code=%s", error.code)
            return
        records = source_records_from_channel_post(
            message,
            catalog,
            allowed_kinds=policy.allowed_kinds,
        )
        count = self.state.replace_protected_media_message(
            source_chat_id,
            message_id,
            records,
        )
        logging.info(
            "booklet source catalog updated source=%s routes=%s",
            policy.role,
            count,
        )

    def booklet_access_allowed(self, user_id: int, source: dict) -> bool:
        """Live yes/no check; anything that could not be verified is a no."""
        try:
            return self._booklet_access_decision(user_id, source, max_age=0.0)
        except (SiteApiError, BotApiError, AttributeError, TypeError, ValueError):
            return False

    def _booklet_shown_as_open(self, user_id: int, source: dict) -> bool:
        """For drawing a menu only: the snapshot is enough, the tap is checked live."""
        if self.platform != "telegram":
            return False
        if user_id == self.owner_id:
            return True
        try:
            account = self._account_snapshot(user_id)
            return self._account_opens_booklet(account, source)
        except (SiteApiError, AttributeError, TypeError, ValueError):
            return False

    def _booklet_access_decision(
        self, user_id: int, source: dict, *, max_age: float = DELIVERY_CHECK_SECONDS
    ) -> bool:
        """Permission check before a file is queued and again before it is sent.

        A batch of files for one student shares one live account and channel
        check for a few seconds. While the website is unreachable its last
        answer about this student counts, so files keep going out. Raises
        SiteApiError/BotApiError when nothing is known, which is not a refusal.
        """
        if self.platform != "telegram":
            return False
        if int(source.get("term") or 0) != 7 or not str(source.get("courseTag") or "").strip():
            return False
        is_ai = str(source.get("contentKind") or "").strip() == AI_BOOKLET_CONTENT_KIND
        if is_ai and not str(source.get("courseCode") or "").strip():
            return False
        if user_id == self.owner_id and not is_ai:
            return True
        if self.site_api is None:
            return False
        account = self._account_cache.get(
            user_id, self.site_api.account, max_age=max_age, offline_ok=True,
        )
        if not self._account_opens_booklet(account, source):
            return False
        return self._is_current_channel_member(user_id, max_age=max_age)

    def _is_current_channel_member(self, user_id: int, *, max_age: float) -> bool:
        if not self.required_channel_username:
            return True
        now = time.monotonic()
        with self._menu_membership_lock:
            epoch = self._menu_membership_epoch
            checked = self._delivery_membership.get(user_id)
        if checked is not None and checked[0] == epoch and now - checked[1] < max_age:
            return True
        member = bool(self.api.is_chat_member(f"@{self.required_channel_username}", user_id))
        with self._menu_membership_lock:
            if member:
                if len(self._delivery_membership) >= 4096:
                    self._delivery_membership.clear()
                self._delivery_membership[user_id] = (epoch, now)
            else:
                self._delivery_membership.pop(user_id, None)
        return member

    def _account_opens_booklet(self, account: dict, source: dict) -> bool:
        term = int(source.get("term") or 0)
        identity = subscription_identity_from_account(account)
        if str(source.get("contentKind") or "").strip() == AI_BOOKLET_CONTENT_KIND:
            return identity is not None and self.state.has_ai_booklet_access(
                identity.subject_key,
                term=term,
                course_code=str(source.get("courseCode") or "").strip(),
                session_no=int(source.get("sessionNo") or 0),
            )
        if not account_entry_allowed(account):
            return False
        booklet_profile = (
            dict(account.get("bookletProfile") or {})
            if isinstance(account.get("bookletProfile"), dict)
            else {}
        )
        if identity is not None and booklet_profile.get("freeSubscriptionEligible") is True:
            self.state.ensure_automatic_booklet_entitlement(
                student_number=identity.student_number,
                display_name=identity.display_name,
                term=term,
            )
            return True
        if identity is not None:
            self.state.revoke_automatic_booklet_entitlement(
                student_number=identity.student_number,
                term=term,
            )
        decision = self.state.term_access_decision(identity.subject_key if identity else "", term)
        return bool(decision.get("allowed"))

    def _handle_booklet_action(
        self,
        *,
        chat_id: int,
        user_id: int,
        name: str,
        message_id: int,
    ) -> None:
        legacy_dialog = self.state.dialog(user_id)
        if legacy_dialog is not None and str(legacy_dialog.get("kind") or "") == "booklets-v1":
            self.state.clear_dialog(user_id)
            self._remove_reply_keyboard(chat_id)

        if self.platform != "telegram":
            self._render_booklet_screen(chat_id, message_id, bale_unavailable_screen())
            return

        try:
            catalog = self._booklet_catalog(user_id)
            regular_resource = (
                name.startswith("booklet-bulk:")
                or (
                    name.startswith("booklet-resource:")
                    and name.rsplit(":", 1)[-1]
                    not in {AI_BOOKLET_CONTENT_KIND, "dentnote", "flashcard", "fast_review"}
                )
            )
            if regular_resource:
                allowed, blocked_screen = self._booklet_access_screen(user_id)
                if not allowed:
                    assert blocked_screen is not None
                    self._render_booklet_screen(chat_id, message_id, blocked_screen)
                    return
            screen = self._booklet_screen_for_action(name, user_id, catalog)
        except SiteApiError as error:
            if error.code == "PAYMENT_PHONE_REQUIRED":
                screen = payment_phone_required_screen()
            elif error.code in SITE_CLOSED_CODES and self._is_purchase_action(name):
                screen = self._purchase_unavailable_screen()
            else:
                screen = Screen(
                    frame_error(str(error)),
                    keyboard(
                        [button("🔄 تلاش دوباره", action=name if len(name) <= 60 else "notes", style="primary")],
                        [button("📚 جزوات", action="notes"), button("🏠 خانه", action="home")],
                    ),
                )
        except BotApiError:
            raise
        except Exception:
            logging.exception("booklet screen failed action=%s", name.split(":", 1)[0])
            screen = Screen(
                frame_error("این بخش باز نشد؛ یک بار دیگر امتحان کن."),
                keyboard(
                    [button("🔄 تلاش دوباره", action="notes", style="primary")],
                    [button("🏠 خانه", action="home")],
                ),
            )
        self._render_booklet_screen(chat_id, message_id, screen)

    def _booklet_courses_screen(self, catalog: dict) -> Screen:
        # Paid materials belong above the sessions of their own course. The exam
        # bundles left this list after their exams (10 and 12 Aban).
        return booklet_courses_screen(catalog)

    def _course_dentnote_entries(
        self, catalog: dict, course_key: str, content_kind: str = "dentnote",
    ) -> list[tuple[dict, int]]:
        """Find active, deliverable products from the canonical indexed media.

        One product may be indexed against many syllabus sessions. Deduplicate
        by offer reference, and never advertise an unbacked/unpublished file.
        """
        course = course_by_key(catalog, course_key)
        if course is None:
            return []
        tag = str(course.get("bookletTag") or "").strip()
        if not tag:
            return []
        term = int(catalog.get("term") or 7)
        valid_sessions = {
            int(session.get("sessionNumber") or 0)
            for session in course.get("sessions", [])
            if isinstance(session, dict) and 1 <= int(session.get("sessionNumber") or 0) <= 40
        }
        indexed_sessions = self.state.protected_media_session_counts_for_tag(
            course_tag=tag, term=term, content_kind=content_kind,
        )
        entries: dict[str, tuple[dict, int]] = {}
        for session_no in sorted(set(indexed_sessions) & valid_sessions):
            for source in self.state.protected_media_for_tag(
                course_tag=tag, term=term, session_no=session_no, content_kind=content_kind,
            ):
                asset = self.state.paid_file_asset_for_source(source)
                if asset is None:
                    continue
                for ref in self.state.paid_file_offer_refs(str(asset["assetRef"])):
                    if ref in entries:
                        continue
                    offer = self.state.payment_offer(ref)
                    if (
                        offer is not None
                        and str(dict(offer.get("fulfillment") or {}).get("kind") or "") == "paid_file"
                    ):
                        entries[ref] = (offer, session_no)
        return list(entries.values())

    def _course_dentnotes_screen(
        self, user_id: int, catalog: dict, course_key: str, content_kind: str = "dentnote",
    ) -> Screen:
        label = "مرور سریع" if content_kind == "fast_review" else "دنت‌نوت"
        icon = "⚡" if content_kind == "fast_review" else "📕"
        course = course_by_key(catalog, course_key)
        if course is None:
            return Screen(
                frame_error("این درس در طرح درس پیدا نشد."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )
        entries = self._course_dentnote_entries(catalog, course_key, content_kind)
        if not entries:
            return Screen(
                frame_error(f"{label} قابل خریدی برای این درس ثبت نشده است."),
                keyboard([button("↩️ جلسات درس", action=f"booklet-course:{course_key}")]),
            )
        if len(entries) == 1:
            return self._booklet_resource_screen(
                f"booklet-resource:{course_key}:{entries[0][1]}:{content_kind}",
                user_id, catalog,
            )
        account = self._account_snapshot(user_id)
        identity = identity_from_account(account)
        rows = [
            [button(
                str(offer.get("title") or label)[:38],
                action=f"payment-confirm:{offer['ref']}", style="primary",
            )]
            for offer, _session in entries
            if self.state.payment_offer_for_user(str(offer["ref"]), identity) is not None
        ]
        if not rows:
            return Screen(
                frame_error("برای این حساب محصول قابل خریدی پیدا نشد."),
                keyboard([button("↩️ جلسات درس", action=f"booklet-course:{course_key}")]),
            )
        rows.append([button("↩️ جلسات درس", action=f"booklet-course:{course_key}")])
        return Screen(
            f"<b>{icon} {label}‌های {html.escape(str(course.get('courseTitle') or 'درس'))}</b>\n\n"
            "برای خرید یا دریافت، فایل را انتخاب کن.",
            keyboard(*rows),
        )

    def _booklet_resources_screen(self, catalog: dict, course_key: str, session_no: int) -> Screen:
        course = course_by_key(catalog, course_key)
        if course is None:
            return booklet_resources_screen(
                catalog,
                course_key,
                session_no,
                content_counts={},
            )
        counts = self.state.protected_media_counts_for_tag(
            course_tag=str(course.get("bookletTag") or ""),
            term=int(catalog.get("term") or 7),
            session_no=int(session_no),
        )
        return booklet_resources_screen(
            catalog,
            course_key,
            session_no,
            content_counts=counts,
        )

    def _ai_bulk_context(
        self,
        user_id: int,
        catalog: dict,
        course_key: str,
        *,
        refresh_account: bool = False,
    ) -> dict:
        course = course_by_key(catalog, course_key)
        if course is None:
            return {
                "course": None,
                "term": int(catalog.get("term") or 7),
                "published": set(),
                "owned": set(),
                "eligible": set(),
                "identity": None,
                "account": {},
            }
        term = int(catalog.get("term") or 7)
        valid_sessions = {
            int(item.get("sessionNumber") or 0)
            for item in course.get("sessions", [])
            if isinstance(item, dict) and 1 <= int(item.get("sessionNumber") or 0) <= 40
        }
        published = set(
            self.state.protected_media_session_counts_for_tag(
                course_tag=str(course.get("bookletTag") or ""),
                term=term,
                content_kind=AI_BOOKLET_CONTENT_KIND,
            )
        ) & valid_sessions
        identity, account = self._cart_identity(user_id, refresh=refresh_account)
        owned = (
            self.state.ai_booklet_entitled_sessions(
                identity.subject_key,
                term=term,
                course_code=str(course.get("courseKey") or ""),
            )
            if identity is not None
            else set()
        ) & valid_sessions
        return {
            "course": course,
            "term": term,
            "published": published,
            "owned": owned,
            "eligible": published - owned,
            "identity": identity,
            "account": account,
        }

    def _course_regular_booklets(self, catalog: dict, course_key: str) -> list[dict]:
        return course_regular_booklets(self.state, catalog, course_key)

    def _send_regular_booklets_bulk(
        self, user_id: int, catalog: dict, course_key: str
    ) -> Screen:
        course = course_by_key(catalog, course_key)
        back = keyboard(
            [button("↩️ جلسات درس", action=f"booklet-course:{course_key}")],
            [button("🏠 خانه", action="home")],
        ) if course else keyboard([button("↩️ فهرست درس‌ها", action="notes")])
        if course is None:
            return Screen(frame_error("این درس در طرح درس پیدا نشد."), back)
        sources = self._course_regular_booklets(catalog, course_key)
        if not sources:
            return Screen(
                "<b>📓 دریافت یکجای جزوات عادی</b>\n\n"
                "<blockquote>هنوز جزوهٔ عادی معتبری برای این درس ثبت نشده است.</blockquote>",
                back,
            )
        # An old callback is no permission token: check fresh access here and
        # individually again in the dispatcher and at delivery time.
        if not self.booklet_access_allowed(user_id, sources[0]):
            allowed, blocked = self._booklet_access_screen(user_id)
            if not allowed and blocked is not None:
                return blocked
            return Screen(frame_error("دسترسی دریافت جزوات این درس تأیید نشد."), back)
        if self.media_dispatcher is None:
            return Screen(frame_error("ارسال فایل فعلاً ممکن نیست؛ چند دقیقه بعد دوباره امتحان کن."), back)
        statuses = self.media_dispatcher.enqueue_batch(
            user_id, [("booklet", int(source["id"])) for source in sources],
        )
        queued = sum(value == "queued" for value in statuses)
        duplicate = sum(value == "duplicate" for value in statuses)
        total = len(sources)
        if queued:
            line = (
                f"✅ <b>{to_persian_digits(queued)}</b> جزوهٔ عادی از "
                f"<b>{to_persian_digits(total)}</b> فایل در صف ارسال قرار گرفت."
            )
        elif duplicate == total:
            line = "⏳ همهٔ این جزوات هم‌اکنون در صف ارسال هستند."
        else:
            line = self._booklet_enqueue_message(statuses)
        if queued + duplicate < total:
            line += (
                "\n<blockquote>⚠️ برخی فایل‌ها به صف اضافه نشدند؛ "
                "پس از دریافت فایل‌های قبلی دوباره تلاش کن.</blockquote>"
            )
            back = keyboard(
                [button("🔄 تلاش دوباره", action=f"booklet-bulk:{course_key}")],
                [button("↩️ جلسات درس", action=f"booklet-course:{course_key}")],
                [button("🏠 خانه", action="home")],
            )
        else:
            line += "\n<blockquote>فایل‌ها به‌ترتیب جلسات ارسال می‌شوند.</blockquote>"
        return Screen(
            "<b><u>📓 دریافت یکجای جزوات عادی</u></b>\n\n"
            f"<b>{html.escape(str(course.get('courseTitle') or 'درس'))}</b>\n\n"
            + line,
            back,
        )

    def _booklet_sessions_screen(self, user_id: int, catalog: dict, course_key: str) -> Screen:
        context = self._ai_bulk_context(user_id, catalog, course_key)
        dentnotes = self._course_dentnote_entries(catalog, course_key)
        regular_sources = self._course_regular_booklets(catalog, course_key)
        regular_count = (
            len(regular_sources)
            if regular_sources and self._booklet_shown_as_open(user_id, regular_sources[0])
            else 0
        )
        dentnote_action = ""
        if len(dentnotes) == 1:
            dentnote_action = f"booklet-resource:{course_key}:{dentnotes[0][1]}:dentnote"
        elif dentnotes:
            dentnote_action = f"booklet-dentnotes:{course_key}"
        fast_reviews = self._course_dentnote_entries(catalog, course_key, "fast_review")
        fast_review_action = ""
        if len(fast_reviews) == 1:
            fast_review_action = f"booklet-resource:{course_key}:{fast_reviews[0][1]}:fast_review"
        elif fast_reviews:
            fast_review_action = f"booklet-fastreviews:{course_key}"
        return booklet_sessions_screen(
            catalog,
            course_key,
            ai_published_sessions=set(context["published"]),
            ai_owned_sessions=set(context["owned"]),
            dentnote_action=dentnote_action,
            fast_review_action=fast_review_action,
            regular_booklet_count=regular_count,
        )

    def _ai_bulk_selection_view(
        self,
        user_id: int,
        catalog: dict,
        course_key: str,
        *,
        selected: set[int],
        page: int,
    ) -> Screen:
        context = self._ai_bulk_context(user_id, catalog, course_key)
        return ai_booklet_bulk_selection_screen(
            catalog,
            course_key,
            published_sessions=set(context["published"]),
            owned_sessions=set(context["owned"]),
            selected_sessions=set(selected),
            page=page,
        )

    def _start_ai_bulk_selection(
        self,
        user_id: int,
        catalog: dict,
        course_key: str,
        *,
        selected: set[int] | None = None,
    ) -> Screen:
        context = self._ai_bulk_context(user_id, catalog, course_key)
        if context["course"] is None:
            return Screen(
                frame_error("این درس در طرح درس پیدا نشد."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )
        eligible = set(context["eligible"])
        chosen = set(selected or set()) & eligible
        self.state.start_dialog(
            user_id,
            "ai-booklet-bulk",
            "select",
            {
                "courseKey": course_key,
                "selected": sorted(chosen),
                "page": 0,
            },
        )
        return self._ai_bulk_selection_view(
            user_id,
            catalog,
            course_key,
            selected=chosen,
            page=0,
        )

    def _ai_bulk_checkout_screen(
        self,
        user_id: int,
        catalog: dict,
        course_key: str,
        session_numbers: set[int],
    ) -> Screen:
        context = self._ai_bulk_context(
            user_id,
            catalog,
            course_key,
            refresh_account=True,
        )
        course = context["course"]
        identity = context["identity"]
        account = dict(context["account"] or {})
        if course is None:
            return Screen(
                frame_error("این درس در طرح درس پیدا نشد."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )
        if identity is None:
            return self._unlinked_access_screen(user_id, account)

        selected = sorted(set(session_numbers) & set(context["eligible"]))
        if not selected:
            return Screen(
                frame_error("جزوه منتشرشده و قابل خریدی در این انتخاب باقی نمانده است."),
                self._booklet_sessions_screen(user_id, catalog, course_key).keyboard,
            )

        term = int(context["term"])
        course_code = str(course.get("courseKey") or "")
        course_tag = str(course.get("bookletTag") or "")
        descriptors = [
            {
                "kind": "ai_booklet",
                "offerRef": ai_booklet_offer_ref(term, course_code, session_no),
                "term": term,
                "courseCode": course_code,
                "courseTag": course_tag,
                "sessionNo": session_no,
            }
            for session_no in selected
        ]
        resolved = [
            self._cart_resolve_descriptor(
                user_id,
                descriptor,
                account=account,
                commerce_identity=identity,
                booklet_catalog=catalog,
            )
            for descriptor in descriptors
        ]
        invalid = [item for item in resolved if not item.get("available")]
        if invalid:
            reasons = [
                str(item.get("reason") or "یکی از جزوه‌ها دیگر قابل خرید نیست.")
                for item in invalid[:3]
            ]
            return Screen(
                frame_error("انتخاب به‌روز شد:\n" + "\n".join(f"• {reason}" for reason in reasons)),
                self._booklet_sessions_screen(user_id, catalog, course_key).keyboard,
            )

        checkout_items = [
            {
                key: value
                for key, value in item.items()
                if key not in {"available", "reason"}
            }
            for item in resolved
        ]
        request_id = cart_checkout_request_id(
            identity.subject_key,
            version=0,
            items=checkout_items,
            discount_code="",
        )
        try:
            result = self._create_commerce_checkout(
                user_id,
                identity=identity,
                checkout_items=checkout_items,
                request_id=request_id,
                discount={},
            )
        except SiteApiError as error:
            if error.code == "PAYMENT_PHONE_REQUIRED":
                return payment_phone_required_screen()
            return Screen(
                frame_error(str(error)),
                keyboard(
                    [button("☑️ تغییر انتخاب", action=f"ai-pick:{course_key}")],
                    [button("↩️ جلسات درس", action=f"booklet-course:{course_key}")],
                ),
            )
        except (TypeError, ValueError):
            logging.exception("booklet checkout could not be created")
            return Screen(
                frame_error(CHECKOUT_FAILED_TEXT),
                keyboard([button("↩️ جلسات درس", action=f"booklet-course:{course_key}")]),
            )

        self.state.clear_dialog(user_id)
        return self._payment_ready_screen(user_id, result)

    def _study_bundle_selection_screen(self, user_id: int, catalog: dict) -> Screen:
        context = self._ai_bulk_context(user_id, catalog, ENDO_COURSE_KEY)
        if not set(ENDO_SESSIONS).issubset(set(context["eligible"])):
            return Screen(
                frame_error("دو جزوهٔ موردنیاز این بسته هنوز قابل خرید نیستند."),
                keyboard([button("↩️ مبانی اندو ۲", action=f"booklet-course:{ENDO_COURSE_KEY}")]),
            )

        rows = [[button("🎁 دو جزوهٔ اندو · ۷۰٬۰۰۰ تومان",
                        action="study-pack:endo", style="success")]]
        pathology = course_by_key(catalog, PATHOLOGY_COURSE_KEY)
        dentnote_ready = False
        if pathology is not None:
            sources = self.state.protected_media_for_tag(
                course_tag=str(pathology.get("bookletTag") or ""),
                term=int(catalog.get("term") or 7),
                session_no=DENTNOTE_ANCHOR_SESSION,
                content_kind="dentnote",
            )
            identity = identity_from_account(context.get("account") or {})
            for source in sources:
                asset = self.state.paid_file_asset_for_source(source)
                if asset is None:
                    continue
                for ref in self.state.paid_file_offer_refs(str(asset["assetRef"])):
                    offer = self.state.payment_offer_for_user(ref, identity)
                    if (offer is not None
                        and str(dict(offer.get("fulfillment") or {}).get("kind") or "") == "paid_file"):
                        dentnote_ready = True
                        break
        if dentnote_ready:
            rows.append([button("⭐ هر سه فایل · ۹۰٬۰۰۰ تومان",
                                action="study-pack:complete", style="success")])
        rows.extend((
            [button("📘 داروها · ۳۹٬۰۰۰ تومان",
                    action=f"booklet-ai-buy:{ENDO_COURSE_KEY}:13")],
            [button("📗 اپکس‌لوکیتور · ۳۹٬۰۰۰ تومان",
                    action=f"booklet-ai-buy:{ENDO_COURSE_KEY}:9")],
        ))
        rows.append([button("↩️ مبانی اندو ۲", action=f"booklet-course:{ENDO_COURSE_KEY}")])
        return Screen(
            "<b><u>🎁 بسته‌های ویژهٔ امتحانات</u></b>\n\n"
            + _upcoming_exam_lines(datetime.now(tehran_timezone()).date())
            + "<b>بستهٔ اندو: ۷۰٬۰۰۰ تومان</b>\n"
            "دو جزوه به‌جای ۷۸٬۰۰۰ تومان.\n\n"
            + ("<b>بستهٔ کامل: ۹۰٬۰۰۰ تومان</b>\n"
               "دو جزوهٔ اندو و دنت‌نوت به‌جای ۱۱۷٬۰۰۰ تومان.\n\n"
               if dentnote_ready else
               "<blockquote>دنت‌نوت هنوز برای خرید بستهٔ کامل فعال نیست.</blockquote>\n\n")
            + "خرید هر جزوه به‌صورت جداگانه نیز امکان‌پذیر است.",
            keyboard(*rows),
        )

    def _study_bundle_checkout_screen(self, name: str, user_id: int, catalog: dict) -> Screen:
        key = name.removeprefix("study-pack:")
        bundle = BUNDLES.get(key)
        if bundle is None or self.site_api is None or self.platform != "telegram":
            return Screen(frame_error("این بستهٔ خرید معتبر یا در دسترس نیست."),
                          keyboard([button("🏠 خانه", action="home")]))
        identity, account = self._cart_identity(user_id, refresh=True)
        if identity is None:
            return self._unlinked_access_screen(user_id, account)
        endo_course = course_by_key(catalog, ENDO_COURSE_KEY)
        if endo_course is None or any(
            session_by_number(endo_course, session) is None for session in ENDO_SESSIONS
        ):
            return Screen(frame_error("طرح درس اندو برای این خرید معتبر نیست."),
                          keyboard([button("↩️ جزوات", action="notes")]))

        term = int(catalog.get("term") or 7)
        course_tag = str(endo_course.get("bookletTag") or "")
        descriptors = [
            {
                "kind": "ai_booklet",
                "offerRef": ai_booklet_offer_ref(term, ENDO_COURSE_KEY, session),
                "term": term, "courseCode": ENDO_COURSE_KEY,
                "courseTag": course_tag, "sessionNo": session,
            }
            for session in ENDO_SESSIONS
        ]
        if bundle.product_count == 3:
            pathology = course_by_key(catalog, PATHOLOGY_COURSE_KEY)
            if pathology is None or session_by_number(pathology, DENTNOTE_ANCHOR_SESSION) is None:
                return Screen(frame_error("طرح درس پاتولوژی برای این خرید معتبر نیست."),
                              keyboard([button("↩️ جزوات", action="notes")]))
            candidates = self.state.protected_media_for_tag(
                course_tag=str(pathology.get("bookletTag") or ""),
                term=term,
                session_no=DENTNOTE_ANCHOR_SESSION,
                content_kind="dentnote",
            )
            matched_offers = {}
            for source in candidates:
                asset = self.state.paid_file_asset_for_source(source)
                if asset is None:
                    continue
                for ref in self.state.paid_file_offer_refs(str(asset["assetRef"])):
                    offer = self.state.payment_offer_for_user(ref, identity_from_account(account))
                    if offer is not None:
                        matched_offers[ref] = offer
            if len(matched_offers) != 1:
                return Screen(
                    frame_error("فایل دنت‌نوت یا محصول فروش آن هنوز به‌صورت یکتا آماده نیست؛ خرید بسته متوقف شد."),
                    keyboard([button("↩️ جزوات", action="notes")]),
                )
            offer_ref, offer = next(iter(matched_offers.items()))
            blocked = self._paid_file_purchase_blocker(user_id, offer)
            if blocked is not None:
                return blocked
            descriptors.append({"kind": "offer", "offerRef": offer_ref})

        resolved = [
            self._cart_resolve_descriptor(
                user_id, descriptor, account=account,
                commerce_identity=identity, booklet_catalog=catalog,
            )
            for descriptor in descriptors
        ]
        if len(resolved) != bundle.product_count or any(
            not item.get("available") for item in resolved
        ):
            return Screen(
                frame_error("حداقل یکی از فایل‌ها منتشر نشده یا قبلاً برای حساب شما خریداری شده است؛ "
                            "لطفاً خریدهای قبلی و موجودی را بررسی کنید."),
                keyboard([button("↩️ جزوات", action="notes")]),
            )
        subtotal = sum(int(item.get("amountRials") or 0) for item in resolved)
        if subtotal != bundle.product_count * AI_BOOKLET_PRICE_RIALS:
            return Screen(
                frame_error("قیمت یکی از محصولات تغییر کرده است؛ خرید بسته تا بازبینی متوقف شد."),
                keyboard([button("↩️ جزوات", action="notes")]),
            )
        checkout_items = [
            {k: v for k, v in item.items() if k not in {"available", "reason"}}
            for item in resolved
        ]
        discount_amount = subtotal - bundle.total_rials
        discount = {
            "code": bundle.discount_code,
            "kind": "fixed",
            "amount": discount_amount,
            "minSubtotalRials": subtotal,
            "maxUses": 0,
        }
        request_id = cart_checkout_request_id(
            identity.subject_key, version=0,
            items=checkout_items, discount_code=bundle.discount_code,
        )
        try:
            result = self._create_commerce_checkout(
                user_id, identity=identity, checkout_items=checkout_items,
                request_id=request_id, discount=discount,
            )
        except SiteApiError as error:
            if error.code == "PAYMENT_PHONE_REQUIRED":
                return payment_phone_required_screen()
            return Screen(frame_error(str(error)), keyboard([button("↩️ جزوات", action="notes")]))
        if int(result.get("amountRials") or 0) != bundle.total_rials:
            # Order must not be displayed as a successful correctly-priced
            # checkout unless the canonical site returned the exact campaign sum.
            return Screen(frame_error("مبلغ محاسبه‌شده درگاه با قیمت بسته مطابقت ندارد."),
                          keyboard([button("🏠 خانه", action="home")]))
        return self._payment_ready_screen(user_id, result)

    def _booklet_screen_for_action(self, name: str, user_id: int, catalog: dict) -> Screen:
        if name == "study-packs":
            return self._study_bundle_selection_screen(user_id, catalog)
        if name.startswith("study-pack:"):
            return self._study_bundle_checkout_screen(name, user_id, catalog)
        if name == "notes":
            self.state.touch_user(user_id, "notes")
            return self._booklet_courses_screen(catalog)

        if name.startswith("booklet-dentnotes:"):
            course_key = name.removeprefix("booklet-dentnotes:")
            return self._course_dentnotes_screen(user_id, catalog, course_key)

        if name.startswith("booklet-fastreviews:"):
            course_key = name.removeprefix("booklet-fastreviews:")
            return self._course_dentnotes_screen(user_id, catalog, course_key, "fast_review")

        if name.startswith("booklet-bulk:"):
            course_key = name.removeprefix("booklet-bulk:")
            return self._send_regular_booklets_bulk(user_id, catalog, course_key)

        if name.startswith("booklet-course:"):
            course_key = name.removeprefix("booklet-course:")
            if course_by_key(catalog, course_key) is None:
                return Screen(
                    frame_error("این درس دیگر در طرح درس وجود ندارد."),
                    keyboard(
                        [button("↩️ فهرست درس‌ها", action="notes")],
                        [button("🏠 خانه", action="home")],
                    ),
                )
            dialog = self.state.dialog(user_id)
            if dialog and str(dialog.get("kind") or "") == "ai-booklet-bulk":
                self.state.clear_dialog(user_id)
            return self._booklet_sessions_screen(user_id, catalog, course_key)

        if name.startswith("ai-all:"):
            course_key = name.removeprefix("ai-all:")
            context = self._ai_bulk_context(user_id, catalog, course_key, refresh_account=True)
            if context["course"] is None:
                return Screen(
                    frame_error("این درس در طرح درس پیدا نشد."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            # The price is shown before an order is made, with one button to pay it.
            return self._start_ai_bulk_selection(
                user_id, catalog, course_key, selected=set(context["eligible"])
            )

        if name.startswith("ai-pick:"):
            course_key = name.removeprefix("ai-pick:")
            return self._start_ai_bulk_selection(user_id, catalog, course_key)

        if name.startswith("ai-more:"):
            parts = name.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                return Screen(
                    frame_error("مسیر انتخاب چند جلسه معتبر نیست."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            return self._start_ai_bulk_selection(
                user_id,
                catalog,
                parts[1],
                selected={int(parts[2])},
            )

        if (
            name.startswith("ai-toggle:")
            or name.startswith("ai-page:")
            or name in {"ai-select-all", "ai-select-none", "ai-checkout"}
        ):
            dialog = self.state.dialog(user_id)
            if not dialog or str(dialog.get("kind") or "") != "ai-booklet-bulk":
                return Screen(
                    frame_error("جلسهٔ انتخاب چندتایی منقضی شده است."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            payload = dict(dialog.get("payload") or {})
            course_key = str(payload.get("courseKey") or "")
            selected = {
                int(value)
                for value in payload.get("selected", [])
                if str(value).isdigit() and 1 <= int(value) <= 40
            }
            page = max(0, int(payload.get("page") or 0))
            context = self._ai_bulk_context(user_id, catalog, course_key)
            eligible = set(context["eligible"])
            selected &= eligible

            if name.startswith("ai-toggle:"):
                raw = name.removeprefix("ai-toggle:")
                if not raw.isdigit() or int(raw) not in eligible:
                    return self._ai_bulk_selection_view(
                        user_id, catalog, course_key, selected=selected, page=page
                    )
                session_no = int(raw)
                if session_no in selected:
                    selected.remove(session_no)
                else:
                    selected.add(session_no)
            elif name.startswith("ai-page:"):
                raw = name.removeprefix("ai-page:")
                page = max(0, int(raw)) if raw.isdigit() else page
            elif name == "ai-select-all":
                selected = set(eligible)
            elif name == "ai-select-none":
                selected = set()
            elif name == "ai-checkout":
                return self._ai_bulk_checkout_screen(
                    user_id,
                    catalog,
                    course_key,
                    selected,
                )

            payload["selected"] = sorted(selected)
            payload["page"] = page
            self.state.update_dialog(user_id, step="select", payload=payload)
            return self._ai_bulk_selection_view(
                user_id,
                catalog,
                course_key,
                selected=selected,
                page=page,
            )

        if name.startswith("booklet-session:"):
            parts = name.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                return Screen(
                    frame_error("شناسهٔ جلسه معتبر نیست."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            course_key = parts[1]
            session_no = int(parts[2])
            course = course_by_key(catalog, course_key)
            if course is None or session_by_number(course, session_no) is None:
                return Screen(
                    frame_error("این جلسه در طرح درس پیدا نشد."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            return self._booklet_resources_screen(catalog, course_key, session_no)

        if name.startswith("booklet-ai-buy:"):
            return self._buy_ai_booklet_screen(name, user_id, catalog)

        if name.startswith("booklet-ai-get:"):
            parts = name.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                return Screen(
                    frame_error("مسیر دریافت جزوه هوش مصنوعی معتبر نیست."),
                    keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
                )
            return self._booklet_resource_screen(
                f"booklet-resource:{parts[1]}:{int(parts[2])}:{AI_BOOKLET_CONTENT_KIND}",
                user_id,
                catalog,
            )

        return self._booklet_resource_screen(name, user_id, catalog)

    def _buy_ai_booklet_screen(self, name: str, user_id: int, catalog: dict) -> Screen:
        parts = name.split(":")
        if len(parts) != 3 or not parts[2].isdigit() or self.site_api is None:
            return Screen(
                frame_error("مسیر خرید جزوه هوش مصنوعی معتبر نیست."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )
        course_key = parts[1]
        session_no = int(parts[2])
        course = course_by_key(catalog, course_key)
        session = session_by_number(course or {}, session_no) if course is not None else None
        if course is None or session is None:
            return Screen(
                frame_error("این جلسه در طرح درس پیدا نشد."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )

        term = int(catalog.get("term") or 7)
        course_code = str(course.get("courseKey") or "").strip()
        course_tag = str(course.get("bookletTag") or "").strip()
        sources = self.state.protected_media_for_tag(
            course_tag=course_tag,
            term=term,
            session_no=session_no,
            content_kind=AI_BOOKLET_CONTENT_KIND,
        )
        if not sources:
            base_screen = self._booklet_resources_screen(catalog, course_key, session_no)
            return Screen(
                "🤖 جزوه هوش مصنوعی این جلسه هنوز منتشر نشده است.\n\n" + base_screen.text,
                base_screen.keyboard,
            )

        offline: SiteApiError | None = None
        try:
            account = self._account_snapshot(user_id, refresh=True)
        except SiteApiError as error:
            # Already bought: deliver it. A new purchase stops below.
            offline = error
            account = self._account_snapshot(user_id)
        identity = subscription_identity_from_account(account)
        if identity is None:
            return self._unlinked_access_screen(user_id, account)

        if self.state.has_ai_booklet_access(
            identity.subject_key,
            term=term,
            course_code=course_code,
            session_no=session_no,
        ):
            return self._booklet_resource_screen(
                f"booklet-resource:{course_key}:{session_no}:{AI_BOOKLET_CONTENT_KIND}",
                user_id,
                catalog,
            )

        if offline is not None:
            raise offline
        offer_ref = ai_booklet_offer_ref(term, course_code, session_no)
        request_id = ai_booklet_request_id(
            platform=self.platform,
            platform_user_id=user_id,
            subject_key=identity.subject_key,
            term=term,
            course_code=course_code,
            session_no=session_no,
        )
        self.state.begin_ai_booklet_checkout(
            request_id=request_id,
            platform=self.platform,
            platform_user_id=user_id,
            subject_key=identity.subject_key,
            student_number=identity.student_number,
            display_name=identity.display_name,
            term=term,
            course_code=course_code,
            course_tag=course_tag,
            session_no=session_no,
            amount_rials=AI_BOOKLET_PRICE_RIALS,
            offer_ref=offer_ref,
            offer_version=1,
        )
        result = self.site_api.create_bot_payment(
            user_id,
            offer_ref=offer_ref,
            title=f"جزوه هوش مصنوعی {str(course.get('courseTitle') or 'درس')} · جلسه {to_persian_digits(session_no)}",
            description=f"{str(session.get('title') or 'جلسه')} · دسترسی مستقل به جزوه هوش مصنوعی همین جلسه",
            amount_rials=AI_BOOKLET_PRICE_RIALS,
            request_id=request_id,
            product_version=1,
            available_from="",
            expires_at="",
            capacity=0,
            max_per_user=1,
            fulfillment={"text": "پس از تأیید درگاه، جزوه هوش مصنوعی همین جلسه در ربات فعال می‌شود."},
        )
        self.state.bind_ai_booklet_order(request_id, str(result.get("orderToken") or ""))
        return self._payment_ready_screen(user_id, result)

    def _booklet_resource_screen(self, name: str, user_id: int, catalog: dict) -> Screen:
        parts = name.split(":")
        if len(parts) != 4 or not parts[2].isdigit() or parts[3] not in RESOURCE_LABELS:
            return Screen(
                frame_error("مسیر دریافت فایل معتبر نیست."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )

        course_key = parts[1]
        session_no = int(parts[2])
        content_kind = parts[3]
        course = course_by_key(catalog, course_key)
        session = session_by_number(course or {}, session_no) if course is not None else None
        if course is None or session is None:
            return Screen(
                frame_error("این جلسه در طرح درس پیدا نشد."),
                keyboard([button("↩️ فهرست درس‌ها", action="notes")]),
            )

        if content_kind in {"dentnote", "flashcard", "fast_review"}:
            # A catalog entry never grants the ordinary subscription-accessible
            # path. Paid files use the existing canonical checkout.
            base_screen = self._booklet_resources_screen(catalog, course_key, session_no)
            label = RESOURCE_LABELS[content_kind]
            sources = self.state.protected_media_for_tag(
                course_tag=str(course.get("bookletTag") or ""),
                term=int(catalog.get("term") or 7),
                session_no=session_no,
                content_kind=content_kind,
            )
            account = self._account_snapshot(user_id) if self.site_api is not None else {}
            identity = identity_from_account(account)
            linked: dict[str, tuple[dict, dict]] = {}
            for source in sources:
                asset = self.state.paid_file_asset_for_source(source)
                if not asset:
                    continue
                for ref in self.state.paid_file_offer_refs(str(asset["assetRef"])):
                    offer = self.state.payment_offer_for_user(ref, identity)
                    if offer is not None and str(dict(offer.get("fulfillment") or {}).get("kind") or "") == "paid_file":
                        linked[ref] = (offer, asset)
            if len(linked) == 1:
                offer, asset = next(iter(linked.values()))
                if self.site_api is None:
                    return Screen(frame_error("درگاه پرداخت در دسترس نیست."), base_screen.keyboard)
                states = self._payment_product_states(user_id, [offer])
                return payment_confirm_screen(
                    offer, state=dict(states.get(str(offer.get("ref") or "")) or {})
                )
            if linked:
                rows = [
                    [button(str(offer.get("title") or label)[:36],
                            action=f"payment-confirm:{ref}", style="primary")]
                    for ref, (offer, _asset) in linked.items()
                ]
                rows.append([button("↩️ محتوای جلسه", action=f"booklet-session:{course_key}:{session_no}")])
                return Screen(
                    f"<b>{label}</b>\n\n"
                    "فایلی را که می‌خواهی انتخاب کن.",
                    keyboard(*rows),
                )
            return Screen(
                f"<b>{label}</b>\n\n"
                + ("این فایل آماده است، ولی فروشش هنوز شروع نشده."
                   if sources else "برای این جلسه هنوز چنین فایلی منتشر نشده است."),
                base_screen.keyboard,
            )

        if content_kind == AI_BOOKLET_CONTENT_KIND:
            base_screen = self._booklet_resources_screen(catalog, course_key, session_no)
            ai_sources = self.state.protected_media_for_tag(
                course_tag=str(course.get("bookletTag") or ""),
                term=int(catalog.get("term") or 7),
                session_no=session_no,
                content_kind=AI_BOOKLET_CONTENT_KIND,
            )
            if not ai_sources:
                return Screen(
                    "🤖 جزوه هوش مصنوعی این جلسه هنوز منتشر نشده است.\n\n" + base_screen.text,
                    base_screen.keyboard,
                )
            if self.site_api is None:
                return Screen(
                    frame_error("بررسی دسترسی جزوه هوش مصنوعی فعلاً در دسترس نیست."),
                    base_screen.keyboard,
                )
            account = self._account_snapshot(user_id)
            identity = subscription_identity_from_account(account)
            if identity is None:
                return self._unlinked_access_screen(user_id, account)
            if not self.state.has_ai_booklet_access(
                identity.subject_key,
                term=int(catalog.get("term") or 7),
                course_code=str(course.get("courseKey") or ""),
                session_no=session_no,
            ):
                return ai_booklet_purchase_screen(catalog, course_key, session_no)

        base_screen = self._booklet_resources_screen(catalog, course_key, session_no)
        sources = self.state.protected_media_for_tag(
            course_tag=str(course.get("bookletTag") or ""),
            term=7,
            session_no=session_no,
            content_kind=content_kind,
        )
        if not sources:
            message_text = "این فایل هنوز برای این جلسه منتشر نشده است."
        elif self.media_dispatcher is None:
            message_text = "ارسال فایل فعلاً ممکن نیست؛ چند دقیقه بعد دوباره امتحان کن."
        else:
            statuses = [self.media_dispatcher.enqueue(user_id, int(source["id"])) for source in sources]
            message_text = self._booklet_enqueue_message(statuses)
        return Screen(f"{message_text}\n\n{base_screen.text}", base_screen.keyboard)

    @staticmethod
    def _booklet_enqueue_message(statuses: list[str]) -> str:
        if statuses and all(status == "unavailable" for status in statuses):
            return "⚠️ ارتباط با سایت قطع است و دسترسی‌ات بررسی نشد؛ چند دقیقه بعد دوباره بزن."
        if all(status == "full" for status in statuses):
            return "صف ارسال پر است؛ کمی بعد دوباره تلاش کن."
        if all(status in {"rate-limited", "cooldown"} for status in statuses):
            return "⏳ درخواست‌ها خیلی سریع تکرار شدند؛ کمی بعد دوباره امتحان کن."
        if all(status in {"denied", "missing"} for status in statuses):
            return "⚠️ این فایل برای حسابت باز نیست؛ وضعیت اشتراک یا خریدت را ببین."
        if all(status == "duplicate" for status in statuses):
            return "همین فایل هم‌اکنون در صف ارسال توست."
        queued = sum(status == "queued" for status in statuses)
        if queued:
            return (
                f"✅ {to_persian_digits(queued)} فایل در صف ارسال است و "
                "تا چند لحظهٔ دیگر می‌رسد."
            )
        if any(status == "duplicate" for status in statuses):
            return "همین فایل هم‌اکنون در صف ارسال توست."
        if any(status in {"rate-limited", "cooldown"} for status in statuses):
            return "⏳ درخواست‌ها خیلی سریع تکرار شدند؛ کمی بعد دوباره امتحان کن."
        return "⚠️ فایل قابل ارسال پیدا نشد."
