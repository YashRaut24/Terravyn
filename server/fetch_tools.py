import ipaddress
import re
import socket
from contextlib import closing
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_RESPONSE_BYTES = 1_000_000
MAX_RETURNED_CHARS = 1000
MAX_REDIRECTS = 5
REQUEST_TIMEOUT_SECONDS = 15.0
BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".test")
SKIPPED_HTML_TAGS = {
    "iframe",
    "noscript",
    "object",
    "script",
    "style",
    "svg",
    "template",
}
UNTERMINATED_TITLE_BOUNDARY = re.compile(r"<(?:body|h[1-6]|p)\b", re.IGNORECASE)
TITLE_START = re.compile(r"<title\b[^>]*>", re.IGNORECASE)


class FetchPageInput(BaseModel):
    """Input for fetching and extracting readable text from a public web page."""

    model_config = ConfigDict(
        extra="forbid",
        strict=True,
        str_strip_whitespace=True,
    )

    url: str = Field(
        min_length=1,
        max_length=2048,
        description="Public HTTP or HTTPS page URL to fetch.",
    )
    max_chars: int = Field(
        default=500,
        ge=1,
        le=MAX_RETURNED_CHARS,
        description="Maximum number of cleaned text characters to return.",
    )

    @field_validator("url")
    @classmethod
    def require_http_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("url must be an absolute HTTP or HTTPS URL")
        return value


class _ReadableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []
        self._skip_depth = 0
        self._in_title = False

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if self._in_title and tag in {"body", "h1", "h2", "h3", "p"}:
            self._in_title = False
        if tag in SKIPPED_HTML_TAGS:
            self._skip_depth += 1
        elif tag == "title" and self._skip_depth == 0:
            self._in_title = True
        elif tag in {"br", "dd", "div", "dt", "h1", "h2", "h3", "li", "p", "tr"}:
            self.text_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in SKIPPED_HTML_TAGS and self._skip_depth:
            self._skip_depth -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in {"br", "dd", "div", "dt", "h1", "h2", "h3", "li", "p", "tr"}:
            self.text_parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth:
            return
        if self._in_title:
            self.title_parts.append(data)
        else:
            self.text_parts.append(data)


def _validate_public_url(url: str) -> tuple[str, str, str]:
    try:
        parsed = urlsplit(url)
        scheme = parsed.scheme.lower()
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid page URL") from exc

    if scheme not in {"http", "https"} or not hostname:
        raise ValueError("Only absolute HTTP and HTTPS URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("URLs containing credentials are not allowed")
    expected_port = 443 if scheme == "https" else 80
    if port is not None and port != expected_port:
        raise ValueError("Only the standard HTTP and HTTPS ports are allowed")

    hostname = hostname.rstrip(".").lower()
    if hostname == "localhost" or hostname.endswith(BLOCKED_HOST_SUFFIXES):
        raise ValueError("Local and internal hostnames are not allowed")

    try:
        literal_address = ipaddress.ip_address(hostname)
    except ValueError:
        try:
            addresses = {
                ipaddress.ip_address(result[4][0])
                for result in socket.getaddrinfo(
                    hostname,
                    port or expected_port,
                    type=socket.SOCK_STREAM,
                )
            }
        except OSError as exc:
            raise RuntimeError(f"Could not resolve page host {hostname!r}") from exc
        if not addresses:
            raise RuntimeError(f"Could not resolve page host {hostname!r}")
    else:
        addresses = {literal_address}

    if any(not address.is_global for address in addresses):
        raise ValueError("URLs must resolve only to public IP addresses")

    address = min(addresses, key=lambda item: (item.version, int(item)))
    return url, str(address), hostname


def _build_pinned_request(
    client: httpx.Client,
    url: str,
    connect_address: str,
    hostname: str,
    headers: dict[str, str],
) -> httpx.Request:
    parsed = urlsplit(url)
    address = ipaddress.ip_address(connect_address)
    connect_host = (
        f"[{connect_address}]" if address.version == 6 else connect_address
    )
    pinned_url = parsed._replace(netloc=connect_host).geturl()

    original_host = hostname.encode("idna").decode("ascii")
    if ":" in original_host:
        original_host = f"[{original_host}]"
    if parsed.port is not None:
        original_host = f"{original_host}:{parsed.port}"

    request = client.build_request(
        "GET",
        pinned_url,
        headers={**headers, "Host": original_host},
    )
    if parsed.scheme.lower() == "https" and not _is_ip_address(hostname):
        request.extensions["sni_hostname"] = hostname.encode("idna")
    return request


def _is_ip_address(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        return False
    return True


def _extract_page_text(
    content: bytes,
    content_type: str,
    max_chars: int,
) -> dict[str, str]:
    if content_type.lower().startswith("text/html"):
        parser = _ReadableTextParser()
        html = content.decode("utf-8", errors="replace")
        title_start = TITLE_START.search(html)
        if title_start is not None:
            title_end = html.lower().find("</title>", title_start.end())
            boundary = UNTERMINATED_TITLE_BOUNDARY.search(html, title_start.end())
            if boundary is not None and (
                title_end == -1 or boundary.start() < title_end
            ):
                html = f"{html[:boundary.start()]}</title>{html[boundary.start():]}"
        parser.feed(html)
        parser.close()
        title = " ".join(" ".join(parser.title_parts).split())
        text = " ".join(" ".join(parser.text_parts).split())
    elif content_type.lower().startswith("text/plain"):
        title = ""
        text = " ".join(content.decode("utf-8", errors="replace").split())
    else:
        raise ValueError(f"Unsupported page content type: {content_type or 'unknown'}")

    return {"title": title, "text": text[:max_chars]}


def fetch_page(arguments: FetchPageInput) -> dict[str, str]:
    """Fetch a public web page, remove non-readable HTML, and cap returned text.

    Raises for private or invalid destinations, unsupported content, HTTP
    failures, excessive response size, and redirect chains beyond the limit.
    """
    current_url = arguments.url
    headers = {"User-Agent": "TerravynResearchBot/1.0"}

    with httpx.Client(
        follow_redirects=False,
        timeout=REQUEST_TIMEOUT_SECONDS,
        trust_env=False,
    ) as client:
        for redirect_count in range(MAX_REDIRECTS + 1):
            current_url, connect_address, hostname = _validate_public_url(
                current_url
            )
            request = _build_pinned_request(
                client,
                current_url,
                connect_address,
                hostname,
                headers,
            )
            with closing(client.send(request, stream=True)) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    if redirect_count == MAX_REDIRECTS:
                        raise RuntimeError("Page exceeded the maximum redirect count")
                    location = response.headers.get("location")
                    if not location:
                        raise RuntimeError("Page redirect did not include a location")
                    current_url = urljoin(current_url, location)
                    continue

                response.raise_for_status()
                content_type = response.headers.get("content-type", "")
                if not content_type.lower().startswith(("text/html", "text/plain")):
                    raise ValueError(
                        f"Unsupported page content type: {content_type or 'unknown'}"
                    )

                content_length = response.headers.get("content-length")
                if content_length is not None:
                    try:
                        declared_bytes = int(content_length.strip())
                    except ValueError:
                        declared_bytes = None
                    if declared_bytes is not None and declared_bytes > MAX_RESPONSE_BYTES:
                        raise ValueError("Page response exceeds the 1 MB size limit")

                content = bytearray()
                for chunk in response.iter_bytes():
                    content.extend(chunk)
                    if len(content) > MAX_RESPONSE_BYTES:
                        raise ValueError("Page response exceeds the 1 MB size limit")

                page = _extract_page_text(
                    bytes(content),
                    content_type,
                    min(arguments.max_chars, MAX_RETURNED_CHARS),
                )
                page["url"] = current_url
                return page

    raise RuntimeError("Page could not be fetched")
