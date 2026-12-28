import websocket
from openai import OpenAI
from volcenginesdkarkruntime import Ark

from applications.hidata_aiend.src.config.settings import (
    settings,
)


class HsfzClient:
    """
    火山方舟客户端管理器。

    区分：
    - 生成请求客户端：禁止自动重试，避免重复计费
    - 任务查询客户端：允许安全重试
    - 语音WebSocket连接函数
    """

    def __init__(self):
        api_key = (settings.HUOSHANFANGZHOU_API_KEY or "").strip()

        endpoint = (settings.HUOSHANFANGZHOU_ENDPOINT or "").strip().rstrip("/")

        if not api_key:
            raise RuntimeError("未配置HUOSHANFANGZHOU_API_KEY")

        if not endpoint:
            raise RuntimeError("未配置HUOSHANFANGZHOU_ENDPOINT")

        # OpenAI兼容生成接口。
        # 生成属于可能计费的写操作，
        # 禁止SDK自动重试。
        self.openai_client = OpenAI(
            base_url=endpoint, api_key=api_key, timeout=600.0, max_retries=0
        )

        # Ark生成客户端。
        # 图片生成、视频任务提交等写操作
        # 必须禁止自动重试。
        self.ark_client = Ark(
            base_url=endpoint, api_key=api_key, timeout=600.0, max_retries=0
        )

        # Ark任务查询客户端。
        # GET查询不会重复创建付费任务，
        # 可以进行有限次数的安全重试。
        self.ark_query_client = Ark(
            base_url=endpoint, api_key=api_key, timeout=60.0, max_retries=2
        )

        # 火山语音WebSocket连接函数
        self.voice_client = websocket.create_connection

    def get_openai_client(self) -> OpenAI:
        """
        获取OpenAI兼容生成客户端
        """
        return self.openai_client

    def get_ark_client(self) -> Ark:
        """
        获取禁止自动重试的Ark生成客户端
        """
        return self.ark_client

    def get_ark_query_client(self) -> Ark:
        """
        获取允许安全重试的Ark查询客户端
        """
        return self.ark_query_client

    def get_voice_client(self):
        """
        获取语音WebSocket连接函数
        """
        return self.voice_client


hsfz_client = HsfzClient()
