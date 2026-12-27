#!/usr/bin/env python3
"""Offline end-to-end check of payment settlement against a stateful fake gateway (no real transactions).

An order may become successful only with the gateway's own amount and orderId; an unclear answer never
changes an order; nothing turns a successful order back.
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_bot_api_http import request  # noqa: E402
from test_payment_handoff_http import NoRedirect, free_port, read_url, running_server  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class Zibal(BaseHTTPRequestHandler):
    tracks: dict = {}
    calls: list = []
    serial = 700000

    def log_message(self, *args):
        pass

    def answer(self, value, status=200):
        body = json.dumps(value).encode() if isinstance(value, dict) else value
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        cls = type(self)
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        name = self.path.rsplit("/", 1)[-1]
        cls.calls.append((name, str(payload.get("trackId", ""))))
        if name == "request":
            cls.serial += 1
            cls.tracks[str(cls.serial)] = {"status": -1, "amount": payload["amount"], "orderId": payload["orderId"], "mode": ""}
            return self.answer({"result": 100, "trackId": cls.serial})
        track = cls.tracks.get(str(payload["trackId"]))
        if track is None:
            return self.answer({"result": 203, "message": "invalid"})
        identity = {"amount": track["amount"], "orderId": track["orderId"], "refNumber": "REF%s" % payload["trackId"]}
        if track["mode"] == "down" or (track["mode"] == "inquiry-down" and name == "inquiry"):
            return self.answer(b"bad gateway", 502)
        if name == "inquiry":
            return self.answer({"result": 100, "message": "success", "status": track["status"], **identity})
        if track["status"] == 2:
            track["status"] = 1
            if track["mode"] == "lost":
                return self.answer(b"timeout", 504)
            return self.answer({"result": 100, "message": "success", "status": 1, **identity})
        if track["status"] == 1:
            return self.answer({"result": 201, "message": "already verified"})
        return self.answer({"result": 202, "message": "not paid"})


def check(condition, label, detail=None):
    if not condition:
        raise AssertionError(f"{label}: {detail!r}")
    print("PASS:", label)


def main():
    php = os.environ.get("PHP_BIN", "php")
    with tempfile.TemporaryDirectory(prefix="dent-settle-") as directory, running_server(Zibal) as gateway:
        port = free_port()
        origin = f"http://127.0.0.1:{port}"
        gateway_origin = f"http://127.0.0.1:{gateway.server_port}/v1"
        env = dict(os.environ, DENT_STORAGE_ROOT=directory + "/storage", DENT_SERVER_ONLY_ROOT=directory + "/private",
                   DENT_SESSION_SAVE_PATH=directory + "/sessions", DENT_HANDOFF_TEST="1", DENT_APP_ENV="test",
                   DENT_AUTH_SECRET_KEY=base64.b64encode(bytes(range(32))).decode(),
                   DENT_BOT_SERVICE_SECRET="ab" * 32, DENT_SITE_PUBLIC_URL="https://dentistry1402tums.ir",
                   DENT_STUDENT_ASSISTANT_TEST_CONNECTOR="1",
                   DENT_PAYMENT_ZIBAL_REQUEST_URL=gateway_origin + "/request",
                   DENT_PAYMENT_ZIBAL_VERIFY_URL=gateway_origin + "/verify")
        fixture = subprocess.run([php, "scripts/setup_payment_handoff_fixture.php"], cwd=ROOT, env=env, capture_output=True)
        assert fixture.returncode == 0, fixture.stderr.decode(errors="replace")
        store_path = Path(directory) / "storage/payments/store.json"
        next_id = [500]

        def load():
            return json.loads(store_path.read_text(encoding="utf-8"))

        def save(store):
            store_path.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")

        def order(token):
            return next(o for o in load()["orders"] if o["public_token"] == token)

        def add(track_status, mode="", *, amount=450000, status="pending", age=600, paid_amount=None, paid_token=None, extra=None):
            next_id[0] += 1
            token, track = f"tok-{next_id[0]}-abcdefghijklmnop", str(next_id[0] + 900000)
            Zibal.tracks[track] = {"status": track_status, "mode": mode, "amount": paid_amount or amount, "orderId": paid_token or token}
            stamp = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - age))
            store = load()
            store["collections"] = [{"id": 1, "token": "guestcollection", "title": "آزمایشی", "amount": 450000,
                                     "status": "active", "allow_guest_payments": True}]
            store["orders"].append({
                "id": next_id[0], "item_id": 0, "user_id": "", "payer_name": "پرداخت آزمایشی", "payer_phone": "09120000000",
                "extra_form_data": {"_source": "collection", "collection_id": 1, "collection_token": "guestcollection"},
                "amount": amount, "subtotal": amount, "gateway": "zibal-2", "authority": track, "status": status,
                "gateway_response_snapshot": extra or {}, "created_at": stamp, "payment_started_at": stamp, "public_token": token})
            save(store)
            return token, track

        def forget_check(token):
            Path(directory, "storage/payments/checks", f"{order(token)['id']}.json").unlink(missing_ok=True)

        no_redirect = build_opener(ProxyHandler({}), NoRedirect())

        def callback(token, track, success="1", status="2"):
            try:
                no_redirect.open(f"{origin}/api/payments_api.php?action=callback&orderToken={token}&trackId={track}"
                                 f"&success={success}&status={status}", timeout=30)
                raise AssertionError("callback did not redirect")
            except HTTPError as response:
                assert response.code == 302, response.code

        def result(token):
            status, _, body = read_url(f"{origin}/api/payments_api.php?action=publicOrderResult&orderToken={token}")
            assert status == 200, (status, body)
            return json.loads(body)["order"]

        def reconcile(*arguments):
            done = subprocess.run([php, "public_html/api/payments_reconcile_cli.php", *arguments], cwd=ROOT, env=env, capture_output=True)
            assert done.returncode == 0, done.stderr.decode(errors="replace")
            return json.loads(done.stdout)

        with open(Path(directory) / "server.log", "wb") as log:
            server = subprocess.Popen([php, "-S", f"127.0.0.1:{port}", "-t", "public_html"], cwd=ROOT,
                                      env=dict(env, PHP_CLI_SERVER_WORKERS="4"), stdout=log, stderr=log)
            try:
                for _ in range(50):
                    try:
                        read_url(origin + "/payment/start/zibal/")
                        break
                    except OSError:
                        time.sleep(.1)

                token, track = add(2)
                callback(token, track)
                paid = order(token)
                check(paid["status"] == "success" and paid["ref_id"] == "REF" + track, "a paid order is confirmed", paid)
                check("raw" not in paid["gateway_response_snapshot"]["verify"]["raw"]["response"], "the raw answer is not stored twice")
                before = store_path.read_bytes()
                callback(token, track, "0", "3")
                check(store_path.read_bytes() == before, "a repeated callback leaves a successful order untouched")

                token, track = add(1)
                callback(token, track)
                check(order(token)["status"] == "success", "a bare 'already verified' is settled through the inquiry", order(token))

                token, track = add(2, "lost")
                callback(token, track)
                check(order(token)["status"] == "success", "a lost verify answer is settled through the inquiry", order(token))

                token, track = add(2, "down")
                callback(token, track)
                current = order(token)
                check(current["status"] == "pending", "no gateway answer keeps the order open", current["status"])
                shown = result(token)
                check(shown["awaitingGateway"] is True and shown["status"] == "pending", "the payer is told to wait", shown)
                calls = len(Zibal.calls)
                result(token)
                check(len(Zibal.calls) == calls, "a refreshed result page does not ask the gateway again at once")
                Zibal.tracks[track]["mode"] = ""
                forget_check(token)
                shown = result(token)
                check(shown["status"] == "success" and shown["awaitingGateway"] is False, "the payment arrives when the gateway is back", shown)

                token, track = add(1, "inquiry-down")
                callback(token, track)
                check(order(token)["status"] == "pending", "'already verified' without details stays open, never successful", order(token)["status"])

                token, track = add(1, paid_amount=10000)
                callback(token, track)
                check(order(token)["status"] == "failed", "another amount never pays the order", order(token)["status"])
                token, track = add(2, paid_token="tok-of-another-order")
                callback(token, track)
                check(order(token)["status"] == "failed", "another order's payment never pays this order", order(token)["status"])

                token, track = add(3)
                callback(token, track, "0", "3")
                check(order(token)["status"] == "canceled", "a cancelled payment is shown as cancelled", order(token)["status"])
                token, track = add(5)
                callback(token, track, "0", "5")
                check(order(token)["status"] == "failed", "a declined card is shown as failed", order(token)["status"])
                token, track = add(3, "down", status="canceled")
                callback(token, track, "0", "3")
                check(order(token)["status"] == "canceled", "an unclear answer does not reopen a closed order", order(token)["status"])

                token, track = add(-1)
                stranger, stranger_track = add(2)
                callback(token, stranger_track)
                check(order(token)["status"] == "pending", "a foreign trackId is ignored")
                newer = add(-1, extra={"startHistory": [{"authority": stranger_track, "result": {}}]})
                Zibal.tracks[stranger_track]["orderId"] = newer[0]
                callback(newer[0], stranger_track)
                settled = order(newer[0])
                check(settled["status"] == "success" and settled["authority"] == stranger_track,
                      "paying on an earlier launch page settles the order", settled)
                check(settled["gateway_response_snapshot"]["startHistory"][-1]["authority"] == newer[1], "the newer attempt stays on record")

                # The job: finds payments whose return page never opened, leaves everything else as it is.
                missed, _ = add(2)
                waiting, _ = add(-1)
                old, _ = add(2, age=10 * 86400)
                closed, _ = add(1, status="failed", extra={"verify": {"raw": {"response": {"statusCode": 0, "json": None}}}})
                reconcile("--limit=60")
                check(order(missed)["status"] == "success", "the job confirms a missed payment", order(missed)["status"])
                check(order(waiting)["status"] == "pending" and order(old)["status"] == "pending", "unpaid and old orders stay as they are")
                check(order(closed)["status"] == "failed", "closed orders are left alone by default")
                before, calls = store_path.read_bytes(), len(Zibal.calls)
                reconcile("--limit=60")
                check(store_path.read_bytes() == before and len(Zibal.calls) == calls, "a second run right after asks and writes nothing")
                reconcile("--limit=60", "--recheck-unclear")
                check(order(closed)["status"] == "success", "an order closed by an unclear answer can be recovered", order(closed)["status"])

                # A cancelled newer attempt must not end the questions while an earlier launch page can still be paid.
                Zibal.tracks["960001"] = {"status": -1, "mode": "", "amount": 450000, "orderId": ""}
                reissued, _ = add(3, extra={"startHistory": [{"authority": "960001", "result": {}}]})
                Zibal.tracks["960001"]["orderId"] = reissued
                reconcile("--limit=60")
                check(order(reissued)["status"] == "pending", "an order with an open earlier attempt stays open", order(reissued)["status"])
                Zibal.tracks["960001"]["status"] = 2
                last_check = Path(directory, "storage/payments/checks", f"{order(reissued)['id']}.json")
                last_check.write_text(json.dumps({**json.loads(last_check.read_text()), "at": int(time.time()) - 86400}))
                reconcile("--limit=60")
                check(order(reissued)["status"] == "success", "a later payment on the earlier page is found", order(reissued)["status"])

                # Bot checkout: no second launch page while the first one may have been paid.
                endpoint, secret = origin + "/api/bot_api.php?action=service", bytes.fromhex("ab" * 32)
                items = [dict(itemKey="offer:settle_cart_fixture_%d" % n, kind="offer", offerRef="settle_cart_fixture_%d" % n, title="Synthetic %d" % n,
                              description="Synthetic", productVersion=1,
                              amountRials=300000, capacity=0, maxPurchasesPerUser=1, availableFrom="", expiresAt="",
                              fulfillment={}) for n in (1, 2)]
                for label, payload in (
                    ("offer", dict(action="createBotPayment", offerRef="settle_fixture_offer_1", title="Synthetic", amountRials=300000)),
                    ("cart", dict(action="createBotCartPayment", items=items)),
                ):
                    payload.update(contractVersion="bot-commerce-v2", platform="telegram", platformUserId="654321",
                                   requestId=hashlib.sha256(("settle" + label).encode()).hexdigest())
                    created = request(endpoint, secret, payload)
                    assert created["status"] == 200, created
                    token = created["payload"]["orderToken"]
                    track = order(token)["authority"]
                    store = load()
                    next(o for o in store["orders"] if o["public_token"] == token)["payment_started_at"] = \
                        time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 1200))
                    save(store)
                    Zibal.tracks[track].update(status=2, mode="down")
                    starts = sum(name == "request" for name, _ in Zibal.calls)
                    blocked = request(endpoint, secret, payload)
                    check(blocked["status"] == 409 and blocked["payload"]["code"] == "PAYMENT_REQUEST_IN_PROGRESS",
                          f"{label}: an unclear attempt is not replaced", blocked)
                    Zibal.tracks[track]["mode"] = ""
                    again = request(endpoint, secret, payload)
                    check(again["status"] == 200 and again["payload"]["status"] == "success", f"{label}: a paid attempt is recognised", again)
                    check(sum(name == "request" for name, _ in Zibal.calls) == starts, f"{label}: no second launch link was made")

                verify = dict(action="voicePaymentVerifyV1", contractVersion="voice-payment-bridge-v1", platform="telegram",
                              platformUserId="123456", orderId="VT-20260905-Settle0001", amountRials=200000, trackId="990001")
                Zibal.tracks["990001"] = {"status": 1, "mode": "", "amount": 200000, "orderId": "VT-20260905-Settle0001"}
                answer = request(endpoint, secret, verify)["payload"]
                check(answer["verified"] is True and answer["resultCode"] == 201, "voice bridge: 'already verified' still credits once", answer)
                Zibal.tracks["990001"]["mode"] = "down"
                answer = request(endpoint, secret, verify)["payload"]
                check(answer["verified"] is False and answer["inconclusive"] is True and answer["status"] == "failed",
                      "voice bridge: no answer is reported as unclear", answer)
                Zibal.tracks["990001"].update(mode="", orderId="VT-20260905-Another001")
                answer = request(endpoint, secret, verify)
                check(answer["status"] == 409, "voice bridge: another order's payment is refused", answer)
                print("Payment settlement passed; no real transactions")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
