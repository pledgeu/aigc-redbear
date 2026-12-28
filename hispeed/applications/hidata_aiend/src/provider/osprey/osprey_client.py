from __future__ import annotations

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.minimax.mx_client import MxClient


class OspreyClient(MxClient):
    """HTTP client for the Osprey MiniMax-compatible gateway."""

    def __init__(self, api_key: str | None = None, endpoint: str | None = None) -> None:
        super().__init__(
            endpoint=settings.OSPREY_ENDPOINT if endpoint is None else endpoint,
            # MxClient treats None as "use the official MiniMax setting";
            # an empty value must remain empty so provider credentials cannot
            # accidentally cross routes.
            api_key=(settings.OSPREY_API_KEY or "") if api_key is None else api_key,
        )


osprey_client = OspreyClient()
