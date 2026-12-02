"""Errors the API turns into a clean response."""


class ValidationError(Exception):
    """The request's data failed validation; the API layer renders this as HTTP 400."""


class ConflictError(Exception):
    """Someone else changed the same thing first; the API layer renders this as HTTP 409."""
