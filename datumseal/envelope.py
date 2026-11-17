"""Common C0 envelope and machine-readable findings (no input contents)."""
from datetime import datetime, timezone

from .version import TOOL_VERSION
from .registry import REGISTRY

# Registered construction defaults include v4 ledger results; some record types
# retain earlier construction defaults separately from their current output versions.
VERSIONS = {name: entry.default for name, entry in REGISTRY.items()}
LATEST_RECORD_VERSIONS = {name: entry.current for name, entry in REGISTRY.items()
                          if entry.current != entry.default}


def finding(level: str, code: str, reason: str, where: str) -> dict:
    return {"level": level, "code": code, "reason": reason, "where": where}


def envelope(kind: str, command: str, exit_code: int = 0, findings=(), *, generated_at=None) -> dict:
    return {"type": kind, "schema_version": VERSIONS[kind], "tool_version": TOOL_VERSION,
            "generated_at": generated_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "command": command, "exit_code": exit_code, "findings": list(findings)}


def record_result_version(value):
    """Current ledger results use English values, including empty/stopped results."""
    if value["type"] in ("ledger_result", "asof_result", "last_revision_result"):
        value["schema_version"] = REGISTRY[value["type"]].current
    return value
