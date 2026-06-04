from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from typing import List

class Index(BaseModel):
    name: str
    ticker: str
    
    model_config = ConfigDict(alias_generator=to_camel, validate_by_alias=True)

class RequiredIndexes(BaseModel):
    indexes: List[Index]

    model_config = ConfigDict(alias_generator=to_camel, validate_by_alias=True)


class RetrievalRequest(BaseModel):
    required_list_key: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class IndexSummary(BaseModel):
    name: str
    closing_index: str
    change_sign: str
    change_points: str
    change_percent: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class IndexSummaryWithDate(IndexSummary):
    date: str

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class IndicesResponse(BaseModel):
    date: str
    indices: List[IndexSummary]

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)