from __future__ import annotations

from .config import get_settings
from .context_resolver import ContextResolver
from .jobs import JobRunner
from .lida_adapter import LidaAdapter
from .pandasai_adapter import PandasAIAdapter
from .repository import Repository
from .storage import LocalStorage


def create_job_runtime() -> tuple[JobRunner, Repository]:
    settings = get_settings()
    repo = Repository(settings.database_url or settings.sqlite_path)
    repo.init_db()
    storage = LocalStorage(settings)
    runner = JobRunner(
        settings,
        repo,
        LidaAdapter(settings, storage, repo),
        PandasAIAdapter(settings, storage, repo),
        ContextResolver(settings),
    )
    return runner, repo
