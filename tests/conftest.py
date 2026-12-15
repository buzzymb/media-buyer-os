import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(scope="session")
def tmp_root(tmp_path_factory):
    return tmp_path_factory.mktemp("mbb")


@pytest.fixture(scope="session")
def client(tmp_root):
    os.environ.update({
        "TEST_MODE": "true", "LANDING_MONITOR_HOURS": "0", "DATABASE_URL": os.getenv("TEST_DATABASE_URL") or f"sqlite:///{tmp_root / 'test.db'}", "STORAGE_DIR": str(tmp_root / "storage"),
        "ADMIN_TOKEN": "test-admin-token-123", "ANTHROPIC_API_KEY": "", "WEEEK_API_TOKEN": "",
        "IMPORT_ROOTS": str(tmp_root / "import"), "EMBEDDINGS_PROVIDER": "local", "STT_PROVIDER": "none",
    })
    from app import config
    config.reload_settings()
    for mod in list(sys.modules):
        if mod.startswith("app.") and mod not in {"app.config"}:
            del sys.modules[mod]
    from app import db as dbmod
    dbmod.rebind(os.environ["DATABASE_URL"])
    from app.main import create_app
    from fastapi.testclient import TestClient
    app = create_app()
    c = TestClient(app)
    c.headers.update({"Authorization": "Bearer test-admin-token-123"})
    return c


def make_video(path: Path, seconds: int = 6):
    """Синтетическое тестовое видео: 3 визуально разные сцены + тон (без речи)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    seg = seconds // 3
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"color=c=red:s=320x568:d={seg}",
           "-f", "lavfi", "-i", f"color=c=blue:s=320x568:d={seg}",
           "-f", "lavfi", "-i", f"testsrc=s=320x568:d={seg}",
           "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
           "-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]", "-map", "[v]", "-map", "3:a",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)]
    subprocess.run(cmd, check=True)
    return path
