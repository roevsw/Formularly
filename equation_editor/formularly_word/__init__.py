"""Formularly equation objects for Microsoft Word: payload, Flat OPC and hosts.

Public modules:

* :mod:`formularly_word.payload` — lossless record, XML/tEXt/SVG carriers
* :mod:`formularly_word.flatopc` — WordOpenXML package build, read and validation
* :mod:`formularly_word.protocol` — request/response contract with Word hosts
* :mod:`formularly_word.service` — local automation service and HTTP server
* :mod:`formularly_word.automation` — reference object-model actions
* :mod:`formularly_word.vba` / :mod:`formularly_word.vsto` /
  :mod:`formularly_word.applescript` — host source generators and checkers
"""
from .payload import EquationPayload, Metrics, PayloadError, new_equation_id
from . import applescript, automation, flatopc, mockhost, payload, protocol, rendering, service, vba, vsto

__version__ = "0.4.1.0"

__all__ = [
    "__version__",
    "EquationPayload",
    "Metrics",
    "PayloadError",
    "new_equation_id",
    "applescript",
    "automation",
    "flatopc",
    "mockhost",
    "payload",
    "protocol",
    "rendering",
    "service",
    "vba",
    "vsto",
]
