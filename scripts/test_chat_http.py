#!/usr/bin/env python3
"""Messenger rules over HTTP on an isolated store with synthetic users (no network, no real data)."""
from __future__ import annotations

import http.cookiejar
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHP = os.environ.get("PHP_BIN", "php")
SEED = r"""<?php
require $argv[1] . '/public_html/api/auth_store.php';
$hash = password_hash('fixture', PASSWORD_BCRYPT, ['cost' => 4]);
$store = dent_auth_store_seed_payload();
$owner = dent_owner_student_number();
$make = static fn(string $n, string $name, string $role, string $cohort): array => [
    'studentNumber' => $n, 'name' => $name, 'passwordHash' => $hash, 'role' => $role, 'cohortKey' => $cohort,
    'phoneNumber' => '09120000000', 'phoneVerifiedAt' => dent_iso_now(), 'phoneLoginEnabled' => true];
$store['users'] = [$owner => $make($owner, 'مالک', 'owner', 'dentistry-1402')];
foreach (['49900000001' => 'student', '49900000002' => 'student', '49900000003' => 'student', '49900000004' => 'student', '49900000009' => 'representative'] as $n => $role) {
    $store['users'][(string) $n] = $make((string) $n, 'کاربر ' . $n, $role, 'dentistry-1402');
}
$store['users']['49800000001'] = $make('49800000001', 'ورودی دیگر', 'student', 'dentistry-1403');
dent_write_auth_store_payload($store);
"""


class Client:
    def __init__(self, base: str, number: str):
        self.base = base
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        status, payload = self.call("/api/auth_api.php", "login", {"studentNumber": number, "password": "fixture"})
        assert status == 200 and payload["success"], payload

    def raw(self, path: str, query: dict, body: bytes | None = None, headers: dict | None = None):
        req = urllib.request.Request(self.base + path + "?" + urllib.parse.urlencode(query), data=body, headers=headers or {})
        try:
            with self.opener.open(req, timeout=20) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()

    def call(self, path: str, action: str, fields: dict | None = None, query: dict | None = None):
        body = None if fields is None else urllib.parse.urlencode(fields).encode()
        status, _headers, data = self.raw(path, {"action": action, **(query or {})}, body)
        return status, json.loads(data)

    def get(self, action: str, **query):
        return self.call("/chat/chat_api.php", action, None, query)

    def post(self, action: str, **fields):
        return self.call("/chat/chat_api.php", action, fields)

    def upload(self, name: str, content: bytes, conversation: str = "class-main"):
        boundary = "fixtureboundary"
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"conversationId\"\r\n\r\n{conversation}\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
        status, _headers, data = self.raw("/chat/chat_api.php", {"action": "uploadAttachment"}, body,
                                          {"Content-Type": f"multipart/form-data; boundary={boundary}"})
        return status, json.loads(data)


def ok(condition: bool, label: str, detail: object = "") -> None:
    if not condition:
        raise AssertionError(f"{label}: {detail}")
    print("PASS:", label)


def main() -> int:
    data = Path(tempfile.mkdtemp(prefix="dent-chat-http-"))
    env = {**os.environ, "DENT_STORAGE_ROOT": str(data / "storage"), "DENT_SERVER_ONLY_ROOT": str(data / "server-only"),
           "DENT_SESSION_SAVE_PATH": str(data / "sessions"), "PHP_CLI_SERVER_WORKERS": "3"}
    for name in ("storage", "server-only", "sessions"):
        (data / name).mkdir()
    (data / "seed.php").write_text(SEED, encoding="utf-8")
    subprocess.run([PHP, str(data / "seed.php"), str(ROOT)], env=env, check=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen([PHP, "-S", f"127.0.0.1:{port}", "-t", str(ROOT / "public_html")],
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    base = f"http://127.0.0.1:{port}"
    store_path = data / "storage/chat/store.json"
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.05)
        a, b, c, d = (Client(base, "4990000000" + n) for n in "1234")
        rep = Client(base, "49900000009")

        first = a.post("send", conversationId="class-main", text="پیام اول")[1]["message"]
        for client in (a, b, c, d, rep):
            client.get("sync", full="1", limit="40")
        a.post("send", conversationId="class-main", text="پیام دوم")
        b.get("sync", full="1")
        before = store_path.stat()
        window = b.get("sync", full="1", limit="40")[1]
        page = window["messagePage"]
        cursor = {"sinceId": page["latestMessageId"], "windowFrom": page["windowFrom"], "windowVersion": page["windowVersion"], "conversationId": "class-main"}
        for client in (a, b, c):
            client.get("navSummary")
            client.get("activePolls")
        idle = b.get("sync", **cursor)[1]
        after = store_path.stat()
        ok((before.st_ino, before.st_mtime_ns) == (after.st_ino, after.st_mtime_ns), "reading and polling do not rewrite the message store")
        ok(idle["messages"] == [] and idle["messagePage"]["windowRefresh"] is False, "an unchanged thread sends no messages")

        a.post("edit", conversationId="class-main", id=first["id"], text="پیام اول، اصلاح‌شده")
        seen = b.get("sync", **cursor)[1]
        ok(seen["messagePage"]["windowRefresh"] is True and seen["messages"][0]["text"] == "پیام اول، اصلاح‌شده", "an edit reaches an open thread", seen["messagePage"])
        cursor["windowVersion"] = seen["messagePage"]["windowVersion"]
        a.post("react", conversationId="class-main", messageId=first["id"], emoji="👍")
        seen = b.get("sync", **cursor)[1]
        ok(seen["messagePage"]["windowRefresh"] is True and seen["messages"][0]["reactions"], "a reaction reaches an open thread")
        cursor["windowVersion"] = seen["messagePage"]["windowVersion"]
        extra = a.post("send", conversationId="class-main", text="موقت")[1]["message"]
        seen = b.get("sync", **cursor)[1]
        ok([m["id"] for m in seen["messages"]] == [extra["id"]] and not seen["messagePage"]["windowRefresh"], "a new message arrives alone")
        cursor.update(sinceId=extra["id"], windowVersion=seen["messagePage"]["windowVersion"])
        a.post("delete", conversationId="class-main", id=extra["id"])
        seen = b.get("sync", **cursor)[1]
        ok(seen["messagePage"]["windowRefresh"] and extra["id"] not in [m["id"] for m in seen["messages"]], "a deletion reaches an open thread")

        ok(rep.post("edit", conversationId="class-main", id=first["id"], text="تغییر")[0] == 403, "a manager cannot rewrite another person's message")
        ok(rep.post("delete", conversationId="class-main", id=first["id"])[0] == 200, "a manager can still remove a message")

        b.post("markRead", conversationId="class-main")
        ok(b.get("navSummary")[1]["summary"]["unreadCount"] == 0, "thread is read")
        changed = b.post("markUnread", conversationId="class-main")[1]
        ok(changed["conversation"]["unreadCount"] == 1, "a read thread can be marked unread", changed["conversation"]["unreadCount"])

        group = a.post("createGroup", title="گروه کوچک", members=json.dumps(["49900000002", "49900000009"]))[1]["conversationId"]
        rep.post("setReactionMode", conversationId=group, mode="none", reactionMode="none")
        note = a.post("send", conversationId=group, text="سلام گروه")[1]["message"]
        ok(b.post("react", conversationId=group, messageId=note["id"], emoji="👍")[0] == 403, "the group's reaction setting is enforced")
        poll = rep.post("createPoll", question="کدام روز؟", options=json.dumps(["شنبه", "یکشنبه"]), conversationId=group)[1]
        poll_id = poll["poll"]["id"]
        ok("/chat/" not in poll["message"]["text"], "a poll message carries no bare link")
        ok(b.get("poll", pollId=poll_id)[0] == 200, "a member opens the group's poll")
        ok(c.get("poll", pollId=poll_id)[0] == 403 and c.post("votePoll", pollId=poll_id, optionIds="[]")[0] == 403, "a private group's poll is closed to other students")
        shared = rep.post("createPoll", question="برای همه", options=json.dumps(["بله", "خیر"]), conversationId="class-main", audience="all-users")[1]
        ok(any(p["id"] == shared["poll"]["id"] for p in c.get("activePolls")[1]["polls"]), "a class poll is listed for everyone")
        rep.post("delete", conversationId="class-main", id=shared["message"]["id"])
        ok(c.get("activePolls")[1]["polls"] == [], "a poll whose message was removed is no longer active")

        codes = [c.post("send", conversationId="class-main", text=f"پیام {i}")[0] for i in range(10)]
        ok(codes[:8] == [200] * 8 and codes[-1] == 429, "too many messages in a row have to wait", codes)

        directory = c.get("directory")[1]["users"]
        ok(len(directory) == 6 and all("phone" not in u and "disNumber" not in u for u in directory), "the directory shows names, not contact records", directory[0].keys())
        ok(a.post("startDirect", peerStudentNumber="49800000001")[0] == 422, "a private message to another cohort is refused, not lost")
        dm = a.post("startDirect", peerStudentNumber="49900000002")[1]["conversationId"]
        a.post("send", conversationId=dm, text="خصوصی")
        a.post("startDirect", peerStudentNumber="49900000002", temporary="1")
        ok(len(a.get("sync", conversationId=dm, full="1")[1]["messages"]) == 1, "an existing private chat is never turned into a temporary one")

        page_like = "<!doctype html><html><body>x</body></html>".encode()
        ok(a.upload("page.bin", page_like)[0] == 422, "a web page is not accepted as an attachment")
        ok(a.upload("drawing.png", b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"></svg>')[0] == 422, "a vector drawing is not accepted as a picture")
        status, up = a.upload("جزوه‌ی پروتز " + "ب" * 200 + ".txt", ("متن ساده " * 50).encode())
        ok(status == 200 and up["attachment"]["name"].endswith(".txt"), "a long file name keeps its extension", up)
        media = {"action": "media", "attachmentId": up["attachment"]["id"]}
        status, headers, whole = a.raw("/chat/chat_api.php", media)
        ok(status == 200 and headers.get("X-Content-Type-Options") == "nosniff" and headers.get("Accept-Ranges") == "bytes", "files are sent with a fixed type", headers)
        status, headers, part = a.raw("/chat/chat_api.php", media, headers={"Range": "bytes=10-19"})
        ok(status == 206 and part == whole[10:20] and headers["Content-Range"] == f"bytes 10-19/{len(whole)}", "a player can ask for part of a file", headers)
        ok(a.raw("/chat/chat_api.php", media, headers={"Range": "bytes=999999-"})[0] == 416, "an impossible part is refused")
        status, headers, _ = a.raw("/chat/chat_api.php", {**media, "download": "1"})
        ok("filename*=UTF-8''" in headers["Content-Disposition"] and "%25" not in headers["Content-Disposition"], "downloads keep a readable Persian name")
        status, up = a.upload("data.xml", b"<?xml version='1.0'?><a/>")
        if status == 200:
            headers = a.raw("/chat/chat_api.php", {"action": "media", "attachmentId": up["attachment"]["id"]})[1]
            ok(headers["Content-Disposition"].startswith("attachment"), "other documents are downloaded, not opened")
        print("Messenger HTTP checks passed.")
        return 0
    finally:
        try:
            os.killpg(server.pid, 15)
        except ProcessLookupError:
            pass
        server.wait(timeout=10)
        shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
