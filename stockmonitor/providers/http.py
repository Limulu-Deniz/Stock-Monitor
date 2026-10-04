"""带限速、重试与退避的 HTTP 客户端。

免费行情接口最常见的故障是限流（429）和云端 IP 被临时拒绝。策略：
  * 同一主机的请求之间至少间隔 min_interval 秒（对 Yahoo 友好一点，别把自己打成限流）；
  * 429 / 5xx / 网络错误按指数退避重试，并尊重 Retry-After；
  * 404 / 401 / 403 这类“重试也没用”的错误立刻失败；
  * 所有失败统一抛 FetchError，调用方决定是降级、用缓存还是跳过。
"""
from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}
MAX_RETRY_AFTER = 30.0


class FetchError(Exception):
    """抓取失败；消息可直接展示给用户。"""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class Http:
    def __init__(
        self,
        session: requests.Session | Any | None = None,
        *,
        timeout: float = 20.0,
        retries: int = 3,
        backoff: float = 1.5,
        min_interval: float = 0.35,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ):
        self.session = session or requests.Session()
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.min_interval = min_interval
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()
        self._last_hit: dict[str, float] = {}

    def _throttle(self, url: str) -> None:
        host = urlsplit(url).netloc
        last = self._last_hit.get(host)
        if last is not None:
            wait = self.min_interval - (self._clock() - last)
            if wait > 0:
                self._sleep(wait)
        self._last_hit[host] = self._clock()

    def get(self, url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
            timeout: float | None = None, retries: int | None = None) -> requests.Response:
        """timeout / retries 可以按单次请求覆盖：可选的数据源用短超时、少重试，别让它拖慢整个任务。"""
        merged = {"User-Agent": USER_AGENT, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
        merged.update(headers or {})
        timeout = self.timeout if timeout is None else timeout
        retries = self.retries if retries is None else retries
        last_problem = "未知错误"
        for attempt in range(retries + 1):
            self._throttle(url)
            try:
                resp = self.session.get(url, params=params, headers=merged, timeout=timeout)
            except requests.RequestException as exc:
                last_problem = f"网络错误：{type(exc).__name__}"
            else:
                if resp.status_code == 200:
                    return resp
                if resp.status_code not in RETRYABLE:
                    raise FetchError(f"HTTP {resp.status_code}", resp.status_code)
                last_problem = f"HTTP {resp.status_code}"
                retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                if attempt < retries:
                    self._sleep(min(retry_after, MAX_RETRY_AFTER) if retry_after is not None else self._delay(attempt))
                    continue
            if attempt < retries:
                self._sleep(self._delay(attempt))
        raise FetchError(f"{last_problem}（已重试 {retries} 次）")

    def _delay(self, attempt: int) -> float:
        return self.backoff * (2 ** attempt) * (0.75 + 0.5 * self._rng.random())

    def get_json(self, url: str, **kwargs: Any) -> Any:
        resp = self.get(url, **kwargs)
        try:
            return resp.json()
        except ValueError as exc:
            raise FetchError("返回内容不是合法 JSON") from exc


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None
