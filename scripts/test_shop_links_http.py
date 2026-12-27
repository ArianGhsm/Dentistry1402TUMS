#!/usr/bin/env python3
"""Shop limits, catalog re-import and what closed file/paste/page links may show (offline, synthetic data)."""
import http.cookiejar
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_payment_handoff_http import free_port, read_url  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def check(condition, label, detail=None):
    if not condition:
        raise AssertionError(f"{label}: {detail!r}")
    print("PASS:", label)


def main():
    php = os.environ.get("PHP_BIN", "php")
    with tempfile.TemporaryDirectory(prefix="dent-shop-") as directory:
        port = free_port()
        base = f"http://127.0.0.1:{port}"
        env = dict(os.environ, DENT_STORAGE_ROOT=directory + "/storage", DENT_SERVER_ONLY_ROOT=directory + "/private",
                   DENT_SESSION_SAVE_PATH=directory + "/sessions", DENT_APP_ENV="test")
        os.makedirs(directory + "/sessions")
        done = subprocess.run([php, "scripts/setup_shop_links_fixture.php"], cwd=ROOT, env=env, capture_output=True)
        assert done.returncode == 0, done.stderr.decode(errors="replace")
        ids = json.loads(done.stdout)
        limited, inactive, deleted = ids["slugs"]

        def client(number=""):
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                 urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

            def call(api, action, post=None, headers=None, raw=None, **query):
                url = f"{base}/api/{api}_api.php?" + urllib.parse.urlencode({"action": action, **query})
                body = raw if raw is not None else urllib.parse.urlencode(post).encode() if post is not None else None
                try:
                    with opener.open(urllib.request.Request(url, body, headers or {}), timeout=30) as response:
                        return response.status, json.loads(response.read())
                except urllib.error.HTTPError as error:
                    return error.code, json.loads(error.read())

            if number:
                status, payload = call("auth", "login", {"studentNumber": number, "password": "shop-test-password"})
                assert status == 200 and payload.get("loggedIn"), (status, payload)
            return call

        def stored(name):
            return json.loads(Path(directory, "storage", name).read_text(encoding="utf-8"))

        with open(Path(directory) / "server.log", "wb") as log:
            server = subprocess.Popen([php, "-S", f"127.0.0.1:{port}", "-t", "public_html"], cwd=ROOT, env=env, stdout=log, stderr=log)
            try:
                for _ in range(50):
                    try:
                        read_url(base + "/payment/start/zibal/")
                        break
                    except OSError:
                        time.sleep(.1)
                visitor, student, owner = client(), client(ids["student"]), client(ids["owner"])

                # Quantity: refused above the item's own limit, never silently cut.
                status, payload = student("payments", "quoteOrder", {"slug": limited, "quantity": 3})
                check(status == 200 and payload["quote"]["quantity"] == 3, "the allowed quantity is quoted in full", payload)
                status, payload = student("payments", "quoteOrder", {"slug": limited, "quantity": 4})
                check(status == 422 and "۳" in payload["error"], "a larger quantity is refused with the limit", payload)
                cart = json.dumps([{"slug": limited, "quantity": 4}])
                status, payload = student("payments", "quoteCart", {"items": cart, "cartItems": cart})
                check(status == 422 and "۳" in payload["error"], "the cart refuses it too", payload)

                status, payload = student("payments", "listPublicItems")
                card = next(item for item in payload["items"] if item["slug"] == limited)
                check("reviews" not in card and "requiredFields" in card and card["maxQuantityPerOrder"] == 3,
                      "the list stays light and keeps what the cart needs", sorted(card))
                status, payload = student("payments", "publicItem", slug=limited)
                check(status == 200 and payload["item"]["reviews"], "the item page still has the full record", payload.get("error"))

                # Re-import: text and price follow the catalog, the owner's own settings stay.
                status, payload = owner("payments", "ownerImportEndoTools", {})
                check(status == 200 and payload["summary"]["created"] == 0, "the catalog can be imported again", payload)
                items = {item["slug"]: item for item in stored("payments/store.json")["items"]}
                kept = items[limited]
                check((kept["capacity"], kept["max_quantity_per_order"], kept["rating_count"]) == (50, 3, 4)
                      and kept["discount_codes"] and kept["reviews"], "capacity, limits, discounts and reviews stay", kept)
                check(kept["price"] > 1000, "the price follows the catalog")
                check(items[inactive]["status"] == "inactive", "an item taken off sale stays off sale")
                check(items[deleted]["status"] == "inactive", "a deleted item returns only as inactive")

                # Closed links say that they are closed and nothing about the content.
                for kind, action in (("file", "publicFile"), ("paste", "publicPaste")):
                    tail = "00001" if kind == "file" else "0001"
                    status, payload = visitor("content_tools", action, token=f"{kind}open{tail}")
                    check(payload[kind]["title"] == "SECRET-TITLE" and not payload.get("unavailable"), f"an open {kind} link works", payload)
                    for name in ("locked", "expired", "hidden"):
                        for _ in range(2):
                            status, payload = visitor("content_tools", action, token=f"{kind}{name}{tail}")
                        check(payload.get("unavailable") and "SECRET" not in json.dumps(payload), f"a {name} {kind} link shows no content", payload)
                    status, payload = visitor("content_tools", action, token=f"{kind}locked{tail}", password="open")
                    if payload.get("unavailable"):
                        status, payload = visitor("content_tools", action, {"token": f"{kind}locked{tail}", "password": "open"})
                    check(payload[kind].get("title") == "SECRET-TITLE", f"the password opens the {kind}", payload)
                    check("SECRET-PATH" not in json.dumps(payload), f"a protected {kind} does not hand out its direct address", payload)

                # An edit neither reopens an expired link nor accepts a past time.
                edit = {"id": "uf-fileexpired00001", "title": "new title", "status": "active"}
                status, payload = owner("content_tools", "ownerUpdateFile", edit)
                check(status == 200, "the owner can edit an expired file", payload)
                check(visitor("content_tools", "publicFile", token="fileexpired00001")[1].get("unavailable"), "the edited file is still expired")
                past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
                check(owner("content_tools", "ownerUpdateFile", {**edit, "expiresAt": past})[0] == 422, "a past expiry is refused")
                future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
                check(owner("content_tools", "ownerUpdateFile", {**edit, "expiresAt": future})[0] == 200
                      and not visitor("content_tools", "publicFile", token="fileexpired00001")[1].get("unavailable"), "a new expiry opens it again")

                # Temporary pages: one key per network, old files released.
                def upload(agent):
                    boundary = uuid.uuid4().hex
                    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.html"\r\n'
                            f"Content-Type: text/html\r\n\r\n<!doctype html><html><body>x</body></html>\r\n--{boundary}--\r\n").encode()
                    return visitor("html_uploader", "uploadPage", raw=body, headers={
                        "Content-Type": "multipart/form-data; boundary=" + boundary, "User-Agent": agent, "X-Forwarded-For": agent})

                check(upload("198.51.100.1")[0] == 200 and upload("198.51.100.2")[0] == 200, "pages can be uploaded")
                pages = stored("html_uploader/store.json")["pages"]
                keys = {page["uploaderKey"] for page in pages.values() if page.get("uploaderKey")}
                check(len(keys) == 1, "request headers do not change who is counted", keys)
                left = {path.name[:3] for path in Path(directory, "storage/html_uploader/pages").glob("*.html")}
                check("old" not in left and "rec" in left and pages["hp-old"]["purgedAt"], "only long-expired files are released", left)
                pages.update({f"hp-x{n}": {**next(p for p in pages.values() if p.get("uploaderKey")), "id": f"hp-x{n}", "token": f"extra{n:012d}"}
                              for n in range(38)})
                Path(directory, "storage/html_uploader/store.json").write_text(json.dumps({"schemaVersion": 1, "pages": pages}), encoding="utf-8")
                check(upload("198.51.100.3")[0] == 429, "the daily limit holds")
            finally:
                server.terminate()
                server.wait(timeout=10)


if __name__ == "__main__":
    main()
    print("Shop and link checks passed.")
