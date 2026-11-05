"""What is served straight off the disk: the media, the built assets and the panel."""

from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from enums.storage_provider import StorageProvider
from helpers.settings import settings


class StaticHelper:
    @staticmethod
    def setup_media(app: FastAPI) -> None:
        if settings.storage.provider is not StorageProvider.FILESYSTEM:
            return

        settings.storage.root.mkdir(parents=True, exist_ok=True)
        app.mount(settings.storage.base_url, StaticFiles(directory=settings.storage.root), name="media")

    @staticmethod
    def setup_assets(app: FastAPI) -> None:
        """What the site build wrote, served under a path of its own so no page route ever competes with a file."""
        if not settings.site.assets.is_dir():
            return

        app.mount(settings.site.assets_url, StaticFiles(directory=settings.site.assets), name="assets")

    @staticmethod
    def inside(root: Path, path: str) -> Path | None:
        """A request names a file of the build and nothing else: `..` resolves before the check, so no path climbs out of the directory it is served from."""
        # A name the filesystem cannot even hold, with a null byte or longer than it allows, names nothing, and asking about it is what raises.
        try:
            candidate = (root / path).resolve()
            found = candidate.is_file()
        except (OSError, ValueError):
            return None

        if not found or not candidate.is_relative_to(root.resolve()):
            return None

        return candidate

    @staticmethod
    def setup_admin(app: FastAPI) -> None:
        """The admin is a single page app under its own path, so every unknown route below it answers the entry point."""
        index = settings.admin_dist / "index.html"

        if not index.is_file():
            return

        @app.get(settings.admin_path, include_in_schema=False)
        @app.get(f"{settings.admin_path}/{{path:path}}", include_in_schema=False)
        async def admin_entry(path: str = "") -> Response:
            candidate = StaticHelper.inside(settings.admin_dist, path) if path else None

            if candidate is not None:
                return FileResponse(candidate)

            # A last segment carrying a dot is a file being asked for, and answering the document there hands a browser HTML where it asked for a stylesheet.
            if "." in path.rsplit("/", 1)[-1]:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

            # The document names the build by a hashed file, so one kept from an older build asks for assets that are gone.
            return FileResponse(index, headers={"cache-control": "no-cache"})

    @staticmethod
    def setup(app: FastAPI):
        """The API and the admin own their own paths, the build owns one of its own, and the site renders the rest."""
        StaticHelper.setup_media(app)
        StaticHelper.setup_assets(app)
        StaticHelper.setup_admin(app)
