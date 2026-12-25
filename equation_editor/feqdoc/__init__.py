"""feqdoc — document-level services for Formularly equation objects.

Public entry points:

    from feqdoc import services, numbering
    report = services.convert_legacy("paper.docx", out="paper-out.docx")
    report = numbering.renumber_docx(pkg, numbering.NumberingConfig())
"""
from . import codec, numbering, ommlast, payload, pngmeta, services, store, svgpayload  # noqa: F401

__version__ = "0.4.1.0"
__all__ = ["codec", "numbering", "ommlast", "payload", "pngmeta", "services",
           "store", "svgpayload"]
