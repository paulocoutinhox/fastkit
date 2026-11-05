"""The one thing the environment says, which is which configuration to load."""

import importlib
import os

from config.settings import Settings

APP_ENV = os.environ.get("APP_ENV", "dev")

settings: Settings = importlib.import_module(f"config.{APP_ENV}").settings
