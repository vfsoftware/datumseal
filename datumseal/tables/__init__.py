"""A3: accountable reading of year-first statistical tables."""
from datumseal.version import TOOL_VERSION as __version__

from .core import AuditError, AuditReport, InputRow, Row, audit_rows
from .readers import InputError, read_table

__all__ = ["AuditError", "AuditReport", "InputRow", "Row", "audit_rows", "InputError", "read_table"]
