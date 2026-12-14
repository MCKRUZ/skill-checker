"""The developer HTTP bridge answers bad requests with an error instead of hanging or crashing a handler."""
import http.client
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


if __name__ == "__main__":
    unittest.main()
