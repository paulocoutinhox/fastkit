"""How much one address may call, counted in something that never grows without a ceiling."""

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response
from throttled.fastapi import IPLimiter, TotalLimiter
from throttled.models import Rate
from throttled.storage.memory import MemoryStorage

from helpers.errors.error_helper import ErrorHelper
from helpers.i18n_helper import I18nHelper
from helpers.middleware.bounded_windows import BoundedWindows
from helpers.middleware.header_helper import HeaderHelper
from helpers.settings import settings

CODE = "error.rate-limited"


# What a balancer and an orchestrator ask on their own clock, where a refusal would drain every copy at once instead of guarding any.
PROBES = (f"{settings.api_path}/meta/health", f"{settings.api_path}/meta/ready")


class RateLimiterHelper:
    @staticmethod
    def refused(exceeded) -> Response:
        """A refusal that happens before the application still answers what the application answers, which is the one shape every error of this side has."""
        return JSONResponse(status_code=exceeded.status_code, content=ErrorHelper.build_payload(CODE, I18nHelper.translate(CODE)), headers=exceeded.headers)

    @staticmethod
    def setup(app: FastAPI):
        if not settings.rate_limit.enabled:
            return

        # An address that stops calling is never hit again, and a plain dict would hold every one that ever called for as long as the process lives.
        storage = MemoryStorage(cache=BoundedWindows(settings.rate_limit.tracked_clients))

        total_limiter = TotalLimiter(limit=Rate(settings.rate_limit.total_limit, settings.rate_limit.total_window), storage=storage, response_factory=RateLimiterHelper.refused)
        ip_limiter = IPLimiter(limit=Rate(settings.rate_limit.ip_limit, settings.rate_limit.ip_window), storage=storage, response_factory=RateLimiterHelper.refused)

        app.add_middleware(BaseHTTPMiddleware, dispatch=RateLimiterHelper.counted(total_limiter))
        app.add_middleware(BaseHTTPMiddleware, dispatch=RateLimiterHelper.counted(ip_limiter))

    @staticmethod
    def counted(limiter):
        """A limit guards the requests that do work, so a file off the disk and a probe pass it uncounted: a gallery page is dozens of images, and a readiness probe refused drains the fleet."""

        async def dispatch(request, call_next):
            if HeaderHelper.off_the_disk(request.url.path) or request.url.path in PROBES:
                return await call_next(request)

            return await limiter.dispatch(request, call_next)

        return dispatch
