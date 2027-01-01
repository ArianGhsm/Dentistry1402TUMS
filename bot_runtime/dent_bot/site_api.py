from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import queue
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import threading


# Written every few seconds on the server that runs the bot: how the website can
# be reached now. "direct", a local tunnel port, or "closed" (nothing answers).
SITE_PATH_FILE = os.getenv("DENT_BOT_SITE_PATH_FILE", "").strip() or "/run/dentbot-site-path"
SITE_PATH_MAX_AGE = 120.0


def current_site_path(path: str | None = None) -> str:
    """Missing, old or odd information means the normal direct way."""
    path = SITE_PATH_FILE if path is None else path
    try:
        if time.time() - os.stat(path).st_mtime > SITE_PATH_MAX_AGE:
            return "direct"
        with open(path, encoding="ascii") as handle:
            value = handle.read(16).strip()
    except (OSError, ValueError):
        return "direct"
    if value == "closed" or (value.isdigit() and 1024 <= int(value) <= 65535):
        return value
    return "direct"


class _SitePathConnection(http.client.HTTPSConnection):
    """The same verified HTTPS connection, carried by the path that works now."""

    def connect(self) -> None:
        self.site_path = current_site_path()
        if self.site_path == "closed":
            raise ConnectionRefusedError("no path to the website now")
        if self.site_path == "direct":
            super().connect()
            return
        raw = socket.create_connection(("127.0.0.1", int(self.site_path)), self.timeout)
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            # The certificate is checked against the website's own name.
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class _OutcomeUnknown(Exception):
    """The request may have reached the site; the caller must not resend it."""


class _KeepAlivePool:
    """Small pool of persistent HTTPS connections to the site API.

    Safety rule for payments: an identical signed request (same nonce) is
    resent at most once, and only when a *reused* idle connection failed
    before any response byte arrived. The site remembers every nonce before
    it runs the action and answers a replay with HTTP 409, so a resend can
    never execute an action twice. Timeouts are never retried.
    """

    # The site keeps idle connections for 75 seconds. Background polling runs
    # every 30 seconds or less, so a shared pool always holds a warm one and a
    # tap does not pay for a new TLS handshake to Iran.
    IDLE_SECONDS = 60.0
    RESET_ERRORS = (
        http.client.RemoteDisconnected,
        http.client.CannotSendRequest,
        http.client.BadStatusLine,
        BrokenPipeError,
        ConnectionResetError,
        ConnectionAbortedError,
        ssl.SSLEOFError,
        ssl.SSLZeroReturnError,
    )

    def __init__(self, url: str, *, size: int = 8, connection_factory=None) -> None:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise ValueError("Keep-alive site API needs an https URL")
        self.host = parts.hostname
        self.port = parts.port or 443
        self.path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        self._factory = connection_factory or self._new_connection
        self._idle: queue.LifoQueue = queue.LifoQueue(maxsize=max(1, size))
        self._context = ssl.create_default_context()

    def _new_connection(self, timeout: float):
        return _SitePathConnection(self.host, self.port, timeout=timeout, context=self._context)

    def _acquire(self, timeout: float):
        while True:
            try:
                connection, last_used = self._idle.get_nowait()
            except queue.Empty:
                return self._factory(timeout), False
            moved = getattr(connection, "site_path", None)
            if time.monotonic() - last_used > self.IDLE_SECONDS or (
                moved is not None and moved != current_site_path()
            ):
                self._discard(connection)
                continue
            if getattr(connection, "sock", None) is not None:
                try:
                    connection.sock.settimeout(timeout)
                except OSError:
                    self._discard(connection)
                    continue
            connection.timeout = timeout
            return connection, True

    def _release(self, connection) -> None:
        try:
            self._idle.put_nowait((connection, time.monotonic()))
        except queue.Full:
            self._discard(connection)

    @staticmethod
    def _discard(connection) -> None:
        try:
            connection.close()
        except Exception:
            pass

    def _once(self, connection, body: bytes, headers: dict[str, str]) -> tuple[int, bytes, bool]:
        connection.request("POST", self.path, body=body, headers=headers)
        response = connection.getresponse()
        raw = response.read(256 * 1024)
        complete = response.isclosed() or response.read(1) == b""
        reusable = complete and not response.will_close
        return int(response.status), raw, reusable

    def post(self, body: bytes, headers: dict[str, str], *, timeout: float) -> tuple[int, bytes]:
        headers = {**headers, "Connection": "keep-alive"}
        connection, reused = self._acquire(timeout)
        try:
            status, raw, reusable = self._once(connection, body, headers)
        except self.RESET_ERRORS as error:
            self._discard(connection)
            if not reused:
                raise _OutcomeUnknown() from error
            # A stale idle socket: resend the identical signed bytes once.
            connection = self._factory(timeout)
            try:
                status, raw, reusable = self._once(connection, body, headers)
            except BaseException as retry_error:
                self._discard(connection)
                raise _OutcomeUnknown() from retry_error
            if status == 409:
                self._discard(connection)
                raise _OutcomeUnknown()
        except BaseException:
            self._discard(connection)
            raise
        if reusable:
            self._release(connection)
        else:
            self._discard(connection)
        return status, raw

    def close(self) -> None:
        while True:
            try:
                connection, _ = self._idle.get_nowait()
            except queue.Empty:
                return
            self._discard(connection)


def _keepalive_enabled_from_env() -> bool:
    return os.getenv("DENT_BOT_SITE_KEEPALIVE", "").strip() == "1"


def test_mode_enabled() -> bool:
    """DENT_BOT_TEST_MODE=1: a rehearsal bot that must never change the site."""
    return os.getenv("DENT_BOT_TEST_MODE", "").strip() == "1"


# Actions that only read site data. In test mode every other action is refused
# before any network call, so a rehearsal bot cannot create payments, claim or
# acknowledge notification/payment queues, or change any account.
TEST_MODE_READ_ONLY_ACTIONS = frozenset({
    "account", "grades", "notifications", "notificationDetail", "notificationAudience",
    "navidStatus", "paymentStatus", "identityMappings", "identityAuthV2Status",
    "onboardingCatalogV1", "onboardingStatusV1", "examHubV1", "examOwnerHubV1",
    "classopsBookletCatalog", "classopsCapabilities", "classopsList", "classopsGet",
    "classopsTomorrowSummary", "classopsWeeklyDigest", "classopsOwnerPreview",
    "classopsUpcomingMonth", "classopsTimelineV3", "classopsNotificationStatusV3",
    "classopsAckStatusV2", "classopsRuntimeStatus", "academicTerm7Self",
    "academicTerm7BookletFreeRoster", "academicTerm7TheoryTomorrow", "academicTerm7FinalExams",
    "academicTerm7Roster", "academicTerm7BookletRoster",
    "paymentProductStatesV2", "paymentDirectoryV2", "paymentOwnerDashboardV2",
    "paymentProductReportV2", "paymentTransactionsV2", "paymentTransactionV2",
    "siteExamPurchasesV1",
    "profileEditRequestsV1", "studentAssistantSummaryV1",
    "hamiadDashboardV1", "hamiadCourseV1", "hamiadAssignmentV1",
})


# For these the site itself visits the university's website, page by page.
# They get their own time limit, and a slow answer never counts as "the site is
# down" for the other buttons.
UNIVERSITY_TIMEOUTS = {
    "hamiadLoginCompleteV1": 150.0,
    "hamiadLoginStartV1": 75.0,
    "hamiadDashboardV1": 120.0,
    "hamiadCourseV1": 60.0,
    "hamiadAssignmentV1": 60.0,
}


class SiteApiError(RuntimeError):
    def __init__(self, message: str, *, code: str = "SITE_API_ERROR", status: int = 0) -> None:
        super().__init__(message[:240])
        self.code = code
        self.status = status


class SiteApiClient:
    def __init__(
        self,
        url: str,
        secret: bytes,
        *,
        platform: str,
        timeout: float = 12.0,
        relay_secret: str = "",
        keep_alive: bool | None = None,
        connection_factory=None,
        read_only: bool | None = None,
        share_connections_with: "SiteApiClient | None" = None,
    ) -> None:
        self.url = url
        self.secret = secret
        self.platform = platform
        self.timeout = timeout
        self.relay_secret = relay_secret
        self._health_lock = threading.Lock()
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0
        self.read_only = test_mode_enabled() if read_only is None else bool(read_only)
        if keep_alive is None:
            keep_alive = _keepalive_enabled_from_env()
        if share_connections_with is not None:
            # Separate circuit breakers, one set of warm connections.
            self._pool = share_connections_with._pool
        else:
            self._pool = (
                _KeepAlivePool(url, connection_factory=connection_factory)
                if keep_alive and url.startswith("https://") else None
            )

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()

    def site_down(self) -> bool:
        """True while a request would fail at once: say so before a purchase starts."""
        with self._health_lock:
            if time.monotonic() < self._circuit_open_until:
                return True
        return self._pool is not None and current_site_path() == "closed"

    def _record_transport_failure(self) -> None:
        with self._health_lock:
            self._consecutive_failures += 1
            if self._consecutive_failures >= 3:
                self._circuit_open_until = time.monotonic() + 20.0

    def request(self, action: str, platform_user_id: int, **fields) -> dict:
        if self.read_only and action not in TEST_MODE_READ_ONLY_ACTIONS:
            raise SiteApiError("در ربات آزمایشی این کار غیرفعال است.", code="TEST_MODE_READ_ONLY")
        with self._health_lock:
            if time.monotonic() < self._circuit_open_until:
                raise SiteApiError("ارتباط سایت موقتاً در حال بازیابی است؛ چند لحظه دیگر دوباره تلاش کن.", code="SITE_CIRCUIT_OPEN")
        payload = {"action": action, "platform": self.platform, "platformUserId": str(platform_user_id), **fields}
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        status, raw = self._post_signed(action, body)
        if status in {502, 503, 504} and action in TEST_MODE_READ_ONLY_ACTIONS and not raw.lstrip().startswith(b"{"):
            # The web server answered while PHP was reloading (a few times a
            # day). Reading again is always safe; writes are never repeated.
            time.sleep(0.4)
            status, raw = self._post_signed(action, body)
        try:
            decoded = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as error:
            raise SiteApiError("پاسخ سایت معتبر نبود.", code="INVALID_SITE_RESPONSE", status=status) from error
        if status >= 400 or not isinstance(decoded, dict) or decoded.get("success") is not True:
            message = str(decoded.get("error") or "درخواست سایت انجام نشد.") if isinstance(decoded, dict) else "درخواست سایت انجام نشد."
            code = str(decoded.get("code") or "SITE_API_ERROR") if isinstance(decoded, dict) else "SITE_API_ERROR"
            raise SiteApiError(message, code=code, status=status)
        with self._health_lock:
            self._consecutive_failures = 0
            self._circuit_open_until = 0.0
        return decoded

    def _post_signed(self, action: str, body: bytes) -> tuple[int, bytes]:
        timestamp = str(int(time.time()))
        nonce = secrets.token_urlsafe(24)
        canonical = f"{timestamp}\n{nonce}\n{hashlib.sha256(body).hexdigest()}".encode("ascii")
        signature = hmac.new(self.secret, canonical, hashlib.sha256).hexdigest()
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "X-Dent-Timestamp": timestamp,
            "X-Dent-Nonce": nonce,
            "X-Dent-Signature": signature,
        }
        if self.relay_secret:
            headers["Authorization"] = f"Bearer {self.relay_secret}"
        request = urllib.request.Request(
            self.url,
            data=body,
            method="POST",
            headers=headers,
        )
        request_timeout = UNIVERSITY_TIMEOUTS.get(action, self.timeout)
        counts = action not in UNIVERSITY_TIMEOUTS
        if self._pool is not None:
            try:
                status, raw = self._pool.post(body, headers, timeout=request_timeout)
            except _OutcomeUnknown as error:
                if counts:
                    self._record_transport_failure()
                raise SiteApiError(
                    "ارتباط با سایت قطع شد؛ نتیجهٔ درخواست نامشخص است. چند لحظه بعد وضعیت را دوباره ببین.",
                    code="SITE_OUTCOME_UNKNOWN",
                ) from error
            except (TimeoutError, socket.timeout, OSError, http.client.HTTPException) as error:
                if counts:
                    self._record_transport_failure()
                raise SiteApiError("ارتباط امن با سایت برقرار نشد.", code="SITE_UNAVAILABLE") from error
        else:
            try:
                with urllib.request.urlopen(request, timeout=request_timeout) as response:
                    raw = response.read(256 * 1024)
                    status = int(response.status)
            except urllib.error.HTTPError as error:
                raw = error.read(64 * 1024)
                status = int(error.code)
            except (urllib.error.URLError, TimeoutError, OSError) as error:
                if counts:
                    self._record_transport_failure()
                raise SiteApiError("ارتباط امن با سایت برقرار نشد.", code="SITE_UNAVAILABLE") from error
        return status, raw

    def account(self, user_id: int) -> dict:
        return self.request("account", user_id)

    def booklet_free_roster(self, owner_id: int) -> dict:
        return self.request("academicTerm7BookletFreeRoster", owner_id)

    def start_link(self, user_id: int, *, platform_profile: dict | None = None) -> dict:
        return self.request(
            "startLink",
            user_id,
            authVersion="bot-canonical-auth-v1",
            telegramProfile=dict(platform_profile or {}),
        )

    def onboarding_catalog(self, user_id: int) -> dict:
        return self.request("onboardingCatalogV1", user_id, contractVersion="bot-onboarding-v1")

    def onboarding_status(self, user_id: int) -> dict:
        return self.request("onboardingStatusV1", user_id, contractVersion="bot-onboarding-v1")

    def request_onboarding_otp(
        self, user_id: int, *, profile: dict, phone_number: str, contact_verified: bool = False,
    ) -> dict:
        """Send the SMS code, or finish at once for a verified foreign number.

        ``contact_verified`` means the messenger itself confirmed that the
        contact belongs to the sender. The site then answers ``complete`` for a
        non-Iranian number, which cannot receive the SMS.
        """
        return self.request(
            "requestOnboardingOtpV1",
            user_id,
            contractVersion="bot-onboarding-v1",
            profile=profile,
            phoneNumber=phone_number,
            contactVerified=bool(contact_verified),
        )

    def resend_onboarding_otp(self, user_id: int, *, challenge_ref: str) -> dict:
        return self.request(
            "resendOnboardingOtpV1",
            user_id,
            contractVersion="bot-onboarding-v1",
            challengeRef=challenge_ref,
        )

    def verify_onboarding_otp(self, user_id: int, *, challenge_ref: str, code: str) -> dict:
        return self.request(
            "verifyOnboardingOtpV1",
            user_id,
            contractVersion="bot-onboarding-v1",
            challengeRef=challenge_ref,
            code=code,
        )

    def start_class_auth_otp(
        self,
        user_id: int,
        *,
        student_number: str,
        platform_profile: dict | None = None,
    ) -> dict:
        return self.request(
            "classAuthOtpStartV1", user_id,
            contractVersion="bot-onboarding-v1", studentNumber=student_number,
            telegramProfile=dict(platform_profile or {}),
        )

    def verify_class_auth_otp(self, user_id: int, *, challenge_ref: str, code: str) -> dict:
        return self.request(
            "classAuthOtpVerifyV1", user_id,
            contractVersion="bot-onboarding-v1", challengeRef=challenge_ref, code=code,
        )

    def request_phone_enrollment(self, user_id: int, *, phone_number: str) -> dict:
        return self.request(
            "requestPhoneEnrollmentV1",
            user_id,
            contractVersion="bot-onboarding-v1",
            phoneNumber=phone_number,
        )

    def verify_phone_enrollment(
        self,
        user_id: int,
        *,
        phone_number: str,
        code: str,
    ) -> dict:
        return self.request(
            "verifyPhoneEnrollmentV1",
            user_id,
            contractVersion="bot-onboarding-v1",
            phoneNumber=phone_number,
            code=code,
        )

    def request_profile_edit(self, user_id: int, *, field: str, value: str) -> dict:
        return self.request(
            "requestProfileEditV1", user_id,
            contractVersion="bot-onboarding-v1", field=field, value=value,
        )

    def profile_edit_requests(self, owner_id: int) -> dict:
        return self.request("profileEditRequestsV1", owner_id, contractVersion="bot-onboarding-v1")

    def resolve_profile_edit(self, owner_id: int, *, request_ref: str, decision: str) -> dict:
        return self.request(
            "resolveProfileEditV1", owner_id,
            contractVersion="bot-onboarding-v1", requestRef=request_ref, decision=decision,
        )

    def normalize_identity_auth_v2(self, owner_id: int) -> dict:
        return self.request("normalizeIdentityAuthV2", owner_id)

    def identity_auth_v2_status(self, owner_id: int) -> dict:
        return self.request("identityAuthV2Status", owner_id)

    def identity_mappings(self, owner_id: int) -> dict:
        return self.request("identityMappings", owner_id)

    def delete_identity_mapping(self, owner_id: int, *, mapping_ref: str, reason: str) -> dict:
        return self.request("deleteIdentityMapping", owner_id, mappingRef=mapping_ref, reason=reason)

    def grades(self, user_id: int) -> dict:
        return self.request("grades", user_id)

    def booklet_catalog(self, user_id: int) -> dict:
        return self.request("classopsBookletCatalog", user_id)

    def notifications(self, user_id: int, *, limit: int = 20) -> dict:
        return self.request("notifications", user_id, limit=limit)

    def notification_detail(self, user_id: int, notification_id: str) -> dict:
        return self.request("notificationDetail", user_id, notificationId=notification_id)

    def mark_notification_read(self, user_id: int, notification_id: str) -> dict:
        return self.request("markNotificationRead", user_id, notificationId=notification_id)

    def perform_notification_action(self, user_id: int, notification_id: str, action_ref: str) -> dict:
        return self.request(
            "performNotificationAction",
            user_id,
            notificationId=notification_id,
            actionRef=action_ref,
        )

    def notification_audience(self, user_id: int, notification_id: str) -> dict:
        return self.request("notificationAudience", user_id, notificationId=notification_id)

    def claim_notification_deliveries(self, owner_id: int, *, limit: int = 10) -> dict:
        return self.request("claimNotificationDeliveries", owner_id, limit=limit)

    def ack_notification_delivery(
        self,
        owner_id: int,
        delivery_id: str,
        *,
        delivered: bool,
        reason_code: str = "",
    ) -> dict:
        return self.request(
            "ackNotificationDelivery",
            owner_id,
            deliveryId=delivery_id,
            delivered=delivered,
            reasonCode=reason_code,
        )

    def ack_notification_deliveries(self, owner_id: int, results: list[dict]) -> dict:
        return self.request("ackNotificationDeliveriesV1", owner_id, results=results)

    def claim_account_disconnect_deliveries(self, owner_id: int, *, limit: int = 10) -> dict:
        return self.request(
            "claimAccountDisconnectDeliveriesV1",
            owner_id,
            limit=limit,
        )

    def ack_account_disconnect_delivery(
        self,
        owner_id: int,
        delivery_id: str,
        *,
        delivered: bool,
        reason_code: str = "",
    ) -> dict:
        return self.request(
            "ackAccountDisconnectDeliveryV1",
            owner_id,
            deliveryId=delivery_id,
            delivered=delivered,
            reasonCode=reason_code,
        )

    def hamiad_login_start(self, owner_id: int) -> dict:
        return self.request("hamiadLoginStartV1", owner_id)

    def hamiad_login_complete(self, owner_id: int, *, challenge_ref: str, captcha_code: str) -> dict:
        return self.request(
            "hamiadLoginCompleteV1", owner_id,
            challengeRef=challenge_ref, captchaCode=captcha_code,
        )

    def navid_daily_start(self, owner_id: int, *, date: str, refresh: bool = False) -> dict:
        return self.request("navidDailyStart", owner_id, date=date, refresh=refresh)

    def navid_status(self, owner_id: int) -> dict:
        return self.request("navidStatus", owner_id)

    def navid_daily_complete(self, owner_id: int, *, date: str, captcha_code: str) -> dict:
        return self.request("navidDailyComplete", owner_id, date=date, captchaCode=captcha_code)

    def claim_navid_group_deliveries(self, owner_id: int, *, limit: int = 3) -> dict:
        return self.request("claimNavidGroupDeliveriesV1", owner_id, limit=limit)

    def ack_navid_group_delivery(
        self,
        owner_id: int,
        delivery_id: str,
        *,
        delivered: bool,
        reason_code: str = "",
    ) -> dict:
        return self.request(
            "ackNavidGroupDeliveryV1",
            owner_id,
            deliveryId=delivery_id,
            delivered=delivered,
            reasonCode=reason_code,
        )

    def create_bot_payment(
        self,
        user_id: int,
        *,
        offer_ref: str,
        title: str,
        amount_rials: int,
        request_id: str,
        description: str = "",
        product_version: int = 1,
        available_from: str = "",
        expires_at: str = "",
        capacity: int = 0,
        max_per_user: int = 1,
        quantity: int = 1,
        allow_multiple: bool = False,
        fulfillment: dict | None = None,
    ) -> dict:
        return self.request(
            "createBotPayment",
            user_id,
            contractVersion="bot-commerce-v2",
            offerRef=offer_ref,
            title=title,
            description=description,
            amountRials=amount_rials,
            requestId=request_id,
            productVersion=max(1, int(product_version)),
            availableFrom=available_from,
            expiresAt=expires_at,
            capacity=max(0, int(capacity)),
            maxPurchasesPerUser=max(0, int(max_per_user)),
            quantity=int(quantity),
            allowMultiple=bool(allow_multiple),
            fulfillment=fulfillment or {},
        )

    def create_bot_cart_payment(
        self,
        user_id: int,
        *,
        items: list[dict],
        request_id: str,
        discount: dict | None = None,
    ) -> dict:
        return self.request(
            "createBotCartPayment",
            user_id,
            contractVersion="bot-commerce-v2",
            items=[dict(item) for item in items[:50]],
            requestId=request_id,
            discount=dict(discount or {}),
        )

    def payment_status(self, user_id: int, order_token: str) -> dict:
        return self.request("paymentStatus", user_id, orderToken=order_token)

    def payment_product_states(self, user_id: int, offer_refs: list[str]) -> dict:
        return self.request(
            "paymentProductStatesV2", user_id, contractVersion="bot-commerce-v2", offerRefs=offer_refs[:200]
        )

    def payment_owner_dashboard(self, user_id: int) -> dict:
        return self.request("paymentOwnerDashboardV2", user_id, contractVersion="bot-commerce-v2")

    def payment_product_report(
        self, user_id: int, *, offer_ref: str, date_from: str = "", date_to: str = ""
    ) -> dict:
        return self.request(
            "paymentProductReportV2", user_id, contractVersion="bot-commerce-v2", offerRef=offer_ref,
            dateFrom=date_from, dateTo=date_to,
        )

    def payment_transactions(
        self,
        user_id: int,
        *,
        query: str = "",
        offer_ref: str = "",
        status: str = "",
        platform: str = "",
        gateway: str = "",
        date_from: str = "",
        date_to: str = "",
        page: int = 0,
        limit: int = 20,
    ) -> dict:
        return self.request(
            "paymentTransactionsV2", user_id, contractVersion="bot-commerce-v2", query=query,
            offerRef=offer_ref, status=status, originPlatform=platform, gateway=gateway,
            dateFrom=date_from, dateTo=date_to, page=max(0, int(page)), limit=max(1, min(100, int(limit))),
        )

    def payment_directory(self, user_id: int, *, query: str = "", limit: int = 100) -> dict:
        return self.request(
            "paymentDirectoryV2", user_id, contractVersion="bot-commerce-v2", query=query,
            limit=max(1, min(500, int(limit))),
        )

    def site_exam_purchases(self, owner_id: int, *, known_revision: str = "", limit: int = 15) -> dict:
        return self.request(
            "siteExamPurchasesV1", owner_id, contractVersion="site-exam-purchases-v1",
            knownRevision=known_revision, limit=limit,
        )

    def payment_transaction(self, user_id: int, *, order_id: int) -> dict:
        return self.request(
            "paymentTransactionV2", user_id, contractVersion="bot-commerce-v2", orderId=max(1, int(order_id))
        )

    def payment_update_transaction_status(
        self, user_id: int, *, order_id: int, status: str, note: str
    ) -> dict:
        return self.request(
            "paymentUpdateTransactionStatusV2", user_id, contractVersion="bot-commerce-v2",
            orderId=max(1, int(order_id)), status=status, note=note,
        )

    def student_assistant_summary(self, user_id: int) -> dict:
        return self.request(
            "studentAssistantSummaryV1",
            user_id,
            contractVersion="student-assistant-v1",
        )

    def perform_integration_action(self, user_id: int, *, action_ref: str, request_id: str) -> dict:
        return self.request(
            "performIntegrationActionV1",
            user_id,
            contractVersion="student-assistant-v1",
            actionRef=action_ref,
            requestId=request_id,
        )

    def integration_challenge_answer(
        self,
        user_id: int,
        *,
        challenge_ref: str,
        job_ref: str,
        answer: str,
        request_id: str,
    ) -> dict:
        return self.request(
            "integrationChallengeAnswerV1",
            user_id,
            contractVersion="student-assistant-v1",
            challengeRef=challenge_ref,
            jobRef=job_ref,
            answer=answer,
            requestId=request_id,
        )

    def claim_payment_result_deliveries(self, owner_id: int, *, limit: int = 10) -> dict:
        return self.request(
            "claimPaymentResultDeliveriesV1",
            owner_id,
            contractVersion="bot-payment-return-v1",
            limit=limit,
        )

    def ack_payment_result_delivery(
        self,
        owner_id: int,
        delivery_id: str,
        *,
        delivered: bool,
        reason_code: str = "",
    ) -> dict:
        return self.request(
            "ackPaymentResultDeliveryV1",
            owner_id,
            contractVersion="bot-payment-return-v1",
            deliveryId=delivery_id,
            delivered=delivered,
            reasonCode=reason_code,
        )

    def ack_payment_result_deliveries(self, owner_id: int, results: list[dict]) -> dict:
        return self.request(
            "ackPaymentResultDeliveriesV1",
            owner_id,
            contractVersion="bot-payment-return-v1",
            results=results,
        )

    def exam_hub(self, user_id: int) -> dict:
        """Return the canonical website-backed exam view for this linked user."""
        return self.request("examHubV1", user_id, contractVersion="exam-bot-v1")

    def exam_owner_hub(self, user_id: int) -> dict:
        return self.request("examOwnerHubV1", user_id, contractVersion="exam-bot-v1")

    def perform_exam_action(self, user_id: int, *, action_ref: str, request_id: str) -> dict:
        """Execute one opaque, user-bound action; no price/answer data comes from callbacks."""
        return self.request(
            "performExamActionV1",
            user_id,
            contractVersion="exam-bot-v1",
            actionRef=action_ref,
            requestId=request_id,
        )

    def set_grade(self, user_id: int, *, student_number: str, course_label: str, max_score: str, score: str) -> dict:
        return self.request(
            "setGrade",
            user_id,
            studentNumber=student_number,
            courseLabel=course_label,
            maxScore=max_score,
            score=score,
        )
