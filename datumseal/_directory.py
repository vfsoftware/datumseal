"""Check directory-relative operations before opening a parent directory."""
import os


PACK_OPS = {os.open, os.stat}
# Python lists rename for the renameat support shared with replace.
OUTPUT_OPS = PACK_OPS | {os.link, os.rename, os.unlink}
SEEN_OPS = OUTPUT_OPS | {os.mkdir, os.rmdir}


def require_directory_ops(operations):
    if not hasattr(os, "O_DIRECTORY") or not operations.issubset(os.supports_dir_fd):
        raise OSError("directory-relative operations unavailable")
