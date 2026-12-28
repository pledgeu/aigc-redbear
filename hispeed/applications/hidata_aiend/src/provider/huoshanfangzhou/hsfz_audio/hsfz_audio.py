import base64
import json
import time
import uuid
from typing import Any

from websocket import (
    WebSocketConnectionClosedException,
)

from applications.hidata_aiend.src.config.settings import (
    settings,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_seed_icl_2_0 import (
    HsfzSeedICL20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_seed_tts_2_0 import (
    HsfzSeedTTS20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_client import (
    hsfz_client,
)
from applications.hidata_aiend.src.schema.audio_schema import (
    AudioGenerateRequest,
    AudioGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_aiend.src.utils.voice_protocol_official import (
    EventType,
    Message,
    MsgType,
    MsgTypeFlagBits,
)


class HsfzAudio:
    """
    火山方舟音频生成Provider。

    当前使用V3双向流式语音合成WebSocket，
    AIEND会收集完整音频后统一返回。
    """

    ENDPOINT = "wss://openspeech.bytedance.com/api/v3/tts/bidirection"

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

    MODEL_HANDLERS = {
        HsfzSeedTTS20.model_code: HsfzSeedTTS20,
        HsfzSeedICL20.model_code: HsfzSeedICL20,
    }

    def __init__(self):
        self.client = hsfz_client.get_voice_client()

    @staticmethod
    def _decode_error_payload(payload: bytes) -> str:
        """
        安全解码供应商协议错误
        """
        if not payload:
            return "火山方舟语音服务返回未知错误"

        return payload.decode("utf-8", errors="ignore")[:1000]

    @classmethod
    def _provider_exception(cls, payload: bytes) -> BusinessException:
        # Classify known failures without exposing raw provider payloads or credentials.
        detail = cls._decode_error_payload(payload).lower()
        if any(word in detail for word in ("speaker", "voice_type", "voice type", "音色")):
            message = "语音音色不可用或与模型不匹配，请更换该模型支持的音色后重试"
        elif any(
            word in detail
            for word in (
                "resource", "permission", "unauthorized", "authentication", "access denied"
            )
        ):
            message = "语音服务未开通或鉴权失败，请联系管理员检查语音模型权限"
        elif any(word in detail for word in ("quota", "balance", "credit")):
            message = "语音服务额度不足，请联系管理员检查供应商额度"
        elif any(word in detail for word in ("limit", "too many", "concurrent")):
            message = "语音服务繁忙，请稍后重试"
        else:
            message = "语音服务未能完成合成，请检查音色和试听文本后重试"
        return BusinessException(message=message, status_code=502)

    @classmethod
    def _convert_rate(cls, value: float | None, field_name: str) -> int:
        """
        将平台0.5到2.0倍率转换为
        火山原生-50到100区间。

        0.5 -> -50
        1.0 -> 0
        2.0 -> 100
        """
        if value is None:
            return 0

        if not 0.5 <= value <= 2.0:
            raise BusinessException(
                message=(f"火山方舟{field_name}仅支持0.5到2.0之间的倍率"),
                status_code=400,
            )

        return round((value - 1.0) * 100)

    @classmethod
    def _validate_request(cls, request: AudioGenerateRequest) -> None:
        """
        校验火山方舟特有约束
        """
        if request.reference_audio is not None:
            raise BusinessException(
                message=(
                    "火山方舟当前语音合成接口"
                    "不支持在合成请求中直接传入参考音频；"
                    "请先完成声音复刻并通过speaker"
                    "传入复刻音色ID"
                ),
                status_code=400,
            )

        if request.speaker is None:
            raise BusinessException(
                message=("火山方舟语音合成必须提供speaker"), status_code=400
            )

        if request.output_format not in cls.FORMAT_MAPPING:
            supported_formats = ", ".join(sorted(cls.FORMAT_MAPPING))

            raise BusinessException(
                message=(
                    "火山方舟暂不支持音频格式"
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
                    "火山方舟不支持采样率"
                    f"{request.sample_rate}；"
                    "支持的采样率为："
                    f"{supported_rates}"
                ),
                status_code=400,
            )

        cls._convert_rate(value=request.speed, field_name="语速")

        cls._convert_rate(value=request.volume, field_name="音量")

        if request.provider_options:
            field_names = ", ".join(sorted(request.provider_options))

            raise BusinessException(
                message=(f"火山方舟当前不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

    @classmethod
    def _build_session_payload(
        cls,
        request: AudioGenerateRequest,
        context: ProviderContext,
    ) -> tuple[
        bytes,
        str,
        int,
        int,
    ]:
        """由具体模型处理器校验并构建StartSession请求体。"""
        handler = cls.MODEL_HANDLERS.get(context.model_code)

        if handler is None:
            raise BusinessException(
                message=f"火山方舟不支持音频模型：{context.model_code}",
                status_code=400,
            )

        return handler.build_session_params(request)

    @staticmethod
    def _build_message(
        event: EventType, payload: bytes = b"{}", session_id: str | None = None
    ) -> Message:
        """
        构建火山二进制协议消息
        """
        message = Message(
            type=MsgType.FullClientRequest, flag=MsgTypeFlagBits.WithEvent
        )

        message.event = event
        message.payload = payload

        if session_id is not None:
            message.session_id = session_id

        return message

    @classmethod
    def _validate_response(
        cls, response: Message, expected_event: EventType, error_message: str
    ) -> None:
        """
        校验协议响应事件
        """
        if response.type == MsgType.Error or response.event == EventType.SessionFailed:
            raise cls._provider_exception(response.payload)

        if (
            response.type != MsgType.FullServerResponse
            or response.event != expected_event
        ):
            raise RuntimeError(error_message)

    def generate(
        self, request: AudioGenerateRequest, context: ProviderContext
    ) -> AudioGenerateResponse:
        """
        生成完整音频
        """
        (
            session_payload,
            native_format,
            sample_rate,
            bit_rate,
        ) = self._build_session_payload(request, context)

        connect_id = str(uuid.uuid4())

        session_id = str(uuid.uuid4())

        headers = [
            (f"X-Api-Key: {settings.HUOSHANFANGZHOU_VOICE_API_KEY}"),
            (f"X-Api-Resource-Id: {context.model_id}"),
            (f"X-Api-Connect-Id: {connect_id}"),
            ("X-Control-Require-Usage-Tokens-Return: *"),
        ]

        ws = None

        audio_chunks: list[bytes] = []

        subtitles: list[dict[str, Any]] = []

        usage: (
            dict[
                str,
                Any,
            ]
            | None
        ) = None

        try:
            ws = self.client(url=self.ENDPOINT, header=headers, timeout=300)

            # 1. StartConnection
            start_connection_message = self._build_message(
                event=EventType.StartConnection
            )

            ws.send(start_connection_message.marshal(), opcode=2)

            connection_response = Message.from_bytes(ws.recv())

            self._validate_response(
                response=connection_response,
                expected_event=(EventType.ConnectionStarted),
                error_message="建立语音连接失败",
            )

            # 2. StartSession
            start_session_message = self._build_message(
                event=EventType.StartSession,
                payload=session_payload,
                session_id=session_id,
            )

            ws.send(start_session_message.marshal(), opcode=2)

            session_response = Message.from_bytes(ws.recv())

            self._validate_response(
                response=session_response,
                expected_event=(EventType.SessionStarted),
                error_message="创建语音会话失败",
            )

            # 3. TaskRequest
            task_payload = json.dumps(
                {
                    "namespace": ("BidirectionalTTS"),
                    "req_params": {
                        "text": request.text,
                    },
                },
                ensure_ascii=False,
            ).encode("utf-8")

            task_message = self._build_message(
                event=EventType.TaskRequest, payload=task_payload, session_id=session_id
            )

            ws.send(task_message.marshal(), opcode=2)

            # 4. FinishSession
            finish_session_message = self._build_message(
                event=EventType.FinishSession, session_id=session_id
            )

            ws.send(finish_session_message.marshal(), opcode=2)

            # 5. 接收音频、字幕、用量和完成事件
            while True:
                try:
                    raw_message = ws.recv()

                except WebSocketConnectionClosedException as exc:
                    raise RuntimeError(
                        "语音WebSocket在SessionFinished前被关闭"
                    ) from exc

                if isinstance(raw_message, str):
                    raise RuntimeError("火山方舟返回了非预期文本消息")

                response = Message.from_bytes(raw_message)

                if response.type == MsgType.Error:
                    raise self._provider_exception(response.payload)

                if response.type == MsgType.AudioOnlyServer:
                    if response.payload:
                        audio_chunks.append(response.payload)

                    continue

                if response.type != MsgType.FullServerResponse:
                    continue

                payload_data: dict[
                    str,
                    Any,
                ] = {}

                if response.payload:
                    try:
                        decoded_payload = response.payload.decode("utf-8")

                        parsed_payload = json.loads(decoded_payload)

                        if isinstance(parsed_payload, dict):
                            payload_data = parsed_payload

                    except (
                        UnicodeDecodeError,
                        json.JSONDecodeError,
                    ):
                        payload_data = {}

                if payload_data.get("usage"):
                    usage_data = payload_data["usage"]

                    if isinstance(usage_data, dict):
                        usage = usage_data

                if response.event == EventType.UsageResponse and payload_data:
                    response_usage = payload_data.get("usage") or payload_data

                    if isinstance(response_usage, dict):
                        usage = response_usage

                if response.event == EventType.TTSSubtitle and payload_data:
                    subtitles.append(payload_data)

                if response.event == EventType.SessionFailed:
                    raise self._provider_exception(response.payload)

                if response.event == EventType.SessionFinished:
                    break

            audio_content = b"".join(audio_chunks)

            if not audio_content:
                raise RuntimeError("语音合成结束，但服务端没有返回音频数据")

            # 6. FinishConnection
            finish_connection_message = self._build_message(
                event=EventType.FinishConnection
            )

            ws.send(finish_connection_message.marshal(), opcode=2)

            audio_result: dict[
                str,
                Any,
            ] = {
                "base64": base64.b64encode(audio_content).decode("utf-8"),
                "format": request.output_format,
                "sample_rate": sample_rate,
                "bit_rate": bit_rate,
                "size": len(audio_content),
            }

            if subtitles:
                audio_result["subtitles"] = subtitles

            return AudioGenerateResponse(
                provider_name=(context.provider_code),
                provider_request_id=(connect_id),
                provider_task_id=None,
                model=context.model_id,
                created=int(time.time()),
                audios=[
                    audio_result,
                ],
                usage=usage,
                provider_metadata={
                    "model_code": (context.model_code),
                    "session_id": session_id,
                    "native_format": (native_format),
                },
            )

        finally:
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass


hsfz_audio = HsfzAudio()
