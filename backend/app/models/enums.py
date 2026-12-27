"""Shared enumerations for CivicTrack models."""

import enum


class UserRole(str, enum.Enum):
    CITIZEN = "CITIZEN"
    ADMIN = "ADMIN"
    OFFICER = "OFFICER"
    WORKER = "WORKER"


class ComplaintStatus(str, enum.Enum):
    SUBMITTED = "SUBMITTED"
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    VERIFIED = "VERIFIED"
    CLOSED = "CLOSED"
    REOPENED = "REOPENED"
    REJECTED = "REJECTED"


class ImageType(str, enum.Enum):
    BEFORE = "BEFORE"
    AFTER = "AFTER"
