"""SQLAlchemy 模型基类。具体表模型自 Phase 2 起按 docs/DATA_MODEL.md 增加。"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
