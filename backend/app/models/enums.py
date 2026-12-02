"""领域枚举：角色与状态。

存储说明：SQLAlchemy Enum(native_enum=False) 落库为 VARCHAR（值即枚举值
小写字符串），变更无需 PG ENUM 迁移。
"""

from __future__ import annotations

from enum import StrEnum


class GlobalRole(StrEnum):
    """全局角色（users.global_role）。"""

    SYSTEM_ADMIN = "system_admin"
    USER = "user"


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class ProjectRole(StrEnum):
    """项目角色（project_members.role），权限由低到高：viewer < analyst < project_admin。"""

    PROJECT_ADMIN = "project_admin"
    ANALYST = "analyst"
    VIEWER = "viewer"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
