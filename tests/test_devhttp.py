"""The developer HTTP bridge answers bad requests with an error instead of hanging or crashing a handler."""
import gzip
import http.client
import json
import shutil
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from skillcheck.service.api import Service
from skillcheck.service.devhttp import BroadcastChannel, make_handler


class DevHttpTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="skillcheck-http-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        channel = BroadcastChannel()
        service = Service(channel, home=tmp / "home", makers=[])
        self.addCleanup(service.store.close)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(service, channel, "secret"))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, headers: dict, body: bytes = b"") -> int:
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        conn.putrequest("POST", "/rpc")
        for k, v in headers.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        status = conn.getresponse().status
        conn.close()
        return status

    def test_a_negative_length_is_a_bad_request_not_a_hang(self):
        self.assertEqual(self.post({"X-Skillcheck-Token": "secret", "Content-Length": "-1"}), 400)

    def test_a_non_ascii_token_is_refused(self):
        self.assertEqual(self.post({"X-Skillcheck-Token": "s\u00e9cret".encode("utf-8").decode("latin-1"),
                                    "Content-Length": "0"}), 403)

    def test_the_right_token_works(self):
        body = b'{"id": 1, "method": "app.info", "params": {}}'
        self.assertEqual(self.post({"X-Skillcheck-Token": "secret", "Content-Length": str(len(body))}, body), 200)

    def reply(self, accept: str | None) -> tuple[http.client.HTTPResponse, bytes]:
        body = b'{"id": 1, "method": "app.info", "params": {}}'
        headers = {"X-Skillcheck-Token": "secret", "Content-Length": str(len(body))}
        if accept is not None:
            headers["Accept-Encoding"] = accept
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", "/rpc", body, headers)
        res = conn.getresponse()
        return res, res.read()

    def test_replies_are_compressed_for_a_client_that_accepts_it(self):
        # Avast's Web Shield on Matt's PC resets local replies past about 255 KB; compressed, the biggest
        # (the skills inventory, 311 KB) is 49 KB. Browsers always accept gzip.
        res, data = self.reply("gzip, deflate, br, zstd")
        self.assertEqual(res.getheader("Content-Encoding"), "gzip")
        self.assertEqual(int(res.getheader("Content-Length", "")), len(data))
        self.assertIn("result", json.loads(gzip.decompress(data)))

    def test_replies_stay_plain_for_a_client_that_does_not_accept_gzip(self):
        for accept in (None, "identity", "br", "gzip;q=0", "gzip; q=0.0", "gzip;q=oops"):
            with self.subTest(accept=accept):
                res, data = self.reply(accept)
                self.assertIsNone(res.getheader("Content-Encoding"))
                self.assertIn("result", json.loads(data))


if __name__ == "__main__":
    unittest.main()
