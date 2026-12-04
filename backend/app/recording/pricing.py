"""Price one model call in US dollars, so Kitaru sessions carry a cost.

Prices come from the genai-prices table (the one PydanticAI uses). A model the table does not
know gets no cost: recording never fails or guesses because a price is missing. Costs are list
prices for the recorded token counts, not an invoice.
"""

from decimal import Decimal

from genai_prices import Usage, calc_price
from pydantic_ai.messages import ModelResponse


def chat_cost(response: ModelResponse) -> Decimal | None:
    """The cost of one chat response, or None when the model or its usage is not priced."""
    try:
        return response.cost().total_price
    except Exception:  # unknown model or provider, or no usage on the response
        return None


def embedding_cost(model: str, input_tokens: int | None, provider: str = "openai") -> Decimal | None:
    """The cost of one embeddings call, or None when the model is not priced or tokens are unknown."""
    if input_tokens is None:
        return None
    try:
        return calc_price(Usage(input_tokens=input_tokens), model_ref=model, provider_id=provider).total_price
    except Exception:  # unknown model or provider
        return None
