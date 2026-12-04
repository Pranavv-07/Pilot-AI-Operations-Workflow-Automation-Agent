from datetime import datetime, timezone
from importlib.util import find_spec
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

IST = ZoneInfo("Asia/Kolkata")
ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")
    demo_mode: bool = False
    seed_demo_data: bool = True
    data_dir: Path = ROOT / "data"
    admin_username: str = ""
    admin_password: SecretStr = SecretStr("")
    cookie_secure: bool = False
    groq_api_key: SecretStr = SecretStr("")
    groq_model: str = "openai/gpt-oss-20b"
    telegram_bot_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = Field(default="", pattern=r"^(?:[0-9]{5,30})?$")
    whatsapp_business_phone: str = Field(default="", pattern=r"^(?:[1-9][0-9]{6,14})?$")
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_starttls: bool = True
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    outlook_flow_directory: Path | None = None
    google_sheets_id: str = ""
    google_sheets_tab: str = "PrintPilot AI Orders"
    google_dashboard_tab: str = "PrintPilot AI Dashboard"
    local_whisper_model: Path | None = None
    google_application_credentials: Path | None = None
    google_cloud_stt: bool = False
    google_web_stt: bool = False

    @property
    def database(self):
        return self.data_dir / "printpilot.sqlite3"

    @property
    def uploads(self):
        return self.data_dir / "artwork"

    @property
    def offline_speech_model(self):
        if self.local_whisper_model:
            return self.local_whisper_model
        models = self.data_dir/"models"
        turbo = models/"ggml-large-v3-turbo-q5_0.bin"
        return turbo if turbo.is_file() else models/"ggml-small-q5_1.bin"

    @property
    def voice_ready(self):
        return any(self.providers[key] for key in ("groq","local_stt","cloud_stt","web_stt"))

    @property
    def outlook_flow_ready(self):
        directory = self.outlook_flow_directory
        return bool(directory and all((directory.expanduser()/name).is_dir() for name in ("Outbox","Receipts")))

    @property
    def providers(self):
        return {
            "groq": bool(self.groq_api_key.get_secret_value()),
            "telegram": bool(self.telegram_bot_token.get_secret_value()),
            "whatsapp": bool(self.whatsapp_phone_number_id and self.whatsapp_business_phone and all(
                value.get_secret_value() for value in
                (self.whatsapp_access_token, self.whatsapp_app_secret, self.whatsapp_verify_token))),
            "email": self.outlook_flow_ready if self.outlook_flow_directory else bool(self.smtp_host and self.smtp_from),
            "outlook": self.outlook_flow_ready,
            "sheets": bool(self.google_sheets_id and self.google_application_credentials),
            "cloud_stt": self.google_cloud_stt,
            "local_stt": self.offline_speech_model.is_file() and find_spec("pywhispercpp") is not None,
            "web_stt": self.google_web_stt,
        }


def now():
    return datetime.now(timezone.utc)


def today():
    return datetime.now(IST).date()
