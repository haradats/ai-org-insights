import os
from datetime import datetime, timezone

import pytest

UTC = timezone.utc
FIXED_NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch, tmp_path):
    for key in list(os.environ):
        if key.startswith("AOI_") or key in {
            "OPENAI_ADMIN_KEY",
            "OPENAI_ORG_ID",
            "OPENAI_API_KEY",
            "XAI_MANAGEMENT_KEY",
            "XAI_TEAM_ID",
            "XAI_TEAM_NAME",
        }:
            monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path
