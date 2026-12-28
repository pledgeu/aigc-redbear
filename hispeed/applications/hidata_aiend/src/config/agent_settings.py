"""Settings adapter for the prompt service."""

from openai import OpenAI

from applications.hidata_aiend.src.config.settings import settings


class AgentSettings:
    """Expose the explicit setting surface used by agent workflows."""

    huoshanfangzhou_api_key = settings.HUOSHANFANGZHOU_API_KEY
    huoshanfangzhou_base_url = settings.HUOSHANFANGZHOU_ENDPOINT
    huoshanfangzhou_prompt_model = (
        settings.HUOSHANFANGZHOU_DOUBAO_SEED_2_1_PRO_MODEL
    )
    moonshot_api_key = settings.MOONSHOT_API_KEY
    moonshot_base_url = settings.MOONSHOT_ENDPOINT
    moonshot_prompt_model = (
        settings.MOONSHOT_KIMI_K3_MODEL
    )


agent_settings = AgentSettings()


def create_llm(base_url: str, api_key: str) -> OpenAI:
    """Create a non-retrying OpenAI-compatible client for agent calls."""
    return OpenAI(base_url=base_url, api_key=api_key, timeout=30, max_retries=0)
