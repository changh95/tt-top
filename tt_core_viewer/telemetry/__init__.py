"""Telemetry subpackage.

Importing this package must not import any HW modules; individual source
modules (full, profiler, live) lazy-import their backends on construction.
"""

from tt_core_viewer.telemetry.base import TelemetrySource

__all__ = ["TelemetrySource"]
