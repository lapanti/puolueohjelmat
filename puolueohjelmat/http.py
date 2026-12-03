"""The one HTTP client. Every response body is cached under data/raw/ by URL hash, with a JSON
sidecar holding status, content type, final URL and fetch time, so a rebuild needs no network."""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .config import RAW

USER_AGENT = "puolueohjelmat/0.1 (research archive of Finnish party programmes)"
DELAY_S = 1.0  # between requests to the same host


@dataclass
class Response:
    url: str
    final_url: str
    status: int
    content_type: str
    path: Path | None  # cached body, None when the fetch failed
    fetched_at: str
    cached: bool

    @property
    def ok(self) -> bool:
        return self.status == 200 and self.path is not None

    def text(self) -> str:
        if self.path is None:
            raise ValueError(f"no body for {self.url} (status {self.status})")
        raw = self.path.read_bytes()
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("cp1252", errors="replace")


def url_key(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]


class Fetcher:
    def __init__(self, raw_dir: Path = RAW, refresh: bool = False, offline: bool = False):
        self.raw_dir = Path(raw_dir)
        self.refresh = refresh
        self.offline = offline
        self._last: dict[str, float] = {}
        self._client: httpx.Client | None = None

    def _meta_path(self, url: str) -> Path:
        return self.raw_dir / f"{url_key(url)}.json"

    def cached(self, url: str) -> Response | None:
        meta = self._meta_path(url)
        if not meta.exists():
            return None
        m = json.loads(meta.read_text(encoding="utf-8"))
        body = self.raw_dir / m["body"] if m.get("body") else None
        return Response(
            url=url,
            final_url=m["final_url"],
            status=m["status"],
            content_type=m["content_type"],
            path=body if body and body.exists() else None,
            fetched_at=m["fetched_at"],
            cached=True,
        )

    def get(self, url: str) -> Response:
        if not self.refresh:
            hit = self.cached(url)
            if hit is not None:
                return hit
        if self.offline:
            # a failed response, not an exception: one cache miss must not abort the whole ingest,
            # and nothing is written, so the miss is fetched on the next online run
            return Response(
                url=url,
                final_url=url,
                status=0,
                content_type="error: not cached (offline)",
                path=None,
                fetched_at=datetime.now(UTC).isoformat(timespec="seconds"),
                cached=False,
            )
        host = urlsplit(url).netloc
        wait = DELAY_S - (time.monotonic() - self._last.get(host, 0.0))
        if wait > 0:
            time.sleep(wait)
        if self._client is None:
            self._client = httpx.Client(
                headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=60.0
            )
        fetched_at = datetime.now(UTC).isoformat(timespec="seconds")
        try:
            r = self._client.get(url)
            status, ctype, final, body = (
                r.status_code,
                r.headers.get("content-type", ""),
                str(r.url),
                r.content,
            )
        except httpx.HTTPError as e:
            status, ctype, final, body = 0, f"error: {type(e).__name__}", url, b""
        self._last[host] = time.monotonic()
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        key = url_key(url)
        body_name = None
        if status == 200 and body:
            ext = ".pdf" if body[:5] == b"%PDF-" else ".html"
            body_name = key + ext
            (self.raw_dir / body_name).write_bytes(body)
        meta = {
            "url": url,
            "final_url": final,
            "status": status,
            "content_type": ctype,
            "body": body_name,
            "bytes": len(body),
            "fetched_at": fetched_at,
        }
        self._meta_path(url).write_text(json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")
        return Response(
            url=url,
            final_url=final,
            status=status,
            content_type=ctype,
            path=self.raw_dir / body_name if body_name else None,
            fetched_at=fetched_at,
            cached=False,
        )
