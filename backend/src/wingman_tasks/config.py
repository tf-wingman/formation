"""Required server configuration; relative paths are relative to its file."""
import json
import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class TasksConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    bind: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    database: Path
    frontend: Path
    files: Path
    tmp: Path
    logs: Path
    max_file_bytes: int = Field(default=32 * 1024 * 1024, ge=1)

    @field_validator('frontend', 'database', 'files', 'tmp', 'logs', mode='before')
    @classmethod
    def path(cls, value, info: ValidationInfo):
        if not isinstance(value, (str, os.PathLike)) or not str(value).strip():
            raise ValueError('Path must not be empty')
        path = Path(value).expanduser()
        if not path.is_absolute():
            base = (info.context or {}).get('base_dir')
            if base is None:
                raise ValueError('Relative paths require a configuration file')
            path = base / path
        return path.resolve()

    @model_validator(mode='after')
    def separate_storage(self):
        if not (self.frontend / 'index.html').is_file():
            raise ValueError('frontend must contain built index.html; build the frontend before startup')
        if self.database.exists() and not self.database.is_file():
            raise ValueError('Database must be a file')
        for path in [self.files, self.tmp, self.logs]:
            if path.exists() and not path.is_dir():
                raise ValueError('Storage paths must be directories')
        paths = [self.files, self.tmp, self.logs]
        for index, path in enumerate(paths):
            if any(path == other or path in other.parents or other in path.parents for other in paths[index + 1:]):
                raise ValueError('Files, temporary storage and logs must be separate directories')
            if self.database == path or path in self.database.parents:
                raise ValueError('Database must be outside files, temporary storage and logs')
        return self

    @classmethod
    def load(cls, filename=None):
        filename = filename or os.environ.get('WINGMAN_TASKS_SERVER_CONFIG')
        if not filename:
            raise ValueError('Configuration required: --config FILE or WINGMAN_TASKS_SERVER_CONFIG')
        path = Path(filename).expanduser().resolve()
        try:
            values = json.loads(path.read_text())
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot read Tasks configuration: {path}: {exc}') from exc
        return cls.model_validate(values, context={'base_dir': path.parent})
