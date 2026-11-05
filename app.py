from fastapi import FastAPI

from helpers.errors.error_helper import ErrorHelper
from helpers.lifespan_helper import LifespanHelper
from helpers.log_helper import LogHelper
from helpers.middleware.body_limit import BodyLimit
from helpers.middleware.cors_helper import CorsHelper
from helpers.middleware.head_helper import HeadHelper
from helpers.middleware.header_helper import HeaderHelper
from helpers.middleware.locale_helper import LocaleHelper
from helpers.middleware.rate_limiter_helper import RateLimiterHelper
from helpers.middleware.tracing_helper import TracingHelper
from helpers.router_helper import RouterHelper
from helpers.sentry_helper import SentryHelper
from helpers.settings import settings
from helpers.site.site_helper import SiteHelper
from helpers.static_helper import StaticHelper
from routes.site.site_route_helper import SiteRouteHelper

LogHelper.setup()

# The tracker is armed before the app exists, so a failure while it is being built is reported too.
SentryHelper.setup()

app = FastAPI(title=settings.name, version=settings.version, lifespan=LifespanHelper.lifespan)

# A middleware added later wraps the ones before it, so this reads from the innermost out.
# The body limit stays beside the router so HTTP 413 does not cross a middleware task group.
BodyLimit.setup(app)

# Failures are rendered inside the middleware that adds security, locale and request headers.
ErrorHelper.setup(app, SiteRouteHelper.not_found, SiteRouteHelper.broke)
SiteHelper.setup(app, SiteRouteHelper.not_found)
RateLimiterHelper.setup(app)
CorsHelper.setup(app)
LocaleHelper.setup(app)
TracingHelper.setup(app)
HeaderHelper.setup(app)
HeadHelper.setup(app)

RouterHelper.setup(app)

# The admin, the build and the local media are mounted before the site, which is what takes every path that is left.
StaticHelper.setup(app)
RouterHelper.setup_site(app)
