"""Pure domain exceptions."""


class DomainError(Exception):
    """Base class for pure domain errors."""


class InvalidAmount(DomainError, ValueError):
    """Raised when an amount string cannot be parsed into integer paise."""


class InvalidPeriod(DomainError, ValueError):
    """Raised when a period string is malformed."""


class IllegalTransition(DomainError):
    """Raised when a state machine transition is not permitted."""


class RuleParamMissing(DomainError):
    """Raised when a required rule parameter has no effective row (INV-05)."""


class DuplicateRatePrefixError(DomainError):
    """Raised when two active HSN rate rows share the same longest prefix."""
