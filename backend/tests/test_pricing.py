"""Cost recording: known models get a list price, unknown models get none."""

from decimal import Decimal

from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.usage import RequestUsage

from app.recording.pricing import chat_cost, embedding_cost


def response(model, provider="openai"):
    usage = RequestUsage(input_tokens=1000, output_tokens=500)
    return ModelResponse(parts=[TextPart("hi")], usage=usage, model_name=model, provider_name=provider)


def test_known_chat_model_is_priced():
    cost = chat_cost(response("gpt-4o-mini-2024-07-18"))
    assert isinstance(cost, Decimal) and cost > 0


def test_unknown_chat_model_has_no_cost():
    assert chat_cost(response("test", provider=None)) is None


def test_embedding_cost():
    assert embedding_cost("text-embedding-3-small", 1000) > 0
    assert embedding_cost("text-embedding-3-small", None) is None
    assert embedding_cost("not-a-model", 1000) is None
