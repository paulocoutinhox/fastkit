"""The language of a request, fixed for as long as that request is being answered."""

from fastapi import FastAPI, Request

from helpers.i18n_helper import I18nHelper, current_locale


class LocaleHelper:
    @staticmethod
    def setup(app: FastAPI):
        @app.middleware("http")
        async def apply_locale(request: Request, call_next):
            """Every message leaving the request is rendered in the language the caller asked for."""
            token = current_locale.set(I18nHelper.resolve_locale(request.headers.get("accept-language")))

            try:
                return await call_next(request)
            finally:
                current_locale.reset(token)
