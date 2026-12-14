from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    app_name: str = "IT Helpdesk"
    database_url: str
    app_secret_key: str
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
