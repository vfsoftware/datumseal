"""Small, explicit ignore dialect; rules are stored in the sealed inventory."""
from fnmatch import fnmatchcase
import unicodedata


DEFAULT_IGNORES = (".DS_Store", "__pycache__", ".git", ".hg", ".svn", "*.pyc", "*.pyo")


def rules(values):
    # Lazy import keeps path validation shared without an import cycle.
    from .manifest import ManifestError, _relative

    result = set()
    for value in values:
        _relative(value)
        if value.startswith("!") or "**" in value:
            raise ManifestError("無視規則の否定・** は未対応です")
        result.add(unicodedata.normalize("NFC", value))
    return sorted(result)


def ignored(path, patterns):
    """Basenames match anywhere; slash patterns match root-relative components."""
    parts = path.split("/")
    for pattern in patterns:
        wanted = pattern.split("/")
        if len(wanted) == 1:
            if any(fnmatchcase(part, pattern) for part in parts):
                return True
        elif len(parts) >= len(wanted) and all(
            fnmatchcase(part, rule) for part, rule in zip(parts, wanted)
        ):
            return True
    return False
