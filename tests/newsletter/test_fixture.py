"""Synthetic image fixture protocol and actual PNG validity; stdlib only."""

import base64
import json
import struct
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from http.server import HTTPServer

from fixture import Handler, PNG


class FixtureImageTests(unittest.TestCase):
    def test_inline_png_and_request_validation(self):
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        before = Handler.image_requests
        payload = {"model": "synthetic-smoke-image", "size": "1536x1024", "n": 1,
                   "prompt": "SYNTHETIC SMOKE STORY"}
        try:
            for changes, key, status in (({}, "wrong", 401), ({"model": "wrong"}, "smoke-image-key", 400),
                                          ({"size": "wrong"}, "smoke-image-key", 400),
                                          ({"response_format": "b64_json"}, "smoke-image-key", 400),
                                         ({}, "smoke-image-key", 200)):
                request = urllib.request.Request(
                    f"http://127.0.0.1:{server.server_port}/v1/images/generations",
                    data=json.dumps(payload | changes).encode(),
                    headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
                try:
                    response = urllib.request.urlopen(request, timeout=5)
                except urllib.error.HTTPError as error:
                    response = error
                with response:
                    self.assertEqual(response.status, status)
                    if status == 200:
                        self.assertEqual(base64.b64decode(json.load(response)["data"][0]["b64_json"], validate=True), PNG)
            self.assertEqual(Handler.image_requests, before + 5)
            self.assertEqual(PNG[:8], b"\x89PNG\r\n\x1a\n")
            offset, pixels, chunks = 8, b"", []
            while offset < len(PNG):
                length = struct.unpack(">I", PNG[offset:offset + 4])[0]
                kind = PNG[offset + 4:offset + 8]
                data = PNG[offset + 8:offset + 8 + length]
                crc = struct.unpack(">I", PNG[offset + 8 + length:offset + 12 + length])[0]
                self.assertEqual(zlib.crc32(kind + data), crc)
                chunks.append(kind)
                if kind == b"IHDR":
                    self.assertEqual(struct.unpack(">II", data[:8]), (1, 1))
                if kind == b"IDAT":
                    pixels += data
                offset += length + 12
            self.assertEqual(chunks, [b"IHDR", b"IDAT", b"IEND"])
            self.assertEqual(len(zlib.decompress(pixels)), 3)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
            Handler.image_requests = before
