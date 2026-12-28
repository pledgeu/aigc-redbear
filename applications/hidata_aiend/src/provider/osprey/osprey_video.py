from __future__ import annotations

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_h3 import MxH3
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_video import MxVideo
from applications.hidata_aiend.src.provider.osprey.osprey_client import osprey_client


class OspreyH3(MxH3):
    """MiniMax H3 as exposed by 枭毅 API."""

    model_code = "osprey-minimax-h3"


class OspreyVideo(MxVideo):
    """枭毅 API MiniMax H3 task submission and polling."""

    client = osprey_client
    MODEL_HANDLERS = {OspreyH3.model_code: OspreyH3}

    @staticmethod
    def _poll_timeout() -> int:
        try:
            timeout = int(settings.OSPREY_POLL_TIMEOUT_SECONDS or "1800")
        except ValueError as exc:
            raise RuntimeError("OSPREY_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("OSPREY_POLL_TIMEOUT_SECONDS必须大于0")
        return timeout


osprey_video = OspreyVideo()
