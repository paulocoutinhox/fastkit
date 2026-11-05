"""What a failure is, and the one shape every one of them reaches a caller in."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic.alias_generators import to_camel
from starlette.exceptions import HTTPException as StarletteHTTPException

from helpers.errors.app_error import AppError
from helpers.i18n_helper import I18nHelper

VALIDATION_MESSAGES = {
    "missing": "validation.required",
    "string_too_short": "validation.string-too-short",
    "string_too_long": "validation.string-too-long",
    "string_pattern_mismatch": "validation.invalid-format",
    "greater_than": "validation.value-too-small",
    "greater_than_equal": "validation.value-too-small",
    "less_than": "validation.value-too-large",
    "less_than_equal": "validation.value-too-large",
    "enum": "validation.invalid-option",
    "datetime_from_date_parsing": "validation.invalid-datetime",
    "datetime_parsing": "validation.invalid-datetime",
    "date_parsing": "validation.invalid-date",
    "date_from_datetime_parsing": "validation.invalid-date",
    "int_parsing": "validation.invalid-number",
    "float_parsing": "validation.invalid-number",
    "decimal_parsing": "validation.invalid-number",
    "decimal_max_digits": "validation.value-too-large",
    "decimal_whole_digits": "validation.value-too-large",
    "decimal_max_places": "validation.too-many-decimal-places",
    "bool_parsing": "validation.invalid-boolean",
    "json_invalid": "validation.malformed-json",
    "extra_forbidden": "validation.unknown-field",
}


HTTP_MESSAGES = {
    status.HTTP_400_BAD_REQUEST: "error.bad-request",
    status.HTTP_401_UNAUTHORIZED: "error.unauthorized",
    status.HTTP_403_FORBIDDEN: "error.forbidden",
    status.HTTP_404_NOT_FOUND: "error.not-found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "error.method-not-allowed",
    status.HTTP_409_CONFLICT: "error.conflict",
    status.HTTP_413_CONTENT_TOO_LARGE: "error.payload-too-large",
    status.HTTP_429_TOO_MANY_REQUESTS: "error.rate-limited",
}


logger = logging.getLogger(__name__)


class ErrorHelper:
    @staticmethod
    def build_payload(code: str, message: str, errors: dict[str, str] | None = None) -> dict:
        return {"code": code, "detail": message, "errors": errors or {}}

    @staticmethod
    def field_name(name: str) -> str:
        """The client marks the field by the name it sent, and that name is the camelCase alias of the schema."""
        return ".".join(to_camel(part) if "_" in part else part for part in name.split("."))

    @staticmethod
    def validation_message(error: dict) -> str:
        """A field validator that raised carries its own message, already in the caller language, and that one answers instead of a generic stand in."""
        context = error.get("ctx", {})

        # A body that is not JSON carries the decoder's own sentence in the same place, in English and about bytes, so only a validator of ours is taken at its word.
        if error["type"] == "value_error" and "error" in context:
            return str(context["error"])

        # A form sends a field it emptied as nothing, and a nothing refused is a field that has to be filled whatever type it was refused as.
        # A field the payload may never carry is refused as unknown whatever it held, or a client is told to fill what the server rejects.
        if error["type"] != "extra_forbidden" and "input" in error and error["input"] is None:
            return I18nHelper.translate("validation.required")

        # Asking for at least one character is asking for something rather than nothing, and a blank field is told that and not a length.
        if error["type"] == "string_too_short" and context.get("min_length") == 1:
            return I18nHelper.translate("validation.blank")

        return I18nHelper.translate(VALIDATION_MESSAGES.get(error["type"], "validation.invalid"), **context)

    @staticmethod
    def field_path(location: tuple) -> str:
        """The first segment names the request part, so the field is what follows it."""
        parts = [str(part) for part in location[1:]] or [str(part) for part in location]

        return ErrorHelper.field_name(".".join(parts))

    @staticmethod
    def setup(app: FastAPI, drawn_not_found=None, drawn_error=None):
        """The site draws its own pages for an address that names nothing and for a request that broke, and both are handed in rather than reached for."""

        @app.exception_handler(AppError)
        async def handle_app_error(request: Request, exc: AppError):
            message = exc.message
            errors = {ErrorHelper.field_name(exc.field): message} if exc.field else {}

            return JSONResponse(status_code=exc.status_code, content=ErrorHelper.build_payload(exc.code, message, errors))

        @app.exception_handler(RequestValidationError)
        async def handle_validation_error(request: Request, exc: RequestValidationError):
            # A request the site cannot read, a segment that names no record or a query or form nobody drew, is a page that does not exist, and the site draws that page instead of answering JSON.
            if drawn_not_found is not None:
                drawn = await drawn_not_found(request)

                if drawn is not None:
                    return drawn

            errors = {}

            for error in exc.errors():
                errors[ErrorHelper.field_path(error["loc"])] = ErrorHelper.validation_message(error)

            return JSONResponse(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, content=ErrorHelper.build_payload("error.validation", I18nHelper.translate("error.validation"), errors))

        @app.exception_handler(StarletteHTTPException)
        async def handle_http_error(request: Request, exc: StarletteHTTPException):
            # A method a page does not answer is, for whoever reads the site, an address that is not there, and the site draws that page instead of answering JSON.
            if exc.status_code == status.HTTP_405_METHOD_NOT_ALLOWED and drawn_not_found is not None:
                drawn = await drawn_not_found(request)

                if drawn is not None:
                    return drawn

            code = HTTP_MESSAGES.get(exc.status_code, "error.internal")

            return JSONResponse(status_code=exc.status_code, content=ErrorHelper.build_payload(code, I18nHelper.translate(code)), headers=exc.headers)

        async def answer_failure(request: Request):
            """The page of the site for a request that broke, or the error body of the API, whichever the path belongs to."""
            if drawn_error is not None:
                # Whatever broke may be the very thing a page needs to be drawn, and a handler that raises answers a body of nothing.
                try:
                    drawn = await drawn_error(request)
                except Exception:
                    logger.exception("The error page could not be drawn either")
                else:
                    if drawn is not None:
                        return drawn

            return JSONResponse(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=ErrorHelper.build_payload("error.internal", I18nHelper.translate("error.internal")))

        # A failure is turned into an answer innermost, so every middleware around it stamps that answer like any other: the headers, the request name and the language.
        @app.middleware("http")
        async def answer_unexpected_error(request: Request, call_next):
            try:
                return await call_next(request)
            except Exception:
                logger.exception("Unhandled error on %s %s", request.method, request.url.path)

                return await answer_failure(request)
