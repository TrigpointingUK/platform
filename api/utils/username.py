"""
Rules for new usernames.

Usernames appear on the website, in the forum and in emails, so a new one may
only use letters, marks, digits, single spaces and a little everyday
punctuation. Anything that could start HTML or break out of an attribute
(< > " `), and @ (which would let a name pass for an email address), is
refused.

Existing names that break these rules are kept: the rules only run when a
member sets a new name, or when sign-up creates one. A new name must also not
match an existing one ignoring case and spacing; that needs the database, so
crud.user.get_user_by_name_any_case checks it.

Not to be confused with username_sanitizer, which fits legacy names to Auth0's
separate `username` field for migration.

Keep ALLOWED_PUNCTUATION, MIN_LENGTH and MAX_LENGTH in step with the Auth0
post-registration Action (terraform/modules/auth0/actions/
post-user-registration.js.tpl), which tidies sign-up names to fit them.
"""

import re
import unicodedata

MIN_LENGTH = 2
MAX_LENGTH = 30
ALLOWED_PUNCTUATION = frozenset(" .-_'’&(),!+/")

_WHITESPACE = re.compile(r"\s+")


def _is_word_character(char: str) -> bool:
    """A Unicode letter, combining mark or digit."""
    return unicodedata.category(char)[0] in "LMN"


def normalise_username(value: str) -> str:
    """
    Tidy a proposed username and check it against the rules.

    Returns the NFC-normalised name with outer whitespace trimmed and inner
    runs of whitespace reduced to one space. Raises ValueError, with a message
    fit to show the member, if the result breaks a rule.
    """
    name = _WHITESPACE.sub(" ", unicodedata.normalize("NFC", value)).strip()

    if len(name) < MIN_LENGTH:
        raise ValueError(f"Username must be at least {MIN_LENGTH} characters")
    if len(name) > MAX_LENGTH:
        raise ValueError(f"Username must be at most {MAX_LENGTH} characters")

    refused = sorted(
        {c for c in name if not (_is_word_character(c) or c in ALLOWED_PUNCTUATION)}
    )
    if refused:
        shown = " ".join(c if c.isprintable() else f"U+{ord(c):04X}" for c in refused)
        raise ValueError(
            f"Username cannot contain {shown}. Use letters, numbers, spaces "
            "and . - _ ' & ( ) , ! + /"
        )

    if not any(unicodedata.category(c)[0] in "LN" for c in name):
        raise ValueError("Username must contain at least one letter or number")

    return name
