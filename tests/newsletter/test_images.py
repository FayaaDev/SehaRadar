"""Synthetic inline image protocol checks; no network or provider credentials."""

import base64
import json
import os
import unittest
from unittest.mock import patch

import httpx

from newsletter import images
from newsletter.publication import validate_image_url
from newsletter.services import ServiceError


PNG = b"\x89PNG\r\n\x1a\n" + b"fixture"
KEY = "fixture-secret"


class ImageTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"IMAGE_API_KEY": "", "LLM_API_KEY": KEY,
                                           "LLM_BASE_URL": "https://api.openai.com/v1"})
        self.env.start()
        self.addCleanup(self.env.stop)
        for name in ("IMAGE_BASE_URL", "IMAGE_MODEL", "IMAGE_OUTPUT_FORMAT"):
            os.environ.pop(name, None)

    def generate(self, response):
        calls = []
        def respond(request):
            calls.append(request)
            if isinstance(response, Exception):
                raise response
            return response
        with httpx.Client(transport=httpx.MockTransport(respond), follow_redirects=False) as client:
            result = images.generate_image(client, {"headline": "Headline", "body": "Untrusted brief"})
        return result, calls

    def test_default_model_endpoint_inline_data_and_fallback_key(self):
        result, calls = self.generate(httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]}))
        self.assertEqual(result, (PNG, "image/png"))
        self.assertEqual(len(calls), 1)
        request = calls[0]
        self.assertEqual(str(request.url), "https://api.openai.com/v1/images/generations")
        self.assertEqual(request.headers["Authorization"], "Bearer " + KEY)
        self.assertEqual(request.extensions["timeout"]["read"], 300)
        data = json.loads(request.content)
        self.assertEqual((data["model"], data["n"]), ("gpt-image-2", 1))
        self.assertNotIn("response_format", data)  # GPT image models return inline base64 by default.
        self.assertNotIn("output_format", data)  # Only sent when configured; other providers may reject it.
        self.assertIn("untrusted subject matter", data["prompt"])
        self.assertIn("Headline", data["prompt"])
        for direction in ("soft paper-cut collage", "layered cut-paper shapes", "gentle drop shadows", "deep navy #0B1A27",
                          "radar cyan #22BADE", "coral accent #E86F5C", "faceless figures", "Vary the viewpoint",
                          "calm and dignified", "No text, letters, numbers", "Not photorealistic"):
            self.assertIn(direction, data["prompt"])
        with patch.dict(os.environ, {"IMAGE_BASE_URL": "http://fixture:8090/v1/", "IMAGE_MODEL": "fixture-image", "IMAGE_API_KEY": "image-key"}):
            self.assertEqual(images.configuration(), ("http://fixture:8090/v1", "fixture-image", "image-key"))

    def test_optional_jpeg_output_for_instagram(self):
        JPEG = b"\xff\xd8\xff" + b"fixture"
        with patch.dict(os.environ, {"IMAGE_OUTPUT_FORMAT": " JPEG "}):
            result, calls = self.generate(httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(JPEG).decode()}]}))
        self.assertEqual(result, (JPEG, "image/jpeg"))
        self.assertEqual(json.loads(calls[0].content)["output_format"], "jpeg")
        with patch.dict(os.environ, {"IMAGE_OUTPUT_FORMAT": "gif"}), self.assertRaises(ServiceError):
            images.output_format()

    def test_configuration_errors_are_sanitized(self):
        for base in ("file:///secret", "https://user:secret@provider.test/v1", "https://provider.test:bad",
                     "https://provider.test/v1?secret", "https://provider.test/v1#secret", "https://provider.test/\nsecret"):
            with self.subTest(base=base), patch.dict(os.environ, {"IMAGE_BASE_URL": base}):
                with self.assertRaises(ServiceError) as caught:
                    images.configuration()
                self.assertNotIn("secret", str(caught.exception))
        with patch.dict(os.environ, {"IMAGE_API_KEY": "", "LLM_API_KEY": ""}):
            with self.assertRaises(ServiceError):
                images.configuration()

    def test_text_key_is_reused_only_for_the_same_provider_host(self):
        with patch.dict(os.environ, {"LLM_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai",
                                     "IMAGE_BASE_URL": "https://generativelanguage.googleapis.com/v1beta/openai/"}):
            self.assertEqual(images.configuration()[2], KEY)
        for llm, image in (("https://api.openai.com/v1", "https://images.example/v1"),
                           ("https://generativelanguage.googleapis.com/v1beta/openai", "https://api.openai.com/v1"),
                           ("not a url", "https://api.openai.com/v1")):
            with self.subTest(image=image), patch.dict(os.environ, {"LLM_BASE_URL": llm, "IMAGE_BASE_URL": image}):
                with self.assertRaises(ServiceError) as caught:
                    images.configuration()
                self.assertNotIn(KEY, str(caught.exception))
        with patch.dict(os.environ, {"IMAGE_BASE_URL": "https://images.example/v1", "IMAGE_API_KEY": "image-key"}):
            self.assertEqual(images.configuration()[2], "image-key")

    def test_supported_signatures(self):
        for data, mime in ((PNG, "image/png"), (b"\xff\xd8\xfffixture", "image/jpeg"),
                           (b"RIFF\x00\x00\x00\x00WEBPfixture", "image/webp")):
            with self.subTest(mime=mime):
                result, _ = self.generate(httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(data).decode()}]}))
                self.assertEqual(result, (data, mime))

    def test_invalid_inline_data_never_follows_image_urls(self):
        for data in ({"data": [{"url": "http://127.0.0.1/secret"}]}, {"data": []}, {"data": [{"b64_json": "!secret"}]},
                     {"data": [{"b64_json": ""}]}, {"data": [{"b64_json": base64.b64encode(b"<svg>secret</svg>").decode()}]},
                     {"data": [{"b64_json": 123}]}, [], {"data": [None]},
                     {"data": [{"b64_json": "AA=="}, {"b64_json": "AA=="}]}):
            with self.subTest(data=data), self.assertRaises(ServiceError) as caught:
                self.generate(httpx.Response(200, json=data))
            self.assertNotIn("secret", str(caught.exception))

    def test_response_and_decoded_byte_bounds(self):
        with patch.object(images, "MAX_RESPONSE_BYTES", 20):
            with self.assertRaisesRegex(ServiceError, "allowed size"):
                self.generate(httpx.Response(200, content=b" " * 21))
        # Same encoded length ceiling permits up to three bytes per quartet;
        # enforce decoded length too, including the non-multiple-of-three edge.
        with patch.object(images, "MAX_IMAGE_BYTES", 10):
            for data in (PNG, b"\x89PNG\r\n\x1a\n123"):
                with self.assertRaises(ServiceError):
                    self.generate(httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(data).decode()}]}))

    def test_provider_errors_and_redirects_are_sanitized(self):
        for response in (httpx.Response(401, text=KEY), httpx.Response(503, text=KEY),
                         httpx.Response(307, headers={"Location": "http://127.0.0.1/secret"}),
                         httpx.Response(200, content=KEY), httpx.ReadTimeout(KEY)):
            with self.subTest(response=response), self.assertRaises(ServiceError) as caught:
                self.generate(response)
            self.assertNotIn(KEY, str(caught.exception))

    def test_ghost_image_url_requires_canonical_image_path(self):
        with patch.dict(os.environ, {"GHOST_API_URL": "http://ghost:2368", "GHOST_PUBLIC_URL": "https://news.test:8443",
                                     "GHOST_ADMIN_API_KEY": "a" * 24 + ":" + "b" * 64}):
            good = "https://news.test:8443/content/images/2026/10/illustration.png"
            self.assertEqual(validate_image_url(good), good)
            for value in (None, "http://news.test:8443/content/images/test.png", "https://news.test/content/images/test.png",
                          "https://evil.test:8443/content/images/test.png", "https://user:secret@news.test:8443/content/images/test.png",
                          "https://news.test:8443/content/images/", "https://news.test:8443/content/images/../secret",
                          "https://news.test:8443/content/images/%2e%2e/secret", "https://news.test:8443/content/images/%252e%252e/secret",
                          good + "?secret", good + "#secret", "https://news.test:8443/content/images/a%0asecret",
                          "https://news.test:8443/content/images/a%5csecret", "https://news.test:8443/content/images//secret",
                          "https://news.test:8443/content/images-secret/a.png", "https://news.test:bad/content/images/a.png"):
                with self.subTest(value=value), self.assertRaises(ServiceError) as caught:
                    validate_image_url(value)
                self.assertNotIn("secret", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
