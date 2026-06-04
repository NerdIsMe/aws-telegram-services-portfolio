from __future__ import annotations

import json
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, model_validator



class GenerateMessageRequest(BaseModel):
    timezone: str
    exchange_rates: Optional[dict[str, Any]] = Field(default=None)
    market_indices: Optional[dict[str, Any]] = Field(default=None)
    stock_prices: Optional[dict[str, Any]] = Field(default=None)

    model_config = ConfigDict(populate_by_name=True)

    @model_validator(mode="after")
    def validate_at_least_one_section(self) -> "GenerateMessageRequest":
        try:
            ZoneInfo(self.timezone)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Unsupported timezone: {self.timezone}") from exc

        if all(section is None for section in (self.exchange_rates, self.market_indices, self.stock_prices)):
            raise ValueError("At least one market data section is required.")

        return self

    def build_prompt_content(self) -> str:
        sections = [
            ("exchange_rates", self.exchange_rates),
            ("market_indices", self.market_indices),
            ("stock_prices", self.stock_prices),
        ]

        rendered_sections = []
        for title, content in sections:
            if content is None:
                continue

            rendered_sections.append(f"=== {title} ===")
            rendered_sections.append(json.dumps(content, ensure_ascii=False, indent=2))
            rendered_sections.append("")

        return "\n".join(rendered_sections).strip()