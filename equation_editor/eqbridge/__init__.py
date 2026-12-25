"""eqbridge — lossless Microsoft Word / PowerPoint equation integration prototype.

Public API::

    from eqbridge import DocxEditor, PptxEditor
    ed = DocxEditor("paper.docx")
    rec = ed.insert_display_equation(latex=r"E = mc^2", numbered=True,
                                     render_fallback=True)
    ed.renumber()
    ed.save("paper_out.docx")
"""
from .docx import DocxEditor  # noqa: F401
from .pptx import PptxEditor  # noqa: F401
from .model import EquationRecord, new_equation_id  # noqa: F401
from . import clipboard, numbering, omml  # noqa: F401

__version__ = "0.4.1.0"
