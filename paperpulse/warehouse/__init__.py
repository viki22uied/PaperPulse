"""Load papers into Postgres. See ``docs/pipeline.md``."""

from .areas import AREAS
from .load import LoadResult, connect, ingest_area

__all__ = ["AREAS", "LoadResult", "connect", "ingest_area"]
