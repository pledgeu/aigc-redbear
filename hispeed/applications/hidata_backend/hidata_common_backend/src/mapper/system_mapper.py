from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)


class SystemMapper:
    """
    系统配置数据访问层
    """

    @staticmethod
    def get_active_config_by_key(config_key: str) -> SystemConfig | None:
        """
        根据配置键查询启用中的系统配置
        """
        return SystemConfig.objects.filter(config_key=config_key, status=1).first()
