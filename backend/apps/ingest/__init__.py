"""Ingest pipeline package.

Public API of the L08A pipeline stage:

* :func:`pipeline.process` - validate → normalize → classify → eligibility
* :class:`pipeline.ProcessedJob` - store-ready job record
* :class:`validate.Rejection` - a record the pipeline could not process
* :func:`validate.validate_job` - input validation
* :func:`normalize.normalize_job` - text and HTML cleaning (salary parsing is
  performed inside :func:`pipeline.process`)
* :func:`normalize.strip_html` - HTML-to-plain-text helper

The database-aware L08B dedupe stage lives in :mod:`apps.ingest.dedupe`; it is
imported directly so this package's pure L08A imports stay Django-free.
"""

from __future__ import annotations

from . import normalize, pipeline, validate  # package namespace
from .normalize import normalize_job, strip_html
from .pipeline import ProcessedJob, process
from .validate import Rejection, validate_job

__all__ = [
    "ProcessedJob",
    "Rejection",
    "normalize",
    "normalize_job",
    "pipeline",
    "process",
    "strip_html",
    "validate",
    "validate_job",
]
