"""Service-local configuration; credentials are never sent to the browser."""
from dataclasses import dataclass, field
from pathlib import Path
import os


@dataclass(frozen=True)
class Settings:
    data_dir: Path = field(default_factory=lambda: Path(os.environ.get("FIRE_DATA_DIR", "var")))
    public_origin: str = field(default_factory=lambda: os.environ.get("FIRE_PUBLIC_ORIGIN", "https://not-configured.invalid"))
    cos_upload_url: str = field(default_factory=lambda: os.environ.get("FIRE_COS_UPLOAD_URL", ""))
    cos_upload_token: str = field(default_factory=lambda: os.environ.get("FIRE_COS_UPLOAD_TOKEN", ""), repr=False)
    yiyi_config_file: str = field(default_factory=lambda: os.environ.get("FIRE_YIYI_CONFIG_FILE", ""))
    yiyi_business_token: str = field(default_factory=lambda: os.environ.get("FIRE_YIYI_TOKEN", ""), repr=False)
    qweather_api_host: str = ""
    qweather_credential_id: str = ""
    qweather_developer_id: str = ""
    qweather_project_id: str = ""
    qweather_private_key_file: str = ""
    weather_poll_seconds: int = 300
    weather_event_codes: frozenset[str] = frozenset({"1025", "1026", "1041", "1077", "1084"})
    weather_fresh_seconds: int = 900
    max_image_bytes: int = 10 * 1024 * 1024
    max_image_pixels: int = 30_000_000
    max_video_bytes: int = 50 * 1024 * 1024
    max_video_pixels: int = 3840 * 2160
    max_video_seconds: int = 1800
    grant_seconds: int = 300

    @property
    def database_url(self):
        return "sqlite:///" + (self.data_dir.resolve() / "fire.db").as_posix()

    @property
    def media_dir(self):
        return self.data_dir.resolve() / "media"
