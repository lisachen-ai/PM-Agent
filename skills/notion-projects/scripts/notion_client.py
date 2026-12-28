"""Minimal Notion REST client (stdlib only).

The token is never printed, logged, or placed in an exception message.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request

BASE_URL = "https://api.notion.com"
MIN_INTERVAL = 0.34  # Notion allows ~3 requests per second
MAX_RETRIES = 3
NOTION_VERSION = "2026-03-11"


def list_views(client, ds_id):
    """Every view object of a data source (one listing call plus one read per view)."""
    listing = client.request("GET", f"/v1/views?data_source_id={ds_id}")
    return [client.request("GET", f"/v1/views/{item['id']}") for item in listing.get("results", [])]


class NotionError(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code
        super().__init__(f"Notion API {status} {code}")


class NotionClient:
    def __init__(self, token, version, opener=urllib.request.urlopen, sleep=time.sleep, clock=time.monotonic):
        self._token = token
        self._version = version
        self._opener = opener
        self._sleep = sleep
        self._clock = clock
        self._last = None

    def __repr__(self):
        return "NotionClient(<token hidden>)"

    def _throttle(self):
        if self._last is not None:
            wait = MIN_INTERVAL - (self._clock() - self._last)
            if wait > 0:
                self._sleep(round(wait, 6))
        self._last = self._clock()

    def request(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        for attempt in range(MAX_RETRIES + 1):
            self._throttle()
            req = urllib.request.Request(BASE_URL + path, data=data, method=method)
            req.add_header("Authorization", f"Bearer {self._token}")
            req.add_header("Notion-Version", self._version)
            req.add_header("Content-Type", "application/json")
            try:
                with self._opener(req, timeout=30) as resp:
                    raw = resp.read()
                try:
                    return json.loads(raw) if raw else {}
                except ValueError:
                    raise NotionError(0, "bad_response") from None
            except urllib.error.HTTPError as e:
                code = _error_code(e)
                if e.code == 429 and attempt < MAX_RETRIES:
                    self._sleep(_retry_after(e))
                    continue
                raise NotionError(e.code, code) from None
            except (urllib.error.URLError, TimeoutError, OSError):
                raise NotionError(0, "network_error") from None
        raise NotionError(429, "rate_limited")

    def query_data_source_page(self, ds_id, *, filter=None, properties=None,
                               page_size=10, cursor=None, sorts=None):
        """Read exactly one result page; callers own continuation and prompt bounds."""
        if not isinstance(page_size, int) or not 1 <= page_size <= 100:
            raise ValueError("invalid page_size")
        path = f"/v1/data_sources/{ds_id}/query"
        if properties:
            path += "?" + urllib.parse.urlencode([("filter_properties[]", p) for p in properties])
        body = {"page_size": page_size}
        if filter is not None:
            body["filter"] = filter
        if cursor:
            body["start_cursor"] = cursor
        if sorts:
            body["sorts"] = sorts
        return self.request("POST", path, body)

    def query_data_source(self, ds_id, filter=None, properties=None):
        """Query every page; `properties` limits the returned properties (names or IDs)."""
        path = f"/v1/data_sources/{ds_id}/query"
        if properties:
            path += "?" + urllib.parse.urlencode([("filter_properties[]", p) for p in properties])
        results, cursor = [], None
        while True:
            body = {"page_size": 100}
            if filter is not None:
                body["filter"] = filter
            if cursor:
                body["start_cursor"] = cursor
            page = self.request("POST", path, body)
            results.extend(page.get("results", []))
            cursor = page.get("next_cursor")
            if not page.get("has_more") or not cursor:
                return results

    def get_page(self, page_id):
        return self.request("GET", f"/v1/pages/{page_id}")

    def create_page(self, ds_id, properties, icon=None):
        body = {"parent": {"type": "data_source_id", "data_source_id": ds_id}, "properties": properties}
        if icon:
            body["icon"] = {"type": "emoji", "emoji": icon}
        return self.request("POST", "/v1/pages", body)

    def update_page(self, page_id, properties=None, in_trash=None, icon=None):
        body = {}
        if properties is not None:
            body["properties"] = properties
        if in_trash is not None:
            body["in_trash"] = in_trash
        if icon:
            body["icon"] = {"type": "emoji", "emoji": icon}
        return self.request("PATCH", f"/v1/pages/{page_id}", body)

    def get_data_source(self, ds_id):
        return self.request("GET", f"/v1/data_sources/{ds_id}")

    def update_data_source(self, ds_id, properties):
        return self.request("PATCH", f"/v1/data_sources/{ds_id}", {"properties": properties})

    def get_markdown(self, page_id):
        return self.request("GET", f"/v1/pages/{page_id}/markdown").get("markdown") or ""

    def get_markdown_checked(self, page_id):
        """Fail closed for PRD editing; keep legacy log-read behavior unchanged."""
        result = self.request("GET", f"/v1/pages/{page_id}/markdown")
        if (not isinstance(result.get("markdown"), str) or result.get("truncated")
                or result.get("unknown_block_ids") or result.get("has_more")):
            raise NotionError(0, "incomplete_markdown")
        return result["markdown"]

    def patch_markdown(self, page_id, body):
        payload = dict(body)
        payload["markdown_version"] = "v2"
        return self.request("PATCH", f"/v1/pages/{page_id}/markdown", payload)


def _error_code(err):
    try:
        return json.loads(err.read() or b"{}").get("code") or "http_error"
    except (ValueError, OSError):
        return "http_error"


def _retry_after(err):
    try:
        return float(err.headers.get("Retry-After", 1))
    except (TypeError, ValueError, AttributeError):
        return 1.0
