from datetime import datetime, timedelta, timezone
from pathlib import Path

from ai_org_insights.metadata import load_metadata
from ai_org_insights.models import CostRecord, Member
from ai_org_insights.providers.demo import OPENAI_ORG
from ai_org_insights.settings import load_settings
from ai_org_insights.storage.cache import DatasetStore, JsonCache
from ai_org_insights.storage.export import write_csv
from ai_org_insights.storage.snapshots import SnapshotStore, diff_records

UTC = timezone.utc
ROOT = Path(__file__).resolve().parents[1]


class _CountingProvider:
    name = "openai"
    account_id = OPENAI_ORG
    notices: list[str] = []

    def __init__(self):
        self.calls = 0

    def list_costs(self, start, end):
        self.calls += 1
        return [
            CostRecord(
                provider="openai",
                account_id=OPENAI_ORG,
                bucket_start=start,
                amount_usd=3,
                project_id="proj-demo-atlas",
                line_item="gpt-4.1",
            )
        ]


def test_past_month_is_cached(tmp_path):
    provider = _CountingProvider()
    store = DatasetStore(JsonCache(tmp_path), datetime(2026, 12, 11, tzinfo=UTC))
    start = datetime(2026, 11, 1, tzinfo=UTC)
    end = datetime(2026, 12, 1, tzinfo=UTC)
    first = store.costs(provider, start, end)
    second = store.costs(provider, start, end)
    assert provider.calls == 1
    assert first[0].amount_usd == second[0].amount_usd == 3


def test_snapshot_diff_detects_role_change(tmp_path):
    store = SnapshotStore(tmp_path)
    now = datetime(2026, 12, 11, tzinfo=UTC)
    before = [Member("openai", OPENAI_ORG, "user-demo-ada", "ada@example.com", "Ada", "reader")]
    after = [Member("openai", OPENAI_ORG, "user-demo-ada", "ada@example.com", "Ada", "owner")]
    store.save("openai", OPENAI_ORG, "members", before, now)
    store.save("openai", OPENAI_ORG, "members", after, now + timedelta(seconds=1))
    previous = store.previous("openai", OPENAI_ORG, "members")
    latest = store.latest("openai", OPENAI_ORG, "members")
    changes = diff_records(previous["records"], latest["records"], kind="members")
    assert changes["added"] == []
    assert changes["removed"] == []
    assert changes["changed"][0]["id"] == "user-demo-ada"
    assert changes["changed"][0]["changes"][0]["field"] == "role"


def test_settings_precedence_is_cli_then_env_then_file(tmp_path, monkeypatch):
    config = tmp_path / "aoi.yaml"
    config.write_text(
        "cache_dir: from-file\nbudgets:\n  combined_usd: 10\nopenai:\n  org_id: org-from-file\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AOI_BUDGET_USD", "20")
    monkeypatch.setenv("OPENAI_ORG_ID", "org-from-env")
    monkeypatch.setenv("OPENAI_ADMIN_KEY", "sk-demo-env")
    settings = load_settings(config=str(config), cache_dir="from-cli", budget=30)
    assert settings.cache_dir == Path("from-cli")
    assert settings.budget_usd == 30
    assert settings.openai.account_id == "org-from-env"
    assert settings.openai.api_key == "sk-demo-env"
    assert settings.openai.key_from_file is False


def test_metadata_yaml_and_csv(tmp_path):
    loaded = load_metadata(ROOT / "examples" / "projects.yaml")
    atlas = loaded.lookup("openai", "proj-demo-atlas")
    assert atlas is not None
    assert atlas.owner == "ada@example.com"
    assert atlas.budget_usd == 200
    csv_path = tmp_path / "projects.csv"
    csv_path.write_text(
        "provider,project_id,name,owner,budget_usd\nxai,team-demo0001,Demo,ada@example.com,\n",
        encoding="utf-8",
    )
    csv_loaded = load_metadata(csv_path)
    assert csv_loaded.lookup("xai", "team-demo0001").name == "Demo"
    assert csv_loaded.lookup("xai", "team-demo0001").budget_usd is None


def test_csv_bom_roundtrip(tmp_path):
    path = tmp_path / "out.csv"
    write_csv(path, ["amount"], [["1.50"]], bom=True)
    data = path.read_bytes()
    assert data.startswith(b"\xef\xbb\xbf")
    assert b"amount" in data
