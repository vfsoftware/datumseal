"""Portable preregistration snapshots and content-first verification."""
from .version import TOOL_VERSION as __version__
from .manifest import ManifestError, freeze, load_manifest, write_manifest
from .comparison import compare
from .markdown import manifest_markdown, write_markdown

__all__ = ["ManifestError", "freeze", "load_manifest", "write_manifest", "compare",
           "manifest_markdown", "write_markdown"]
