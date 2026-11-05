"""How this site writes a cookie, which is one answer to who may read it and where it travels."""

from fastapi import Response

from helpers.settings import settings


class CookieHelper:
    @staticmethod
    def remember(response: Response, name: str, value: str, max_age: int | None = None, *, cross_site_post: bool = False) -> None:
        """No cookie of this site is read by a script, and none of them leaves over plain http where there is https to leave over."""
        response.set_cookie(name, value, max_age=max_age, httponly=True, secure=cross_site_post or settings.site.cookie_secure, samesite="none" if cross_site_post else "lax", path="/")

    @staticmethod
    def forget(response: Response, name: str) -> None:
        response.delete_cookie(name, path="/")
