from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class NewsArticle(BaseModel):
    source_id: str
    title: str = "No Title"
    summary: str = ""
    link: str = ""
    published: str
    source: str


class NewsCollection(BaseModel):
    articles: list[NewsArticle] = Field(default_factory=list)


class RetrieveNewsRequest(BaseModel):
    bot_name: str = Field(min_length=1)
    source_id_prefix: str = Field(min_length=1, max_length=1)
    hours_lookback: int = Field(default=12, ge=1, le=72)
    timezone_name: str

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def validate_request(self) -> "RetrieveNewsRequest":
        if not self.bot_name:
            raise ValueError("bot_name is required")
        if not self.timezone_name:
            raise ValueError("timezone_name is required")
        if not self.source_id_prefix.isupper() or not self.source_id_prefix.isalpha():
            raise ValueError("source_id_prefix must be a single uppercase letter")
        return self