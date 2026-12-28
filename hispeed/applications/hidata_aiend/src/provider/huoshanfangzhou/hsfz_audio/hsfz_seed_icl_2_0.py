import json
from typing import Any

from applications.hidata_aiend.src.schema.audio_schema import (
    AudioGenerateRequest,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HsfzSeedICL20:
    """
    火山方舟 Doubao Seed ICL 2.0模型。

    当前项目将其作为已经完成音色复刻后的语音合成模型，
    通过speaker传入复刻音色ID。

    独立负责：
    - 模型能力定义
    - 请求参数校验
    - 标准化倍率转换
    - StartSession请求体构造
    """

    model_code = "doubao-seed-icl-2-0"

    DEFAULT_SAMPLE_RATE = 24000

    DEFAULT_BIT_RATE = 64000

    SUPPORTED_SAMPLE_RATES = {
        8000,
        16000,
        24000,
        48000,
    }

    FORMAT_MAPPING = {
        "mp3": "mp3",
        "pcm": "pcm",
        "ogg": "ogg_opus",
        "opus": "ogg_opus",
    }

    @staticmethod
    def _convert_rate(
        value: float | None,
        field_name: str,
    ) -> int:
        """
        将平台0.5到2.0倍率转换为火山原生范围。

        0.5 -> -50
        1.0 -> 0
        2.0 -> 100
        """
        if value is None:
            return 0

        if not 0.5 <= value <= 2.0:
            raise BusinessException(
                message=(f"火山方舟Seed ICL 2.0{field_name}仅支持0.5到2.0之间的倍率"),
                status_code=400,
            )

        return round((value - 1.0) * 100)

    @classmethod
    def _validate_request(
        cls,
        request: AudioGenerateRequest,
    ) -> None:
        """
        校验Seed ICL 2.0合成请求。
        """
        if request.reference_audio is not None:
            raise BusinessException(
                message=(
                    "火山方舟Seed ICL 2.0"
                    "当前不支持在合成请求中直接上传参考音频；"
                    "请先完成音色复刻，"
                    "然后通过speaker传入复刻音色ID"
                ),
                status_code=400,
            )

        if request.speaker is None:
            raise BusinessException(
                message=("火山方舟Seed ICL 2.0语音合成必须提供复刻音色speaker"),
                status_code=400,
            )

        if request.output_format not in cls.FORMAT_MAPPING:
            supported_formats = ", ".join(sorted(cls.FORMAT_MAPPING))

            raise BusinessException(
                message=(
                    "火山方舟Seed ICL 2.0"
                    "暂不支持音频格式"
                    f"{request.output_format}；"
                    "支持的格式为："
                    f"{supported_formats}"
                ),
                status_code=400,
            )

        if (
            request.sample_rate is not None
            and request.sample_rate not in cls.SUPPORTED_SAMPLE_RATES
        ):
            supported_rates = ", ".join(
                str(value) for value in sorted(cls.SUPPORTED_SAMPLE_RATES)
            )

            raise BusinessException(
                message=(
                    "火山方舟Seed ICL 2.0"
                    "不支持采样率"
                    f"{request.sample_rate}；"
                    "支持的采样率为："
                    f"{supported_rates}"
                ),
                status_code=400,
            )

        cls._convert_rate(
            value=request.speed,
            field_name="语速",
        )

        cls._convert_rate(
            value=request.volume,
            field_name="音量",
        )

        if request.provider_options:
            field_names = ", ".join(sorted(request.provider_options))

            raise BusinessException(
                message=(
                    f"火山方舟Seed ICL 2.0当前不支持以下Provider参数：{field_names}"
                ),
                status_code=400,
            )

    @classmethod
    def build_session_params(
        cls,
        request: AudioGenerateRequest,
    ) -> tuple[
        bytes,
        str,
        int,
        int,
    ]:
        """
        校验请求并构造StartSession请求体。

        返回：
        - 序列化Session Payload
        - 供应商原生音频格式
        - 采样率
        - 比特率
        """
        cls._validate_request(request)

        native_format = cls.FORMAT_MAPPING[request.output_format]

        sample_rate = request.sample_rate or cls.DEFAULT_SAMPLE_RATE

        bit_rate = request.bit_rate or cls.DEFAULT_BIT_RATE

        speech_rate = cls._convert_rate(
            value=request.speed,
            field_name="语速",
        )

        loudness_rate = cls._convert_rate(
            value=request.volume,
            field_name="音量",
        )

        audio_params: dict[str, Any] = {
            "format": native_format,
            "sample_rate": sample_rate,
            "bit_rate": bit_rate,
            "speech_rate": speech_rate,
            "loudness_rate": loudness_rate,
            "enable_subtitle": (request.enable_subtitle),
        }

        req_params: dict[str, Any] = {
            "audio_params": audio_params,
            "speaker": request.speaker,
        }

        if request.voice_prompt is not None:
            req_params["voice_prompt"] = request.voice_prompt

        if request.language is not None:
            req_params["language"] = request.language

        if request.emotion is not None:
            req_params["emotion"] = request.emotion

        if request.pitch is not None:
            req_params["post_process"] = {
                "pitch": round(request.pitch),
            }

        payload = json.dumps(
            {
                "namespace": "BidirectionalTTS",
                "req_params": req_params,
            },
            ensure_ascii=False,
        ).encode("utf-8")

        return (
            payload,
            native_format,
            sample_rate,
            bit_rate,
        )
