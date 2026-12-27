"""Isolated real PHP + signed bot API + browser tests; no real gateway or payment.

Optional --browser uses test-only Playwright with an installed Chrome/Chromium.
The browser test serves the production PHP document at one loopback origin and
replaces only its fixed gateway origin with a second loopback receiver.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import hmac
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler
from urllib.error import HTTPError

from test_bot_api_http import request

ROOT = Path(__file__).resolve().parents[1]
OPENER = build_opener(ProxyHandler({}))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_url(url):
    try:
        response = OPENER.open(url, timeout=10)
    except HTTPError as error:
        response = error
    with response:
        return response.status, dict(response.headers), response.read()


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class FakeGateway(BaseHTTPRequestHandler):
    starts = []
    requests = []
    serial = 123456789

    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(payload)
        if self.path == "/request":
            type(self).serial += 1
            value = {"result": 100, "trackId": type(self).serial}
        else:
            value = {"result": 202, "status": 1}
        body = json.dumps(value).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        type(self).starts.append(self.headers.get("Referer", ""))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Unpaid test gateway receiver")


def start_count():
    """Launch links requested; verify and inquiry calls create nothing at the provider."""
    return sum("callbackUrl" in payload for payload in FakeGateway.requests)


def browser_check(document, headers, gateway_origin):
    from playwright.sync_api import sync_playwright

    # Test adapter only: retain the complete production body, nonce and headers.
    body = document.replace(b"https:\\/\\/gateway.zibal.ir", gateway_origin.encode())
    body = body.replace(b"https://gateway.zibal.ir", gateway_origin.encode())

    class FirstParty(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            for key in ("Content-Type", "Cache-Control", "Referrer-Policy", "Content-Security-Policy"):
                self.send_header(key, headers[key])
            self.end_headers()
            self.wfile.write(body)

    with running_server(FirstParty) as first_party:
        origin = f"http://127.0.0.1:{first_party.server_port}"
        chrome = os.environ.get("HANDOFF_TEST_CHROME") or shutil.which("chromium") or shutil.which("google-chrome")
        if not chrome and os.name == "nt":
            chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, executable_path=chrome)
            try:
                for javascript in (True, False):
                    with browser.new_context(java_script_enabled=javascript) as context:
                        page = context.new_page()
                        page.goto(origin + "/handoff?private-query=must-not-leak", wait_until="domcontentloaded")
                        if not javascript:
                            page.get_by_role("link").click()
                        page.wait_for_url(gateway_origin + "/start/*")
                        assert FakeGateway.starts[-1] == origin + "/", FakeGateway.starts[-1]
                        print(json.dumps({"browser_js": javascript, "observed_referer": FakeGateway.starts[-1]}))
            finally:
                browser.close()


@contextlib.contextmanager
def running_server(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", action="store_true")
    args = parser.parse_args()
    php = [os.environ.get("PHP_BIN", "php")]
    if os.name == "nt":
        php += ["-d", r"extension_dir=C:\php\ext", "-d", "extension=php_openssl.dll"]
    with tempfile.TemporaryDirectory(prefix="dent-handoff-") as directory, running_server(FakeGateway) as gateway:
        port = free_port()
        origin = f"http://127.0.0.1:{port}"
        gateway_origin = f"http://127.0.0.1:{gateway.server_port}"
        env = dict(os.environ, DENT_STORAGE_ROOT=directory + "/storage", DENT_SERVER_ONLY_ROOT=directory + "/private",
                   DENT_SESSION_SAVE_PATH=directory + "/sessions", DENT_HANDOFF_TEST="1", DENT_APP_ENV="test",
                   DENT_AUTH_SECRET_KEY=base64.b64encode(bytes(range(32))).decode(),
                   DENT_BOT_SERVICE_SECRET="ab" * 32, DENT_SITE_PUBLIC_URL="https://dentistry1402tums.ir",
                   DENT_STUDENT_ASSISTANT_TEST_CONNECTOR="1",
                   DENT_PAYMENT_ZIBAL_REQUEST_URL=gateway_origin + "/request",
                   DENT_PAYMENT_ZIBAL_VERIFY_URL=gateway_origin + "/verify")
        fixture = subprocess.run(php + ["scripts/setup_payment_handoff_fixture.php"], cwd=ROOT, env=env, capture_output=True)
        assert fixture.returncode == 0, fixture.stderr.decode(errors="replace")
        with open(Path(directory) / "server.log", "wb") as log:
            server = subprocess.Popen(php + ["-S", f"127.0.0.1:{port}", "-t", "public_html"], cwd=ROOT, env=env, stdout=log, stderr=log)
            try:
                for _ in range(50):
                    try:
                        read_url(origin + "/payment/start/zibal/")
                        break
                    except OSError:
                        time.sleep(.1)
                endpoint = origin + "/api/bot_api.php?action=service"
                secret = bytes.fromhex("ab" * 32)
                created_orders = []
                for platform, identity in (("telegram", "654321"), ("bale", "654322")):
                    payload = dict(action="createBotPayment", contractVersion="bot-commerce-v2", platform=platform,
                                   platformUserId=identity, offerRef="handoff_fixture_" + platform, title="Synthetic payment",
                                   amountRials=300000, requestId=hashlib.sha256(platform.encode()).hexdigest())
                    created = request(endpoint, secret, payload)
                    assert created["status"] == 200, created
                    value = created["payload"]
                    assert value["alreadyCreated"] is False
                    assert urlsplit(value["redirectUrl"]).hostname == "dentistry1402tums.ir"
                    assert "gateway.zibal.ir/start/" not in value["redirectUrl"]
                    provider_requests_before_duplicate = len(FakeGateway.requests)
                    duplicate = request(endpoint, secret, payload)
                    assert len(FakeGateway.requests) == provider_requests_before_duplicate, "fresh duplicate checkout contacted provider"
                    assert duplicate["payload"]["alreadyCreated"] is True, duplicate
                    assert duplicate["payload"].get("gatewayRefreshed") is not True, duplicate
                    assert duplicate["payload"]["orderToken"] == value["orderToken"]
                    assert duplicate["payload"]["resultUrl"] == value["resultUrl"]
                    assert urlsplit(duplicate["payload"]["redirectUrl"]).hostname == "dentistry1402tums.ir"
                    # Snapshot is deliberately raw, exactly as legacy pending orders.
                    store_path = Path(directory) / "storage/payments/store.json"
                    store = json.loads(store_path.read_text(encoding="utf-8"))
                    order = next(o for o in store["orders"] if o["public_token"] == value["orderToken"])
                    assert order["gateway_response_snapshot"]["start"]["redirectUrl"].startswith("https://gateway.zibal.ir/start/")
                    assert order["extra_form_data"]["bot_origin_platform"] == platform

                    # Stable bot request ids outlive provider pages. Age only the
                    # provider attempt, then require a new authority on the same
                    # immutable order token.
                    first_track = order["authority"]
                    order["payment_started_at"] = "2000-01-01T00:00:00Z"
                    store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
                    refreshed = request(endpoint, secret, payload)
                    assert refreshed["status"] == 200, refreshed
                    refreshed_value = refreshed["payload"]
                    assert refreshed_value["alreadyCreated"] is True
                    assert refreshed_value["gatewayRefreshed"] is True
                    assert refreshed_value["orderToken"] == value["orderToken"]
                    refreshed_store = json.loads(store_path.read_text(encoding="utf-8"))
                    matching = [o for o in refreshed_store["orders"] if o["public_token"] == value["orderToken"]]
                    assert len(matching) == 1, matching
                    refreshed_order = matching[0]
                    assert refreshed_order["authority"] != first_track
                    assert refreshed_order["status"] == "pending"
                    assert refreshed_order["gateway_response_snapshot"]["startHistory"][-1]["authority"] == first_track
                    status = request(endpoint, secret, dict(action="paymentStatus", platform=platform, platformUserId=identity, orderToken=value["orderToken"]))
                    assert status["status"] == 200, status
                    url = value["redirectUrl"]
                    created_orders.append((platform, value["orderToken"]))
                    query = parse_qs(urlsplit(url).query)
                    canonical = f"zibal-payment-handoff-v1:{query['trackId'][0]}:{query['exp'][0]}".encode()
                    assert query['sig'][0] == hmac.new(bytes(range(32)), canonical, hashlib.sha256).hexdigest()
                    print(platform + ": new + existing/legacy snapshot + status + origin passed")
                voice = request(endpoint, secret, dict(action="voicePaymentStartV1", contractVersion="voice-payment-bridge-v1",
                    platform="telegram", platformUserId="123456", orderId="VT-20260905-TestVoice123", amountRials=200000, callbackToken="x" * 32))
                assert voice["status"] == 200, voice
                assert urlsplit(voice["payload"]["redirectUrl"]).hostname == "dentistry1402tums.ir"
                assert voice["payload"]["contractVersion"] == "voice-payment-bridge-v1"
                voice_bale = request(endpoint, secret, dict(action="voicePaymentStartV1", contractVersion="voice-payment-bridge-v1",
                    platform="bale", platformUserId="123456", orderId="VB-20260905-TestVoice123", amountRials=200000, callbackToken="y" * 32))
                assert voice_bale["status"] == 200, voice_bale
                assert FakeGateway.requests[-1]["callbackUrl"].endswith("token=" + "y" * 32 + "&platform=bale")
                assert FakeGateway.requests[-1]["merchant"] == "synthetic-merchant"
                voice_verify = request(endpoint, secret, dict(action="voicePaymentVerifyV1", contractVersion="voice-payment-bridge-v1",
                    platform="telegram", platformUserId="123456", orderId="VT-20260905-TestVoice123",
                    amountRials=200000, trackId=voice["payload"]["trackId"]))
                assert voice_verify["status"] == 200 and voice_verify["payload"]["verified"] is False, voice_verify
                assert FakeGateway.requests[-1] == {
                    "merchant": "synthetic-merchant",
                    "trackId": voice["payload"]["trackId"],
                }, FakeGateway.requests[-1]
                starts = [p for p in FakeGateway.requests if "callbackUrl" in p]
                assert len(starts) == 6, "unexpected provider start count after two intentional stale retries"
                # Two refreshes and one voice verify, each a verify plus a read-only inquiry.
                assert len(FakeGateway.requests) - len(starts) == 6, FakeGateway.requests
                assert all(
                    urlsplit(p["callbackUrl"]).hostname == "dentistry1402tums.ir"
                    for p in FakeGateway.requests if "callbackUrl" in p
                )

                # Regression: the same student opens a paid PDF, switches to
                # an unrelated Endo purchase and returns via a fresh button.
                # The original PDF attempt must not exhaust the one-purchase
                # quota. It is still a pending payment, not an entitlement.
                pdf_payload = dict(
                    action="createBotPayment",
                    contractVersion="bot-commerce-v2",
                    platform="telegram",
                    platformUserId="654321",
                    offerRef="dentnote_pending_reuse_fixture_1",
                    title="DentNote pathology PDF",
                    amountRials=390000,
                    productVersion=1,
                    maxPurchasesPerUser=1,
                    requestId=hashlib.sha256(b"pdf-attempt-one").hexdigest(),
                )
                first_pdf = request(endpoint, secret, pdf_payload)
                assert first_pdf["status"] == 200, first_pdf
                pdf_token = first_pdf["payload"]["orderToken"]
                count_before_same_offer = start_count()
                fresh_callback = dict(
                    pdf_payload,
                    requestId=hashlib.sha256(b"pdf-attempt-two").hexdigest(),
                )
                reused_pdf = request(endpoint, secret, fresh_callback)
                assert reused_pdf["status"] == 200, reused_pdf
                assert reused_pdf["payload"]["orderToken"] == pdf_token
                assert reused_pdf["payload"]["alreadyCreated"] is True
                assert start_count() == count_before_same_offer
                store_path = Path(directory) / "storage/payments/store.json"
                store = json.loads(store_path.read_text(encoding="utf-8"))
                pdf_order = next(o for o in store["orders"] if o["public_token"] == pdf_token)
                old_track = pdf_order["authority"]
                # Older than Zibal's 15-minute launch window but still
                # within the one-hour pending quota reservation.
                pdf_order["payment_started_at"] = time.strftime(
                    "%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1000)
                )
                store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
                renewed_pdf = request(endpoint, secret, dict(
                    pdf_payload,
                    requestId=hashlib.sha256(b"pdf-attempt-three").hexdigest(),
                ))
                assert renewed_pdf["status"] == 200, renewed_pdf
                assert renewed_pdf["payload"]["orderToken"] == pdf_token
                assert renewed_pdf["payload"]["gatewayRefreshed"] is True
                assert start_count() == count_before_same_offer + 1
                store = json.loads(store_path.read_text(encoding="utf-8"))
                pdf_orders = [o for o in store["orders"] if o["public_token"] == pdf_token]
                assert len(pdf_orders) == 1 and pdf_orders[0]["authority"] != old_track
                # A verified purchase is never recoverable as a new pending
                # checkout: the paid-file fulfillment remains authoritative.
                pdf_orders[0]["status"] = "success"
                store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
                paid_again = request(endpoint, secret, dict(
                    pdf_payload,
                    requestId=hashlib.sha256(b"pdf-attempt-four").hexdigest(),
                ))
                assert paid_again["status"] == 409, paid_again
                assert paid_again["payload"].get("code") == "PRODUCT_PURCHASE_LIMIT_REACHED"
                print("paid-PDF pending reuse + fresh callback + gateway renewal + paid limit passed")

                cart_refs = ["cart_fixture_product_one", "cart_fixture_product_two"]
                cart_payload = dict(
                    action="createBotCartPayment",
                    contractVersion="bot-commerce-v2",
                    platform="telegram",
                    platformUserId="654321",
                    requestId=hashlib.sha256(b"cart-fixture").hexdigest(),
                    items=[
                        {
                            "itemKey": "offer:" + cart_refs[0],
                            "kind": "offer",
                            "offerRef": cart_refs[0],
                            "title": "Cart product one",
                            "description": "Synthetic cart line",
                            "amountRials": 120000,
                            "productVersion": 1,
                            "capacity": 0,
                            "maxPurchasesPerUser": 1,
                            "fulfillment": {},
                        },
                        {
                            "itemKey": "offer:" + cart_refs[1],
                            "kind": "offer",
                            "offerRef": cart_refs[1],
                            "title": "Cart product two",
                            "description": "Synthetic cart line",
                            "amountRials": 180000,
                            "productVersion": 1,
                            "capacity": 0,
                            "maxPurchasesPerUser": 1,
                            "fulfillment": {},
                        },
                    ],
                    discount={
                        "code": "DENTTEST1",
                        "kind": "percent",
                        "amount": 10,
                        "minSubtotalRials": 100000,
                        "maxUses": 2,
                        "expiresAt": "",
                    },
                )
                cart_created = request(endpoint, secret, cart_payload)
                assert cart_created["status"] == 200, cart_created
                cart_value = cart_created["payload"]
                assert cart_value["subtotalRials"] == 300000, cart_value
                assert cart_value["discountAmountRials"] == 30000, cart_value
                assert cart_value["amountRials"] == 270000, cart_value
                assert len(cart_value["cartItems"]) == 2, cart_value
                provider_count = start_count()
                cart_duplicate = request(endpoint, secret, cart_payload)
                assert cart_duplicate["status"] == 200, cart_duplicate
                assert start_count() == provider_count, "duplicate cart checkout contacted provider"
                assert cart_duplicate["payload"]["orderToken"] == cart_value["orderToken"]
                created_orders.append(("telegram", cart_value["orderToken"]))

                cart_states = request(
                    endpoint,
                    secret,
                    dict(
                        action="paymentProductStatesV2",
                        contractVersion="bot-commerce-v2",
                        platform="telegram",
                        platformUserId="654321",
                        offerRefs=cart_refs,
                    ),
                )
                assert cart_states["status"] == 200, cart_states
                for ref in cart_refs:
                    state = cart_states["payload"]["states"][ref]
                    assert state["pendingCount"] == 1 and state["reservedCount"] == 1, state

                standalone_blocked = request(
                    endpoint,
                    secret,
                    dict(
                        action="createBotPayment",
                        contractVersion="bot-commerce-v2",
                        platform="telegram",
                        platformUserId="654321",
                        offerRef=cart_refs[0],
                        title="Same product outside cart",
                        amountRials=120000,
                        requestId=hashlib.sha256(b"cart-standalone-conflict").hexdigest(),
                        maxPurchasesPerUser=1,
                    ),
                )
                assert standalone_blocked["status"] == 409, standalone_blocked
                assert standalone_blocked["payload"].get("code") == "PRODUCT_PURCHASE_LIMIT_REACHED", standalone_blocked
                assert start_count() == provider_count, "cart reservation was bypassed"
                print("cart checkout + discount + idempotency + shared reservation accounting passed")

                def bulk_ai_items(count, prefix):
                    return [
                        {
                            "itemKey": f"ai:7:{prefix}:{index}",
                            "kind": "ai_booklet",
                            "offerRef": f"bulk_{prefix}_{index:02d}_abcdefghijkl",
                            "title": f"AI booklet {index}",
                            "description": "Synthetic AI bulk line",
                            "amountRials": 390000,
                            "productVersion": 1,
                            "capacity": 0,
                            "maxPurchasesPerUser": 1,
                            "fulfillment": {},
                            "term": 7,
                            "sessionNo": index,
                            "courseCode": prefix,
                            "courseTag": prefix,
                        }
                        for index in range(1, count + 1)
                    ]

                bulk_cases = [
                    ("ten", 10, 0, False),
                    ("eleven-mixed", 11, 20, True),
                    ("fifteen", 15, 20, False),
                    ("sixteen", 16, 30, False),
                    ("thirtythree", 33, 30, False),
                ]
                for label, count, percent, mixed in bulk_cases:
                    items = bulk_ai_items(count, label.replace("-", ""))
                    generic_amount = 500000 if mixed else 0
                    if mixed:
                        items.append({
                            "itemKey": f"offer:bulk_{label}_generic",
                            "kind": "offer",
                            "offerRef": f"bulk_{label}_generic_abcdefghijkl",
                            "title": "Generic product outside AI discount",
                            "description": "Synthetic mixed-cart line",
                            "amountRials": generic_amount,
                            "productVersion": 1,
                            "capacity": 0,
                            "maxPurchasesPerUser": 1,
                            "fulfillment": {},
                        })
                    bulk_payload = dict(
                        action="createBotCartPayment",
                        contractVersion="bot-commerce-v2",
                        platform="telegram",
                        platformUserId="654321",
                        requestId=hashlib.sha256(("bulk-" + label).encode()).hexdigest(),
                        items=items,
                        discount={},
                    )
                    response = request(endpoint, secret, bulk_payload)
                    assert response["status"] == 200, response
                    value = response["payload"]
                    ai_subtotal = count * 390000
                    subtotal = ai_subtotal + generic_amount
                    expected_discount = ai_subtotal * percent // 100
                    assert value["subtotalRials"] == subtotal, (label, value)
                    assert value["discountAmountRials"] == expected_discount, (label, value)
                    assert value["amountRials"] == subtotal - expected_discount, (label, value)
                    assert len(value["cartItems"]) == len(items), (label, value)
                    assert sum(int(item.get("paidAmountRials") or 0) for item in value["cartItems"]) == value["amountRials"], (label, value)
                    assert sum(int(item.get("discountAmountRials") or 0) for item in value["cartItems"]) == value["discountAmountRials"], (label, value)
                    if mixed:
                        generic_line = value["cartItems"][-1]
                        assert generic_line["amountRials"] == generic_amount, generic_line
                        assert generic_line["discountAmountRials"] == 0, generic_line
                        assert generic_line["paidAmountRials"] == generic_amount, generic_line
                        store = json.loads((Path(directory) / "storage/payments/store.json").read_text(encoding="utf-8"))
                        order = next(
                            item for item in store["orders"]
                            if item.get("public_token") == value["orderToken"]
                        )
                        assert order["cart_items"][-1]["discount_amount"] == 0, order["cart_items"][-1]
                    duplicate_provider_count = start_count()
                    duplicate = request(endpoint, secret, bulk_payload)
                    assert duplicate["status"] == 200, duplicate
                    assert duplicate["payload"]["orderToken"] == value["orderToken"], duplicate
                    assert start_count() == duplicate_provider_count, "bulk retry contacted provider"
                stack_items = bulk_ai_items(11, "stack")
                stack_subtotal = 11 * 390000
                stack_auto = stack_subtotal * 20 // 100
                stack_coupon = (stack_subtotal - stack_auto) * 10 // 100
                stacked = request(
                    endpoint,
                    secret,
                    dict(
                        action="createBotCartPayment",
                        contractVersion="bot-commerce-v2",
                        platform="telegram",
                        platformUserId="654321",
                        requestId=hashlib.sha256(b"bulk-stack-coupon").hexdigest(),
                        items=stack_items,
                        discount={
                            "code": "STACKTEST1",
                            "kind": "percent",
                            "amount": 10,
                            "minSubtotalRials": 0,
                            "maxUses": 0,
                            "expiresAt": "",
                        },
                    ),
                )
                assert stacked["status"] == 200, stacked
                stacked_value = stacked["payload"]
                assert stacked_value["discountAmountRials"] == stack_auto + stack_coupon, stacked_value
                assert stacked_value["amountRials"] == stack_subtotal - stack_auto - stack_coupon, stacked_value
                assert sum(int(item.get("paidAmountRials") or 0) for item in stacked_value["cartItems"]) == stacked_value["amountRials"], stacked_value
                assert sum(int(item.get("discountAmountRials") or 0) for item in stacked_value["cartItems"]) == stacked_value["discountAmountRials"], stacked_value

                bulk_provider_count = start_count()
                print("AI bulk thresholds 10/11/15/16/33 + mixed-cart scope + coupon stacking passed")

                # Provider resolution must fail closed when a managed store has
                # no unique enabled/configured Zibal record. These requests
                # must not reach the fake provider.
                payment_store_path = Path(directory) / "storage/payments/store.json"
                payment_store = json.loads(payment_store_path.read_text(encoding="utf-8"))
                second_zibal = dict(payment_store["gateways"][0], id=3, key="zibal-3", is_default=False)
                payment_store["gateways"].append(second_zibal)
                payment_store_path.write_text(json.dumps(payment_store, ensure_ascii=False), encoding="utf-8")
                ambiguous = request(endpoint, secret, dict(action="voicePaymentStartV1", contractVersion="voice-payment-bridge-v1",
                    platform="telegram", platformUserId="123456", orderId="VT-20260905-Ambiguous1",
                    amountRials=200000, callbackToken="a" * 32))
                assert ambiguous["status"] == 503, ambiguous
                assert ambiguous["payload"].get("code") == "VOICE_PAYMENT_GATEWAY_AMBIGUOUS", ambiguous
                assert start_count() == bulk_provider_count, "ambiguous gateway selection contacted provider"

                for gateway_record in payment_store["gateways"]:
                    gateway_record["is_enabled"] = False
                payment_store_path.write_text(json.dumps(payment_store, ensure_ascii=False), encoding="utf-8")
                unavailable = request(endpoint, secret, dict(action="voicePaymentStartV1", contractVersion="voice-payment-bridge-v1",
                    platform="telegram", platformUserId="123456", orderId="VT-20260905-Unavailable1",
                    amountRials=200000, callbackToken="b" * 32))
                assert unavailable["status"] == 503, unavailable
                assert unavailable["payload"].get("code") == "VOICE_PAYMENT_GATEWAY_UNAVAILABLE", unavailable
                assert start_count() == bulk_provider_count, "unavailable gateway selection contacted provider"
                no_redirect = build_opener(ProxyHandler({}), NoRedirect())
                for platform, token in created_orders:
                    try:
                        no_redirect.open(origin + "/api/payments_api.php?action=callback&orderToken=" + token + "&success=0", timeout=10)
                        raise AssertionError("callback did not redirect")
                    except HTTPError as response:
                        assert response.code == 302
                        destination = urlsplit(response.headers["Location"])
                        assert destination.hostname == ("t.me" if platform == "telegram" else "ble.ir")
                        assert parse_qs(destination.query)["start"] == ["receipt_" + token]
                parts = urlsplit(url)
                status, headers, document = read_url(origin + parts.path + "?" + parts.query)
                assert status == 200 and document.startswith(b"<!doctype html>")
                assert "Location" not in headers
                assert headers["Referrer-Policy"] == "origin"
                assert headers["Cache-Control"] == "no-store"
                assert headers["X-Content-Type-Options"] == "nosniff"
                assert headers["X-Robots-Tag"] == "noindex, nofollow, noarchive"
                assert "Set-Cookie" not in headers
                for suffix in ("&url=https://evil.test", "&trackId=1", "&unknown=1"):
                    bad_status, _, bad_body = read_url(origin + parts.path + "?" + parts.query + suffix)
                    assert bad_status == 400 and b"gateway.zibal.ir" not in bad_body
                if args.browser:
                    browser_check(document, headers, gateway_origin)
                logs = (Path(directory) / "storage/payments/gateway.log").read_text(encoding="utf-8")
                assert "payment_handoff_rendered" in logs and "payment_handoff_rejected" in logs
                assert parse_qs(parts.query)["sig"][0] not in logs
                print("Voice bridge + headers + rejected destinations passed; no real transactions")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
