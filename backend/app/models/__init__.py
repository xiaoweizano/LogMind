"""SQLAlchemy 模型包： Alembic autogenerate 以此包的元数据为目标。"""

from app.models.ai import AiAnalysis, AiProviderConfig
from app.models.audit import AuditLog
from app.models.base import Base
from app.models.collection import CollectionOffset, ScanAllowlist
from app.models.collection_pending import CollectionPendingBlock
from app.models.dashboard import DashboardLayout
from app.models.detection import (
    AnomalyGroup,
    DetectionRule,
    Incident,
    IncidentEvent,
)
from app.models.files import DataSource, FileGeneration, IngestionTask, LogFile, UploadSession
from app.models.ingestion import TaskBatch, TaskCheckpoint
from app.models.notification import NotificationChannel, NotificationOutbox
from app.models.project import Project, ProjectMember, Workspace
from app.models.report import Report
from app.models.user import AuthSession, User

__all__ = [
    "AiAnalysis",
    "AiProviderConfig",
    "AnomalyGroup",
    "AuditLog",
    "AuthSession",
    "Base",
    "CollectionPendingBlock",
    "CollectionOffset",
    "DashboardLayout",
    "DataSource",
    "DetectionRule",
    "FileGeneration",
    "IngestionTask",
    "Incident",
    "IncidentEvent",
    "LogFile",
    "NotificationChannel",
    "NotificationOutbox",
    "Project",
    "ProjectMember",
    "Report",
    "ScanAllowlist",
    "TaskBatch",
    "TaskCheckpoint",
    "UploadSession",
    "User",
    "Workspace",
]
