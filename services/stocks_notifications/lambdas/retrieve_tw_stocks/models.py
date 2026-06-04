from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from typing import List

class StockData(BaseModel):
    code: str
    name: str

class RequiredStocks(BaseModel):
    stocks: List[StockData]
    
    model_config = ConfigDict(alias_generator=to_camel)


class RetrievalRequest(BaseModel):
    required_list_key: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StockSummary(BaseModel):
    code: str = Field(alias="Code")
    name: str = Field(alias="Name")
    closing_price: str = Field(alias="ClosingPrice")
    change_price: str
    change_percent: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StockSummaryWithDate(StockSummary):
    date: str = Field(alias="Date")

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StocksResponse(BaseModel):
    date: str = Field(alias="Date")
    stocks: List[StockSummary]

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)