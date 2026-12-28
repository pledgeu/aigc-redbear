from pydantic import BaseModel


class SystemConfigResponseSchema(BaseModel):
    config_key: str
    config_value: dict

    description: str | None

    is_public: bool

    class Config:
        from_attributes = True
