from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class NewsArticle(BaseModel):
    source_id: str
    title: str
    summary: str
    link: str
    published: str
    source: str


class GenerateNewsMessageRequest(BaseModel):
    bot_name: str
    topic: str
    output_language: str
    headline_count: str
    articles: list[NewsArticle] = Field(default_factory=list)

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def validate_request(self) -> "GenerateNewsMessageRequest":
        if not self.bot_name:
            raise ValueError("bot_name is required")
        if not self.topic:
            raise ValueError("topic is required")
        if not self.output_language:
            raise ValueError("output_language is required")
        if not self.headline_count:
            raise ValueError("headline_count is required")
        return self

    @property
    def latest_published_date(self) -> str:
        if not self.articles:
            return "Unknown"
        return max(article.published for article in self.articles)

    def build_prompt_content(self, previous_broadcast: str) -> str:
        lines = [
            f"Date: {self.latest_published_date}",
            f"Topic: {self.topic}",
            f"Language: {self.output_language}",
            f"Headline Count: {self.headline_count}",
            "Previous Broadcast:",
        ]

        previous_broadcast_lines = previous_broadcast.strip().splitlines()
        if previous_broadcast_lines:
            lines.extend(previous_broadcast_lines)
        else:
            lines.append("None")

        lines.extend([
            "",
            "News Items:",
            "",
        ])

        for article in self.articles:
            lines.extend(
                [
                    f"--- [{article.source_id}] ---",
                    f"Source ID: [{article.source_id}]",
                    f"Title: {article.title}",
                    f"Source: {article.source}",
                    f"Published: {article.published}",
                    f"Summary: {article.summary}",
                    "",
                ]
            )

        return "\n".join(lines).strip()

    def build_source_map(self) -> dict[str, NewsArticle]:
        return {article.source_id: article for article in self.articles}