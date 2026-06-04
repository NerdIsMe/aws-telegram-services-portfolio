from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


class ExchangeRate(BaseModel):
    name: str
    ticker: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RequiredExchangeRates(BaseModel):
    exchange_rates: List[ExchangeRate]

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class RetrievalRequest(BaseModel):
    required_list_key: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ExchangeRateSummaryItem(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    
    name: str
    date: str
    value: float
    changes: Optional[float] = None
    change_percent: Optional[float] = None


class ExchangeRateSummaryResponse(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    search_date: Optional[str] = None
    exchange_rates: List[ExchangeRateSummaryItem]

