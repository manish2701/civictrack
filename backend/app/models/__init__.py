"""CivicTrack models package. Importing this package registers all tables."""

from app.models.assignment import Assignment
from app.models.audit_log import AuditLog
from app.models.complaint import Complaint
from app.models.complaint_category import ComplaintCategory
from app.models.complaint_image import ComplaintImage
from app.models.complaint_link import ComplaintLink
from app.models.department import Department
from app.models.enums import ComplaintStatus, ImageType, UserRole
from app.models.escalation import Escalation
from app.models.feedback import Feedback
from app.models.notification import Notification
from app.models.status_history import StatusHistory
from app.models.user import User
from app.models.work_note import WorkNote

__all__ = [
    "Assignment",
    "AuditLog",
    "Complaint",
    "ComplaintCategory",
    "ComplaintImage",
    "ComplaintLink",
    "ComplaintStatus",
    "Department",
    "Escalation",
    "Feedback",
    "ImageType",
    "Notification",
    "StatusHistory",
    "User",
    "UserRole",
    "WorkNote",
]
