"""Distribution metadata and source checkout share pyproject's version."""
from importlib import metadata
from pathlib import Path
import tomllib


def get_version() -> str:
    """Read installed metadata, falling back only for an uninstalled checkout."""
    try:
        return metadata.version("datumseal")
    except metadata.PackageNotFoundError:
        project = Path(__file__).resolve().parent.parent / "pyproject.toml"
        with project.open("rb") as stream:
            return tomllib.load(stream)["project"]["version"]


TOOL_VERSION = get_version()
