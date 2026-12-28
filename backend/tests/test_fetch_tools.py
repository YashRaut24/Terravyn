import socket
import unittest
from unittest.mock import patch

import httpx
from pydantic import ValidationError
from backend.services.fetch_tools import FetchPageInput, fetch_page


class FetchPageInputTests(unittest.TestCase):
    def test_requires_http_or_https_url(self):
        for url in ("", "ftp://example.com", "/relative/path"):
            with self.subTest(url=url):
                with self.assertRaises(ValidationError):
                    FetchPageInput(url=url)

    def test_validates_output_length_and_extra_fields(self):
        for max_chars in (0, 1001):
            with self.subTest(max_chars=max_chars):
                with self.assertRaises(ValidationError):
                    FetchPageInput(url="https://example.com", max_chars=max_chars)

        with self.assertRaises(ValidationError):
            FetchPageInput(url="https://example.com", timeout=1)


class _FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.sent_requests = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def build_request(self, method, url, headers):
        return httpx.Request(method, url, headers=headers)

    def send(self, request, stream):
        self.sent_requests.append(request)
        return next(self.responses)


def _response(content: bytes, content_type: str = "text/html; charset=utf-8"):
    return httpx.Response(
        200,
        headers={"content-type": content_type},
        content=content,
        request=httpx.Request("GET", "https://example.com"),
    )


class FetchPageTests(unittest.TestCase):
    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_cleans_html_and_trims_text(self, client_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        client = _FakeClient(
            [
                _response(
                    b"<html><head><title> Example   Page </title>"
                    b"<script>secret()</script></head><body>"
                    b"<h1>Hello</h1><p>World &amp; more text</p>"
                    b"<style>hidden</style></body></html>"
                )
            ]
        )
        client_factory.return_value = client

        result = fetch_page(FetchPageInput(url="https://example.com/path", max_chars=11))

        self.assertEqual(result["title"], "Example Page")
        self.assertEqual(result["text"], "Hello World")
        self.assertEqual(result["url"], "https://example.com/path")
        self.assertEqual(client.sent_requests[0].url.host, "93.184.216.34")
        self.assertEqual(client.sent_requests[0].headers["host"], "example.com")
        self.assertEqual(
            client.sent_requests[0].extensions["sni_hostname"],
            b"example.com",
        )
        getaddrinfo.assert_called_once()

    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_handles_unclosed_title_tag(self, client_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        client_factory.return_value = _FakeClient(
            [_response(b"<title>Example<body><p>Readable body</p>")]
        )

        result = fetch_page(FetchPageInput(url="https://example.com"))

        self.assertEqual(result["title"], "Example")
        self.assertEqual(result["text"], "Readable body")

    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_rejects_private_dns_results_before_request(self, client_factory, getaddrinfo):
        getaddrinfo.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]

        with self.assertRaisesRegex(ValueError, "public IP"):
            fetch_page(FetchPageInput(url="https://example.com"))

        client_factory.assert_called_once()
        client_factory.return_value.__enter__.return_value.send.assert_not_called()

    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_revalidates_redirect_destination(self, client_factory, getaddrinfo):
        getaddrinfo.side_effect = [
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
            [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.2", 443))],
        ]
        redirect = httpx.Response(
            302,
            headers={"location": "https://internal.example/"},
            request=httpx.Request("GET", "https://example.com"),
        )
        client = _FakeClient([redirect])
        client_factory.return_value = client

        with self.assertRaisesRegex(ValueError, "public IP"):
            fetch_page(FetchPageInput(url="https://example.com"))

        self.assertEqual(len(client.sent_requests), 1)

    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_rejects_non_text_content(self, client_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        client_factory.return_value = _FakeClient([_response(b"\x89PNG", "image/png")])

        with self.assertRaisesRegex(ValueError, "Unsupported page content type"):
            fetch_page(FetchPageInput(url="https://example.com/image.png"))

    @patch("backend.services.fetch_tools.socket.getaddrinfo")
    @patch("backend.services.fetch_tools.httpx.Client")
    def test_handles_malformed_content_length_header(self, client_factory, getaddrinfo):
        getaddrinfo.return_value = [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))
        ]
        response = httpx.Response(
            200,
            headers={
                "content-type": "text/plain; charset=utf-8",
                "content-length": "not-a-number",
            },
            content=b"Safe plain text body",
            request=httpx.Request("GET", "https://example.com"),
        )
        client_factory.return_value = _FakeClient([response])

        result = fetch_page(FetchPageInput(url="https://example.com/note.txt"))
        self.assertEqual(result["text"], "Safe plain text body")


if __name__ == "__main__":
    unittest.main()
