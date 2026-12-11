from decimal import Decimal
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "AI-Powered CRM"
    app_env: str = "development"
    debug: bool = False

    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str
    db_user: str
    db_password: str

    secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # AI agent. LLM_PROVIDER=mock needs no key (a scripted stand-in for testing); a real provider uses LLM_API_KEY + LLM_MODEL.
    llm_provider: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_timeout_seconds: float = Field(default=30, gt=0, le=120)  # one model call; the customer is waiting
    llm_max_output_tokens: int = Field(default=4096, ge=256, le=8000)  # a ceiling, not a target. Gemini counts its "thinking" inside this
    llm_max_tool_rounds: int = Field(default=6, ge=1, le=12)  # stops a model that keeps calling tools in a loop
    llm_history_messages: int = Field(default=40, ge=4)  # how many past messages the model gets to see
    chat_messages_per_minute: int = Field(default=20, ge=1)  # per customer

    #payment_provider: str = "SANDBOX"
        # Stripe (test keys start with sk_test_ / whsec_). Leave empty to turn card payments off.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    frontend_url: str = "http://localhost:3000"  # where Stripe sends the customer back to
    payment_timeout_minutes: int = Field(default=30, ge=30)  # Stripe does not allow less than 30
    expire_job_enabled: bool = True
    expire_job_interval_seconds: int = Field(default=300, ge=10)

    # Shop money rules. Prices in the catalog already include VAT.
    vat_rate: Decimal = Decimal("0.05")
    shipping_fee: Decimal = Decimal("15.00")
    free_shipping_threshold: Decimal = Decimal("200.00")  # orders at or above this ship free

    # Printed on every invoice (the seller's details) and used for warranty length.
    company_name: str = "My Shop"
    company_address: str = ""
    company_tax_number: str = ""  # e.g. your VAT / TRN number
    warranty_months: int = Field(default=12, ge=1)

    @property
    def database_url(self) -> URL:
        return URL.create(
            drivername="postgresql+psycopg2",
            username=self.db_user,
            password=self.db_password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
