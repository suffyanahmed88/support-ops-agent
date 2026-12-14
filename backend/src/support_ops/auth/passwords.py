"""Password hashing with Argon2id."""

import asyncio

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

# OWASP's minimum Argon2id profile: 19 MiB, two passes, one lane.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)

# Verified when no user matches, so that timing does not reveal which emails exist.
_UNKNOWN_USER_HASH = _hasher.hash("no user has this password")

# Each hash holds 19 MiB, so concurrent logins are capped rather than left to the
# size of the default thread pool.
_slots = asyncio.Semaphore(4)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def _verify(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


async def verify_password(password_hash: str | None, password: str) -> bool:
    """Check a password. Pass None when the user is unknown; the result is then False."""
    async with _slots:
        matches = await asyncio.to_thread(_verify, password_hash or _UNKNOWN_USER_HASH, password)
    return matches and password_hash is not None
