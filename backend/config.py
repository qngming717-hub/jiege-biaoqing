from __future__ import annotations

import json
import os
import secrets
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

PRESET_COMPAT_BYTES = 1_048_576   # 1 MiB — WeChat high-compatibility default
PRESET_HD_BYTES = 2_621_440       # 2.5 MiB — HD animated GIF preset
SECRETS_FILENAME = ".local-secrets.json"


def _parse_bool(val: Optional[str], default: bool = False) -> bool:
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def discover_ffmpeg_path(configured: str = "ffmpeg", base_dir: Optional[Path] = None) -> str:
    """Resolve FFmpeg binary: explicit path -> ./bin -> PATH -> common Windows package managers."""
    cleaned = (configured or "").strip()
    if cleaned and cleaned.lower() not in {"ffmpeg", "ffmpeg.exe"}:
        return cleaned

    root = Path(base_dir) if base_dir is not None else Path.cwd()
    local_candidates = (
        [root / "bin" / "ffmpeg.exe", root / "bin" / "ffmpeg"]
        if sys.platform == "win32"
        else [root / "bin" / "ffmpeg", root / "bin" / "ffmpeg.exe"]
    )
    for candidate in local_candidates:
        if candidate.is_file():
            return str(candidate.resolve())

    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path

    if sys.platform == "win32":
        local_app = os.getenv("LOCALAPPDATA", "")
        user_profile = os.getenv("USERPROFILE", "")
        if user_profile:
            for scoop_path in (
                Path(user_profile) / "scoop" / "shims" / "ffmpeg.exe",
                Path(user_profile) / "scoop" / "apps" / "ffmpeg" / "current" / "bin" / "ffmpeg.exe",
            ):
                if scoop_path.is_file():
                    return str(scoop_path)
        if local_app:
            winget_root = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if winget_root.is_dir():
                for match in sorted(winget_root.glob("*FFmpeg*/*/bin/ffmpeg.exe")):
                    if match.is_file():
                        return str(match)
                for match in sorted(winget_root.glob("*FFmpeg*/bin/ffmpeg.exe")):
                    if match.is_file():
                        return str(match)

    return cleaned or "ffmpeg"


def _load_or_init_secrets(
    data_dir: Path,
    env_ingest_token: str,
    env_wall_key: str,
) -> tuple[str, str]:
    """Load or auto-generate high-entropy local secrets persisted in data/.local-secrets.json."""
    secrets_path = data_dir / SECRETS_FILENAME
    stored: dict[str, str] = {}
    if secrets_path.is_file():
        try:
            loaded = json.loads(secrets_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                stored = {str(k): str(v) for k, v in loaded.items() if isinstance(v, str)}
        except (OSError, ValueError):
            stored = {}

    ingest_token = env_ingest_token or stored.get("ingest_api_token", "").strip()
    wall_key = env_wall_key or stored.get("wall_access_key", "").strip()
    changed = False

    if not ingest_token:
        ingest_token = secrets.token_urlsafe(24)
        changed = True
    if not wall_key:
        wall_key = secrets.token_urlsafe(18)
        changed = True

    if changed or (not secrets_path.exists() and not (env_ingest_token and env_wall_key)):
        save_local_secrets(data_dir, ingest_token, wall_key)

    return ingest_token, wall_key


def save_local_secrets(data_dir: Path, ingest_api_token: str, wall_access_key: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    secrets_path = data_dir / SECRETS_FILENAME
    payload = {
        "ingest_api_token": ingest_api_token,
        "wall_access_key": wall_access_key,
    }
    secrets_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(secrets_path, 0o600)
    except OSError:
        pass


@dataclass
class Settings:
    host: str = "0.0.0.0"
    port: int = 8765
    data_dir: Path = Path("data")
    ffmpeg_path: str = "ffmpeg"
    max_output_bytes: int = PRESET_COMPAT_BYTES
    max_ffmpeg_concurrency: int = 2
    retention_hours: int = 0
    ingest_api_token: str = ""
    wall_access_key: str = ""
    host_lan_ip: str = ""
    host_lan_candidates: tuple[str, ...] = ()
    allow_remote_console: bool = False
    base_dir: Path = Path(".")

    def ensure_secrets(self) -> None:
        if self.ingest_api_token and self.wall_access_key:
            return
        ingest, wall = _load_or_init_secrets(
            self.data_dir,
            self.ingest_api_token.strip(),
            self.wall_access_key.strip(),
        )
        self.ingest_api_token = ingest
        self.wall_access_key = wall


def load_settings(env_file: Optional[Path] = None, base_dir: Optional[Path] = None) -> Settings:
    project_root = Path(base_dir).resolve() if base_dir is not None else Path(__file__).resolve().parent.parent
    if env_file is not None:
        load_dotenv(dotenv_path=env_file, override=True)
    else:
        default_env = project_root / ".env"
        if default_env.exists():
            load_dotenv(dotenv_path=default_env, override=False)

    raw_data_dir = os.getenv("DATA_DIR", "data").strip() or "data"
    data_dir = Path(raw_data_dir)
    if not data_dir.is_absolute():
        data_dir = project_root / data_dir

    raw_candidates = os.getenv("HOST_LAN_CANDIDATES", "").strip()
    candidates = tuple(
        item.strip() for item in raw_candidates.split(",") if item.strip()
    )

    settings = Settings(
        host=os.getenv("HOST", "0.0.0.0").strip() or "0.0.0.0",
        port=int(os.getenv("PORT", "8765")),
        data_dir=data_dir,
        ffmpeg_path=discover_ffmpeg_path(os.getenv("FFMPEG_PATH", "ffmpeg"), base_dir=project_root),
        max_output_bytes=int(os.getenv("MAX_OUTPUT_BYTES", str(PRESET_COMPAT_BYTES))),
        max_ffmpeg_concurrency=max(1, int(os.getenv("MAX_FFMPEG_CONCURRENCY", "2"))),
        retention_hours=max(0, int(os.getenv("RETENTION_HOURS", "0"))),
        ingest_api_token=os.getenv("INGEST_API_TOKEN", "").strip(),
        wall_access_key=os.getenv("WALL_ACCESS_KEY", "").strip(),
        host_lan_ip=os.getenv("HOST_LAN_IP", "").strip(),
        host_lan_candidates=candidates,
        allow_remote_console=_parse_bool(os.getenv("ALLOW_REMOTE_CONSOLE"), False),
        base_dir=project_root,
    )
    settings.ensure_secrets()
    return settings
