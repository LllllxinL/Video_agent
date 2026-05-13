import time
import asyncio
import logging
from typing import Optional, Callable
from datetime import datetime
from dataclasses import dataclass

from config.settings import ERROR_STRATEGY

logger = logging.getLogger("video_agent")


def classify_error(error: Exception) -> str:
    err_str = str(error).lower()

    if any(kw in err_str for kw in ("rate_limit", "rate limit", "too many")):
        return "RATE_LIMIT_EXCEEDED"
    if any(kw in err_str for kw in ("server error", "500", "502", "503")):
        return "SERVER_ERROR"
    if any(kw in err_str for kw in ("timeout", "timed out")):
        return "TIMEOUT"
    if any(kw in err_str for kw in ("network", "connect", "dns", "refused")):
        return "NETWORK_ERROR"
    if any(kw in err_str for kw in ("content_filter", "content filter", "safety", "violation")):
        return "CONTENT_FILTER_VIOLATION"
    if any(kw in err_str for kw in ("prompt too long", "max token")):
        return "PROMPT_TOO_LONG"
    if any(kw in err_str for kw in ("invalid parameter", "invalid_param")):
        return "INVALID_PARAMETER"
    if any(kw in err_str for kw in ("balance", "insufficient")):
        return "INSUFFICIENT_BALANCE"

    return "UNKNOWN"


def get_strategy(error_code: str) -> dict:
    return ERROR_STRATEGY.get(error_code, ERROR_STRATEGY["UNKNOWN"])


def calc_backoff(strategy: dict, attempt: int) -> float:
    base = strategy.get("backoff", 30)
    return base * (2 ** (attempt - 1))


@dataclass
class RetryLog:
    error_code: str
    attempt: int
    backoff_seconds: float
    action: str
    timestamp: float = 0.0

    def __post_init__(self):
        if self.timestamp == 0.0:
            self.timestamp = time.time()


async def retry_with_backoff(
    fn: Callable,
    error_code: Optional[str] = None,
    on_retry_log: Optional[Callable] = None,
    *args, **kwargs
):
    """
    - 可重试错误：按 backoff 退避重试，最多 max_retries 次
    - 不可重试错误：直接 raise
    - 超 retry 次数：raise 最后一次异常
    """
    last_exc = None
    retries = 0

    while True:
        try:
            return await fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            code = error_code or classify_error(exc)
            strategy = get_strategy(code)

            if not strategy.get("retry", False):
                logger.warning(f"[UNRETRYABLE] {code}: {strategy.get('alert', str(exc))}")
                raise

            retries += 1
            max_retries = strategy.get("max_retries", 1)
            if retries > max_retries:
                logger.error(f"[EXHAUSTED] {code} after {max_retries} retries: {exc}")
                raise

            backoff = calc_backoff(strategy, retries)
            log_entry = RetryLog(error_code=code, attempt=retries, backoff_seconds=backoff, action="retry")

            if on_retry_log:
                on_retry_log(log_entry)

            logger.info(f"[RETRY {retries}/{max_retries}] {code}: waiting {backoff:.1f}s")
            await asyncio.sleep(backoff)
