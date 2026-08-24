from __future__ import annotations

import logging
import time
from typing import Any

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from settings import get_settings

logger = logging.getLogger(__name__)


class RateLimitError(requests.HTTPError):
    """Raised when screener.in returns HTTP 429 after all retries."""


class ScreenerClient:
    """HTTP client for screener.in with rate limiting and retries."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.settings.scraper.user_agent,
                "Accept-Language": "en-IN,en;q=0.9",
            }
        )
        self._last_request_at = 0.0
        self._adaptive_delay = self.settings.scraper.request_delay_seconds

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < self._adaptive_delay:
            time.sleep(self._adaptive_delay - elapsed)
        self._last_request_at = time.monotonic()

    def _wait_for_rate_limit(self, response: requests.Response, attempt: int) -> None:
        retry_after = response.headers.get("Retry-After")
        if retry_after and retry_after.isdigit():
            wait_seconds = int(retry_after)
        else:
            wait_seconds = int(
                self.settings.scraper.rate_limit_wait_seconds * (1.5 ** attempt)
            )
        wait_seconds = min(max(wait_seconds, 30), 300)
        self._adaptive_delay = min(self._adaptive_delay * 1.5, 8.0)
        logger.warning(
            "Rate limited by screener.in (HTTP 429). Waiting %s seconds before retry "
            "(attempt %s, adaptive delay now %.1fs)...",
            wait_seconds,
            attempt + 1,
            self._adaptive_delay,
        )
        time.sleep(wait_seconds)

    def _request(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> requests.Response:
        max_attempts = self.settings.scraper.max_retries
        last_response: requests.Response | None = None

        for attempt in range(max_attempts):
            self._throttle()
            response = self.session.get(url, params=params, headers=headers, timeout=45)
            last_response = response

            if response.status_code == 429:
                if attempt == max_attempts - 1:
                    break
                self._wait_for_rate_limit(response, attempt)
                continue

            if response.status_code in {502, 503, 504}:
                if attempt == max_attempts - 1:
                    break
                wait_seconds = min(15 * (2 ** attempt), 120)
                logger.warning(
                    "Transient error HTTP %s. Retrying in %s seconds...",
                    response.status_code,
                    wait_seconds,
                )
                time.sleep(wait_seconds)
                continue

            response.raise_for_status()
            return response

        assert last_response is not None
        if last_response.status_code == 429:
            raise RateLimitError(
                f"Rate limited after {max_attempts} attempts: {last_response.url}",
                response=last_response,
            )
        last_response.raise_for_status()
        return last_response

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=20),
        retry=retry_if_exception_type(requests.RequestException),
        reraise=True,
    )
    def get(self, path: str, *, params: dict[str, Any] | None = None) -> requests.Response:
        url = path if path.startswith("http") else f"{self.settings.scraper.base_url}{path}"
        return self._request(url, params=params)

    def get_html(self, path: str, *, referer: str | None = None) -> str:
        headers = {}
        if referer:
            headers["Referer"] = referer
        url = path if path.startswith("http") else f"{self.settings.scraper.base_url}{path}"
        return self._request(url, headers=headers).text

    def get_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        referer: str | None = None,
    ) -> Any:
        headers = {"Accept": "application/json, text/plain, */*"}
        if referer:
            headers["Referer"] = referer
        url = path if path.startswith("http") else f"{self.settings.scraper.base_url}{path}"
        return self._request(url, params=params, headers=headers).json()

    def search_company(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        data = self.get_json(
            "/api/company/search/",
            params={"q": query, "limit": limit},
            referer=f"{self.settings.scraper.base_url}/",
        )
        if isinstance(data, list):
            return data[:limit]
        return []

    def company_page_path(self, symbol: str, consolidated: bool = True) -> str:
        suffix = "/consolidated/" if consolidated else "/"
        return f"/company/{symbol.upper()}{suffix}"

    def download_file(self, url: str, dest_path: str) -> None:
        self._throttle()
        with self.session.get(url, stream=True, timeout=120) as response:
            response.raise_for_status()
            with open(dest_path, "wb") as handle:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        handle.write(chunk)
