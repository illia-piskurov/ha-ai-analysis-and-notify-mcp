from .. import config
from .model_backends.anthropic_backend import AnthropicBackend
from .model_backends.base import ModelBackend
from .model_backends.openai_compatible_backend import OpenAICompatibleBackend


def get_backend() -> ModelBackend:
    if config.MODEL_BACKEND == "anthropic":
        if not config.ANTHROPIC_API_KEY:
            raise RuntimeError("MODEL_BACKEND=anthropic, але ANTHROPIC_API_KEY не задано в .env")
        return AnthropicBackend(
            api_key=config.ANTHROPIC_API_KEY, model=config.ANTHROPIC_MODEL, max_tokens=config.MODEL_MAX_TOKENS
        )

    return OpenAICompatibleBackend(
        base_url=config.OPENAI_COMPATIBLE_BASE_URL,
        api_key=config.OPENAI_COMPATIBLE_API_KEY,
        model=config.OPENAI_COMPATIBLE_MODEL,
        max_tokens=config.MODEL_MAX_TOKENS,
    )
