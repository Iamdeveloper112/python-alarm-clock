"""Domain exceptions for the alarm clock application."""


class AlarmClockError(Exception):
    """Base exception for all alarm clock domain errors."""


class ValidationError(AlarmClockError):
    """Raised when user input or parameters fail validation."""


class AlarmNotFoundError(AlarmClockError):
    """Raised when an operation references a non-existent alarm ID."""


class InvalidStateError(AlarmClockError):
    """Raised when an operation is invalid for the alarm's current status."""
