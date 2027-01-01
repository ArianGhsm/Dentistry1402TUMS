from __future__ import annotations

import http.client
import json
import os
import socket
import unittest
from unittest.mock import patch

from dent_bot.site_api import SiteApiClient, SiteApiError

URL = "https://site.example.test/api/bot_api.php?action=service"
SECRET = bytes.fromhex("11" * 32)


class FakeResponse:
    def __init__(self, status: int, body: bytes, *, will_close: bool = False) -> None:
        self.status = status
        self._body = body
        self.will_close = will_close
        self._done = False

    def read(self, _limit: int = -1) -> bytes:
        if self._done:
            return b""
        self._done = True
        return self._body

    def isclosed(self) -> bool:
        return self._done


class FakeConnection:
    def __init__(self, script: list) -> None:
        self.script = script
        self.sent: list[tuple[str, str, bytes, dict]] = []
        self.closed = False
        self.sock = None
        self.timeout = None

    def request(self, method, path, body=None, headers=None):
        self.sent.append((method, path, body, dict(headers or {})))
        step = self.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        self._next = step

    def getresponse(self):
        return self._next

    def close(self):
        self.closed = True


class Factory:
    def __init__(self, *scripts: list) -> None:
        self.scripts = list(scripts)
        self.connections: list[FakeConnection] = []

    def __call__(self, _timeout):
        connection = FakeConnection(self.scripts.pop(0))
        self.connections.append(connection)
        return connection


def ok(body: dict | None = None, **kwargs) -> FakeResponse:
    return FakeResponse(200, json.dumps({"success": True, **(body or {})}).encode(), **kwargs)


class SiteApiKeepAliveTests(unittest.TestCase):
    def client(self, factory: Factory) -> SiteApiClient:
        return SiteApiClient(URL, SECRET, platform="telegram", keep_alive=True, connection_factory=factory)

    def test_connection_is_reused_between_requests(self) -> None:
        factory = Factory([ok({"n": 1}), ok({"n": 2})])
        client = self.client(factory)
        self.assertEqual(client.account(1)["n"], 1)
        self.assertEqual(client.account(2)["n"], 2)
        self.assertEqual(len(factory.connections), 1)
        method, path, _body, headers = factory.connections[0].sent[0]
        self.assertEqual((method, path), ("POST", "/api/bot_api.php?action=service"))
        self.assertEqual(headers["Connection"], "keep-alive")

    def test_stale_idle_socket_resends_identical_signed_request_once(self) -> None:
        factory = Factory([ok(), http.client.RemoteDisconnected("idle close")], [ok({"linked": True})])
        client = self.client(factory)
        client.account(1)
        self.assertTrue(client.account(7)["linked"])
        first, second = factory.connections[0].sent[1], factory.connections[1].sent[0]
        self.assertEqual(first[2], second[2])
        self.assertEqual(first[3]["X-Dent-Nonce"], second[3]["X-Dent-Nonce"])
        self.assertEqual(first[3]["X-Dent-Signature"], second[3]["X-Dent-Signature"])
        self.assertTrue(factory.connections[0].closed)

    def test_replay_rejection_after_stale_socket_is_reported_as_unknown_outcome(self) -> None:
        conflict = FakeResponse(409, json.dumps({"success": False, "error": "تکراری"}).encode())
        factory = Factory([ok(), ConnectionResetError("reset")], [conflict])
        client = self.client(factory)
        client.account(1)
        with self.assertRaises(SiteApiError) as raised:
            client.account(5)
        self.assertEqual(raised.exception.code, "SITE_OUTCOME_UNKNOWN")
        self.assertEqual(sum(len(c.sent) for c in factory.connections), 3)

    def test_fresh_connection_failure_is_never_resent(self) -> None:
        factory = Factory([ConnectionResetError("reset")])
        client = self.client(factory)
        with self.assertRaises(SiteApiError) as raised:
            client.account(1)
        self.assertEqual(raised.exception.code, "SITE_OUTCOME_UNKNOWN")
        self.assertEqual(len(factory.connections), 1)
        self.assertEqual(len(factory.connections[0].sent), 1)

    def test_timeout_is_never_resent(self) -> None:
        factory = Factory([ok(), socket.timeout("slow")])
        client = self.client(factory)
        client.account(1)
        with self.assertRaises(SiteApiError) as raised:
            client.account(2)
        self.assertEqual(raised.exception.code, "SITE_UNAVAILABLE")
        self.assertEqual(len(factory.connections), 1)
        self.assertTrue(factory.connections[0].closed)

    def test_server_requested_close_is_not_reused(self) -> None:
        factory = Factory([ok(will_close=True)], [ok()])
        client = self.client(factory)
        client.account(1)
        client.account(2)
        self.assertEqual(len(factory.connections), 2)
        self.assertTrue(factory.connections[0].closed)

    def test_site_error_status_is_returned_without_retry(self) -> None:
        denied = FakeResponse(403, json.dumps({"success": False, "error": "x", "code": "DENIED"}).encode())
        factory = Factory([denied])
        client = self.client(factory)
        with self.assertRaises(SiteApiError) as raised:
            client.account(1)
        self.assertEqual(raised.exception.code, "DENIED")
        self.assertEqual(len(factory.connections[0].sent), 1)

    def test_keep_alive_is_opt_in_from_environment(self) -> None:
        with patch.dict(os.environ, {"DENT_BOT_SITE_KEEPALIVE": "1"}):
            self.assertIsNotNone(SiteApiClient(URL, SECRET, platform="telegram")._pool)
        with patch.dict(os.environ, {"DENT_BOT_SITE_KEEPALIVE": ""}):
            self.assertIsNone(SiteApiClient(URL, SECRET, platform="telegram")._pool)


if __name__ == "__main__":
    unittest.main()
