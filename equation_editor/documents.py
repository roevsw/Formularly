"""Create, inspect and edit Word (.docx) and PowerPoint (.pptx) packages with
losslessly editable equations.

Built on eqbridge: equations are stored as native OMML plus a JSON AST record in
a package customXml part, anchored by a content control (Word) or shape tags
(PowerPoint), with optional SVG/PNG fallback assets.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from lxml import etree

from .eqbridge.opc import Package
from .eqbridge.docx import DocxEditor, w as wtag
from .eqbridge.pptx import PptxEditor, slide_parts_in_order
from .eqbridge.model import EquationRecord, new_equation_id
from .eqbridge import numbering as num
from .ast_bridge import js_ast_to_omml, js_ast_to_latex

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / 'eqbridge' / 'templates'


def _blank_package(kind: str) -> Package:
    path = TEMPLATES / ('blank.docx' if kind == 'docx' else 'blank.pptx')
    if not path.exists():
        raise FileNotFoundError(f'Blank template missing: {path}')
    pkg = Package()
    pkg.load_bytes(path.read_bytes())
    return pkg


def _clear_docx_body(ed: DocxEditor) -> None:
    body = ed.body()
    for p in list(body.findall(wtag('p'))):
        body.remove(p)
    for sdt in list(body.findall(wtag('sdt'))):
        body.remove(sdt)


def _add_docx_paragraph(ed: DocxEditor, text: str, style: Optional[str] = None) -> etree._Element:
    p = etree.Element(wtag('p'))
    if style:
        ppr = etree.SubElement(p, wtag('pPr'))
        etree.SubElement(ppr, wtag('pStyle')).set(wtag('val'), style)
    r = etree.SubElement(p, wtag('r'))
    t = etree.SubElement(r, wtag('t'))
    t.text = text
    t.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
    body = ed.body()
    sect = body.find(wtag('sectPr'))
    if sect is not None:
        body.insert(list(body).index(sect), p)
    else:
        body.append(p)
    return p


def _equation_items(equations: Any) -> List[Dict[str, Any]]:
    if equations is None:
        return []
    if isinstance(equations, dict):
        if 'equations' in equations and isinstance(equations['equations'], list):
            return list(equations['equations'])
        return [equations]
    if isinstance(equations, list):
        return [e if isinstance(e, dict) else {'latex': str(e)} for e in equations]
    return [{'latex': str(equations)}]


def _omml_has_content(el) -> bool:
    if el is None:
        return False
    m_t = '{http://schemas.openxmlformats.org/officeDocument/2006/math}t'
    return any((t.text or '').strip() for t in el.iter(m_t))


def _prepare_item(item: Dict[str, Any]) -> Dict[str, Any]:
    latex = item.get('latex')
    ast = item.get('ast')
    omml = None
    if ast is not None and isinstance(ast, dict):
        try:
            candidate = js_ast_to_omml(ast)
            omml = candidate if _omml_has_content(candidate) else None
            if latex is None:
                latex = js_ast_to_latex(ast)
        except Exception:
            omml = None
    if latex is None and omml is None:
        raise ValueError('Each equation needs latex or ast')
    return {'latex': latex or '', 'ast': ast if isinstance(ast, dict) else {}, 'omml': omml,
            'numbered': bool(item.get('numbered', False)), 'title': item.get('title') or '', 'description': item.get('description') or '',
            'inline': bool(item.get('inline', False)), 'id': item.get('id'), 'rev': item.get('rev')}


def build_docx(title: str = '', equations: Any = None, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    items = [_prepare_item(x) for x in _equation_items(equations)]
    if not items:
        raise ValueError('At least one equation is required')
    pkg = _blank_package('docx')
    ed = DocxEditor(pkg)
    _clear_docx_body(ed)
    if options.get('numbering', True):
        ed.set_numbering_config(num.NumberingConfig(template=options.get('number_template', '({n})')))
    if title:
        _add_docx_paragraph(ed, title, style='Title')
    if options.get('description'):
        _add_docx_paragraph(ed, str(options['description']))
    records = []
    for idx, item in enumerate(items):
        rec = EquationRecord(id=item.get('id') or new_equation_id(), kind='display', ast=item['ast'], latex=item['latex'], source='editor',
                             rev=int(item.get('rev') or 1),
                             extra={'title': item['title'], 'description': item['description'], 'editor': 'Formularly', 'version': 1})
        rec = ed.insert_display_equation(latex=item['latex'], omml=item['omml'], record=rec,
                                         numbered=item['numbered'] or (options.get('numbered', False) and idx == 0),
                                         render_fallback=bool(options.get('render_fallback', False)),
                                         fontsize=float(options.get('fontsize') or 12.0), color=str(options.get('color') or 'black'))
        records.append(rec)
    if options.get('numbering', True):
        ed.renumber()
    validation = ed.validate()
    data = ed.save()
    return {'ok': True, 'format': 'docx', 'bytes': data, 'equations': [{'id': r.id, 'latex': r.latex, 'rev': r.rev} for r in records],
            'validation': validation, 'count': len(records)}


def build_pptx(title: str = '', equations: Any = None, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    items = [_prepare_item(x) for x in _equation_items(equations)]
    if not items:
        raise ValueError('At least one equation is required')
    pkg = _blank_package('pptx')
    ed = PptxEditor(pkg)
    slides = slide_parts_in_order(pkg)
    if not slides:
        raise RuntimeError('Blank PowerPoint template contains no slides')
    slide = slides[0]
    records = []
    start_y = 1600000
    step_y = int(options.get('step_y', 1300000))
    for idx, item in enumerate(items):
        rec = EquationRecord(id=item.get('id') or new_equation_id(), kind='display', ast=item['ast'], latex=item['latex'], source='editor',
                             rev=int(item.get('rev') or 1),
                             extra={'title': item['title'] or title, 'description': item['description'], 'editor': 'Formularly', 'version': 1})
        rec = ed.insert_display_equation(slide, latex=item['latex'], omml=item['omml'], record=rec,
                                         numbered=bool(item['numbered'] or (options.get('numbered', False) and idx == 0)),
                                         render_fallback=bool(options.get('render_fallback', False)),
                                         picture_shape=bool(options.get('picture_shape', False)),
                                         fontsize=float(options.get('fontsize') or 28.0), color=str(options.get('color') or 'black'),
                                         y=start_y + idx * step_y)
        records.append(rec)
    validation = ed.validate()
    data = ed.save()
    return {'ok': True, 'format': 'pptx', 'bytes': data, 'equations': [{'id': r.id, 'latex': r.latex, 'rev': r.rev} for r in records],
            'validation': validation, 'count': len(records), 'slides': len(slides)}


def open_document(path: str):
    pkg = Package(path)
    if pkg.has('word/document.xml'):
        return 'docx', DocxEditor(pkg)
    if pkg.has('ppt/presentation.xml'):
        return 'pptx', PptxEditor(pkg)
    raise ValueError(f'{path}: neither a .docx nor a .pptx package')


def inspect_document(path: str) -> Dict[str, Any]:
    kind, ed = open_document(path)
    recs = []
    for rec in ed.store:
        d = rec.to_dict()
        recs.append({k: d[k] for k in ('id', 'kind', 'latex', 'rev', 'source', 'created', 'updated') if k in d})
    return {'ok': True, 'file': str(path), 'format': kind, 'equations': ed.summary(), 'store_records': len(ed.store),
            'records': recs, 'validation': ed.validate()}


def validate_document(path: str) -> Dict[str, Any]:
    kind, ed = open_document(path)
    res = ed.validate()
    res['format'] = kind
    res['ok'] = not res.get('errors')
    return res


def renumber_document(path: str, out: Optional[str] = None, template: str = '({n})') -> Dict[str, Any]:
    kind, ed = open_document(path)
    if kind == 'docx':
        cfg = num.NumberingConfig(template=template)
        report = ed.renumber(cfg)
    else:
        report = ed.renumber_slides(number_template=template)
    ed.save(out)
    return {'ok': True, 'file': out or path, 'report': report}


def format_document(path: str, out: Optional[str] = None, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    options = options or {}
    kind, ed = open_document(path)
    report = ed.format_all(size_pt=options.get('size_pt'), color=options.get('color'), font=options.get('font'),
                           bold=options.get('bold'), italic=options.get('italic'))
    ed.save(out)
    return {'ok': True, 'file': out or path, 'report': report}


def reconcile_document(path: str, out: Optional[str] = None) -> Dict[str, Any]:
    kind, ed = open_document(path)
    report = ed.reconcile()
    ed.save(out)
    return {'ok': True, 'file': out or path, 'report': report}


def render_equation_svg(latex: Optional[str] = None, ast: Optional[Dict[str, Any]] = None, font_size: float = 12.0, color: str = '#111827', png: bool = False, png_backend: str = 'auto') -> Dict[str, Any]:
    from .eqrender import render_mathml
    from .eqbridge.latex_simple import latex_to_omml
    from .eqrender.omml import omml_to_mathml_node
    if ast is not None:
        omml = js_ast_to_omml(ast)
        latex = latex or js_ast_to_latex(ast)
    elif latex is not None:
        omml = latex_to_omml(latex, display=True)
    else:
        raise ValueError('latex or ast required')
    try:
        node = omml_to_mathml_node(omml, display=True)
        rendered = render_mathml(node, font_size_pt=font_size, dpi=300, make_png=png, color=color,
                                 png_backend=png_backend)
        return {'ok': True, 'svg': rendered.svg.decode('utf-8') if isinstance(rendered.svg, (bytes, bytearray)) else rendered.svg,
                'png': rendered.png, 'width_pt': rendered.width_pt, 'height_pt': rendered.height_pt}
    except Exception as exc:
        raise RuntimeError(f'Equation rendering failed: {exc}')


def _print_help():
    print('Usage: python3 -m equation_editor <export|inspect|validate|renumber|format|reconcile> ...')


def main(cmd: str, argv: List[str]) -> int:
    ap = argparse.ArgumentParser(prog=f'equation_editor {cmd}')
    if cmd == 'export':
        ap.add_argument('--format', choices=['docx', 'pptx'], default='docx')
        ap.add_argument('--title', default='Equation')
        ap.add_argument('--latex', default=None)
        ap.add_argument('--ast-file', default=None)
        ap.add_argument('--out', required=True)
        ap.add_argument('--numbered', action='store_true')
        ap.add_argument('--fallback', action='store_true', help='Embed SVG/PNG fallback picture')
        ap.add_argument('--description', default='')
        ap.add_argument('--fontsize', type=float, default=None)
        args = ap.parse_args(argv)
        equations = []
        if args.ast_file:
            obj = json.loads(Path(args.ast_file).read_text(encoding='utf-8'))
            if isinstance(obj, dict) and 'ast' in obj:
                equations.append({'latex': obj.get('latex'), 'ast': obj['ast'], 'description': obj.get('description', args.description)})
            elif isinstance(obj, dict) and (obj.get('type') == 'math' or 'children' in obj):
                equations.append({'latex': args.latex, 'ast': obj, 'description': args.description})
            else:
                equations = obj if isinstance(obj, list) else [obj]
        elif args.latex:
            equations.append({'latex': args.latex, 'description': args.description, 'numbered': args.numbered})
        else:
            print('Provide --latex or --ast-file', file=sys.stderr); return 2
        opts = {'numbered': args.numbered, 'render_fallback': args.fallback, 'description': args.description}
        if args.fontsize:
            opts['fontsize'] = args.fontsize
        res = build_docx(args.title, equations, opts) if args.format == 'docx' else build_pptx(args.title, equations, opts)
        Path(args.out).write_bytes(res['bytes'])
        print(json.dumps({'ok': True, 'out': args.out, 'format': args.format, 'equations': res['equations'], 'validation': res['validation']}, indent=2, ensure_ascii=False))
        return 0 if not res['validation'].get('errors') else 1
    if cmd == 'inspect':
        ap.add_argument('file')
        args = ap.parse_args(argv)
        print(json.dumps(inspect_document(args.file), indent=2, ensure_ascii=False)); return 0
    if cmd == 'validate':
        ap.add_argument('file')
        args = ap.parse_args(argv)
        res = validate_document(args.file)
        print(json.dumps(res, indent=2)); return 0 if res.get('ok') else 1
    if cmd == 'renumber':
        ap.add_argument('file'); ap.add_argument('--out', default=None); ap.add_argument('--template', default='({n})')
        args = ap.parse_args(argv)
        print(json.dumps(renumber_document(args.file, args.out, args.template), indent=2)); return 0
    if cmd == 'format':
        ap.add_argument('file'); ap.add_argument('--out', default=None); ap.add_argument('--size', type=float, default=None); ap.add_argument('--color', default=None); ap.add_argument('--font', default=None)
        args = ap.parse_args(argv)
        print(json.dumps(format_document(args.file, args.out, {'size_pt': args.size, 'color': args.color, 'font': args.font}), indent=2)); return 0
    if cmd == 'reconcile':
        ap.add_argument('file'); ap.add_argument('--out', default=None)
        args = ap.parse_args(argv)
        print(json.dumps(reconcile_document(args.file, args.out), indent=2)); return 0
    _print_help(); return 2


__all__ = ['build_docx', 'build_pptx', 'inspect_document', 'validate_document', 'renumber_document', 'format_document', 'reconcile_document', 'open_document', 'render_equation_svg']
