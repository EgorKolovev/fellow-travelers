"""Общие фикстуры тестов."""

from typing import Any

import pytest

from app.services import jobs as jobs_service
from app.services.matching import ReconcileResult
from tests.services.jobs.helpers import SECRET, BoomError


@pytest.fixture
def failing_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fail(*args: Any, **kwargs: Any) -> ReconcileResult:
        raise BoomError(SECRET)

    monkeypatch.setattr(jobs_service, "reconcile_event", fail)
