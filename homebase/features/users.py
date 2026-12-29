"""Checks for account fields, and what the API shows of an account."""

import re

from homebase.common.errors import ValidationError
from homebase.features import activity


def validate_password(password):
    if not isinstance(password, str) or not 12 <= len(password) <= 256:
        raise ValidationError('Password must contain 12 to 256 characters.')


def validate_username(username):
    if not isinstance(username, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{3,50}', username):
        raise ValidationError('Username must be 3–50 letters, numbers, dots, underscores or hyphens.')


EMAIL_RE = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}')


def validate_name(name):
    if not isinstance(name, str) or len(name) > 100:
        raise ValidationError('Name must be 100 characters or fewer.')


def validate_email(email):
    if not isinstance(email, str) or len(email) > 254:
        raise ValidationError('Email must be a valid address.')
    if email and not EMAIL_RE.fullmatch(email):
        raise ValidationError('Email must be a valid address.')


def public_user(row):
    return {key: row[key] for key in ('id', 'username', 'name', 'email', 'role', 'automation', 'active', 'created_at')}


def record_user_change(action, before, after, password_changed=False):
    """Log an account change under whoever made it. Passwords are never logged."""
    changes = {field: [before.get(field), after[field]] for field in ('name', 'email', 'role', 'automation', 'active')
               if (before.get(field) or None) != (after[field] or None)}
    details = {'password_changed': True} if password_changed else {}
    if changes or details or action == 'user.create':
        activity.record(action, target_user=after['username'], changes=changes, **details)
