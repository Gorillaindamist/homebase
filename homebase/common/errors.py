"""Errors the API turns into a clean response."""


class ValidationError(Exception):
    """The request's data failed validation; the API layer renders this as HTTP 400."""
