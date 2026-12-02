"""SQLAlchemy 模型基类与共用列类型。"""

from sqlalchemy import Enum
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def str_enum(enum_cls: type) -> Enum:
    """枚举列：VARCHAR 存储（存 .value），避免 PG ENUM 类型的迁移负担。"""
    return Enum(
        enum_cls,
        native_enum=False,
        length=32,
        values_callable=lambda e: [member.value for member in e],
    )
