"""Runtime settings: defaults from the environment, overrides from SQLite."""

from __future__ import annotations

import logging
import threading
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from app.core.config import RuntimeSettings, Settings
from app.core.errors import ValidationFailedError
from app.database.models import AppSetting
from app.database.session import Database

logger = logging.getLogger(__name__)


class SettingsService:
    def __init__(self, settings: Settings, db: Database) -> None:
        self._defaults = RuntimeSettings.from_settings(settings)
        self._db = db
        self._lock = threading.Lock()
        self._current: RuntimeSettings | None = None

    @property
    def defaults(self) -> RuntimeSettings:
        return self._defaults

    def current(self) -> RuntimeSettings:
        with self._lock:
            if self._current is None:
                self._current = self._load()
            return self._current

    def update(self, changes: dict[str, Any]) -> RuntimeSettings:
        merged = {**self.current().model_dump(), **changes}
        try:
            updated = RuntimeSettings.model_validate(merged)
        except ValidationError as error:
            first = error.errors()[0]
            field = ".".join(str(part) for part in first["loc"])
            message = first["msg"].removeprefix("Value error, ")
            raise ValidationFailedError(f"{field}: {message}" if field else message) from error
        with self._lock, self._db.session() as session:
            for key in changes:
                session.merge(AppSetting(key=key, value=getattr(updated, key)))
            self._current = updated
        return updated

    def _load(self) -> RuntimeSettings:
        with self._db.session() as session:
            stored = {row.key: row.value for row in session.scalars(select(AppSetting))}
        known = {k: v for k, v in stored.items() if k in RuntimeSettings.model_fields}
        try:
            return RuntimeSettings.model_validate({**self._defaults.model_dump(), **known})
        except ValidationError:
            logger.warning("stored settings are invalid, using the defaults")
            return self._defaults
