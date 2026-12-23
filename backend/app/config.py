"""Application settings, read once from the environment (see .env.example)."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DEV_SESSION_SECRET = "dev-only-change-me-dev-only-change-me"
DEV_OWNER_PASSWORD = "owner-demo-password"
DEV_ADMIN_PASSWORD = "admin-demo-password"
FRONTEND_DIR = ROOT / "frontend"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(ROOT / ".env"), extra="ignore")

    database_url: str = "postgresql+psycopg://agentdesk@localhost:54329/agentdesk"
    test_database_url: str = "postgresql+psycopg://agentdesk@localhost:54329/agentdesk_test"
    app_url: str = "http://localhost:8000"
    session_secret: str = DEV_SESSION_SECRET
    demo_mode: bool = False
    seed_owner_password: str = DEV_OWNER_PASSWORD
    seed_admin_password: str = DEV_ADMIN_PASSWORD
    chat_provider: str = "openai"
    chat_model: str = "gpt-4o-mini"
    openai_api_key: str = ""
    enable_cancel_booking_tool: bool = False
    audit_allow_private_hosts: str = ""  # dev/test only, e.g. "localhost:8000"
    app_version: str = "0.1.0"
    environment: str = "development"  # set ENVIRONMENT=production on any public deployment
    mcp_allowed_origins: str = "*"  # comma-separated browser origins allowed to call the MCP endpoint

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production" or self.app_url.startswith("https://")

    def production_problems(self) -> list[str]:
        """Settings that must never reach a public deployment. Empty list means safe to start."""
        problems = []
        if not self.app_url.startswith("https://"):
            problems.append("APP_URL must be the public https:// address")
        if len(self.session_secret) < 32 or self.session_secret == DEV_SESSION_SECRET or "CHANGE_ME" in self.session_secret:
            problems.append("SESSION_SECRET must be a unique random value of at least 32 characters")
        if self.audit_allow_private_hosts.strip():
            problems.append("AUDIT_ALLOW_PRIVATE_HOSTS must be empty")
        if self.demo_mode:
            for name, value, default in (("SEED_OWNER_PASSWORD", self.seed_owner_password, DEV_OWNER_PASSWORD),
                                         ("SEED_ADMIN_PASSWORD", self.seed_admin_password, DEV_ADMIN_PASSWORD)):
                if len(value) < 12 or value == default or "CHANGE_ME" in value:
                    problems.append(f"{name} must be changed from its default and be at least 12 characters")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
