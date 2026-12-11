import re
import unicodedata
from typing import Callable


def slugify(text: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")


def unique_slug(base: str, exists: Callable[[str], bool], max_length: int) -> str:
    """'storage-rack', then 'storage-rack-2', 'storage-rack-3'... until the slug is free."""
    root = (slugify(base) or "item")[:max_length]
    candidate, n = root, 1
    while exists(candidate):
        n += 1
        suffix = f"-{n}"
        candidate = root[: max_length - len(suffix)] + suffix
    return candidate
