"""Formularly — LibreOffice Writer UNO integration.

Install the .oxt package with Tools → Extensions → Add, or copy this file into
your LibreOffice user Scripts/python folder. Workflow:
  1. Copy LaTeX to the clipboard and run "Insert Equation from Clipboard".
     The macro fetches a PNG from the Formularly service (/api/export/png),
     inserts it as an inline image, stores the LaTeX/AST JSON in document user
     properties, and tags the image description with `eqe:v1:<id>`.
  2. Select an equation image and run "Edit Selected Equation in Formularly"
     to open the browser editor with the LaTeX pre-filled; paste the updated
     LaTeX and run "Replace Selected Equation from Clipboard".
  3. "Copy LaTeX of Selected Equation" restores the source for any image.
"""
from __future__ import annotations

import base64
import json
import os
import struct
import tempfile
import time
import urllib.request
import urllib.parse
import uuid
import webbrowser

try:
    import uno  # type: ignore
    from com.sun.star.awt import Point, Size  # type: ignore
    from com.sun.star.beans import PropertyValue  # type: ignore
except Exception:  # allows import outside LibreOffice for syntax checks/tests
    uno = None

DEFAULT_SERVICE = os.environ.get('EQUATION_SERVICE_URL', 'http://127.0.0.1:8000')
TAG_PREFIX = 'eqe:v1:'
ID_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'


def _ctx():
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext('com.sun.star.bridge.UnoUrlResolver', local)
    port = int(os.environ.get('FORMULARLY_UNO_PORT', '2002'))
    ctx = resolver.resolve(f'uno:socket,host=localhost,port={port};urp;StarOffice.ComponentContext')
    desktop = ctx.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop', ctx)
    return ctx, desktop


def _current_doc():
    # When invoked from the macro selector, Basic passes no args and we use the
    # component context from the script provider; this helper supports both.
    try:
        ctx = XSCRIPTCONTEXT.getComponentContext()
        desktop = XSCRIPTCONTEXT.getDesktop()
        return ctx, desktop
    except Exception:
        return _ctx()


def _service_url():
    return os.environ.get('EQUATION_SERVICE_URL', DEFAULT_SERVICE).rstrip('/')


def _active_doc(desktop):
    """Return the current Writer document, or the first open text document."""
    try:
        doc = desktop.getCurrentComponent()
        if doc is not None:
            return doc
    except Exception:
        pass
    try:
        comps = desktop.getComponents().createEnumeration()
        while comps.hasMoreElements():
            comp = comps.nextElement()
            try:
                if comp.supportsService('com.sun.star.text.TextDocument'):
                    return comp
            except Exception:
                continue
    except Exception:
        pass
    return None


def _clipboard_text(ctx):
    try:
        clip = ctx.ServiceManager.createInstanceWithContext('com.sun.star.datatransfer.clipboard.SystemClipboard', ctx)
        data = clip.getContents()
        if data is None:
            return ''
        for f in data.getTransferDataFlavors():
            mime = (f.MimeType or '').lower()
            if not mime.startswith('text/plain'):
                continue
            raw = data.getTransferData(f)
            if isinstance(raw, bytes):
                if 'utf-16' in mime:
                    enc = 'utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-16-le'
                else:
                    enc = 'utf-8'
                return raw.decode(enc, errors='replace')
            return str(raw)
    except Exception:
        pass
    return ''


def _set_clipboard_text(ctx, text):
    """Copy *text* to the clipboard through a hidden scratch document.

    LibreOffice's own copy provides a transferable the system clipboard can
    read back on every platform; a script-implemented XTransferable is not
    readable again in headless mode.
    """
    try:
        desktop = ctx.ServiceManager.createInstanceWithContext('com.sun.star.frame.Desktop', ctx)
        hidden = PropertyValue()
        hidden.Name = 'Hidden'
        hidden.Value = True
        scratch = desktop.loadComponentFromURL('private:factory/swriter', '_blank', 0, (hidden,))
        try:
            scratch.getText().setString(text)
            controller = scratch.getCurrentController()
            cursor = scratch.getText().createTextCursor()
            cursor.gotoEnd(True)
            controller.select(cursor)
            helper = ctx.ServiceManager.createInstanceWithContext('com.sun.star.frame.DispatchHelper', ctx)
            helper.executeDispatch(controller.getFrame(), '.uno:Copy', '', 0, ())
        finally:
            scratch.close(True)
        return
    except Exception:
        pass
    try:
        clip = ctx.ServiceManager.createInstanceWithContext('com.sun.star.datatransfer.clipboard.SystemClipboard', ctx)
        from com.sun.star.datatransfer import DataFlavor  # type: ignore
        flavor = DataFlavor()
        flavor.MimeType = 'text/plain;charset=utf-8'
        flavor.HumanPresentableName = 'Unicode text'
        clip.setContents(_ClipboardContent(text, flavor), None)
    except Exception:
        pass


class _ClipboardContent:
    def __init__(self, text, flavor):
        self._text = text
        self._flavor = flavor

    def getTransferDataFlavors(self):
        return (self._flavor,)

    def getTransferData(self, flavor):
        return self._text.encode('utf-8')

    def isComplex(self):
        return False

    def getTypes(self):
        return (uno.getTypeByName('com.sun.star.datatransfer.XTransferable'),)

    def getImplementationId(self):
        return bytes(16)


def _render_png(latex, title='Equation'):
    payload = json.dumps({'latex': latex, 'title': title, 'font_size': 28}).encode('utf-8')
    req = urllib.request.Request(_service_url() + '/api/export/png', data=payload, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=25) as resp:
        if resp.status != 200:
            raise RuntimeError(f'Render service returned HTTP {resp.status}')
        return resp.read()


def _store_prop(doc, key, value):
    try:
        props = doc.getDocumentProperties().getUserDefinedProperties()
        if props.getPropertySetInfo().hasPropertyByName(key):
            props.setPropertyValue(key, value)
        else:
            props.addProperty(key, 0, value)
    except Exception:
        pass


def _get_prop(doc, key):
    try:
        props = doc.getDocumentProperties().getUserDefinedProperties()
        if props.getPropertySetInfo().hasPropertyByName(key):
            return props.getPropertyValue(key)
    except Exception:
        pass
    return None


def _png_size(png_bytes):
    try:
        if png_bytes[:8] == b'\x89PNG\r\n\x1a\n' and png_bytes[12:16] == b'IHDR':
            width, height = struct.unpack('>II', png_bytes[16:24])
            if width > 0 and height > 0:
                return width, height
    except Exception:
        pass
    return None


def _selected_shape(doc):
    try:
        controller = doc.getCurrentController()
        sel = controller.getSelection()
        if sel is None:
            return None
        if hasattr(sel, 'getCount'):
            if sel.getCount() == 0:
                return None
            sel = sel.getByIndex(0)
        sel.getPropertyValue('Description')
        return sel
    except Exception:
        return None


def _shape_description(shape):
    try:
        return shape.getPropertyValue('Description') or ''
    except Exception:
        return ''


def _shape_title(shape):
    try:
        return shape.getPropertyValue('Title') or ''
    except Exception:
        return ''


def _find_tagged_shape(doc, tag_id=None):
    try:
        shapes = doc.getDrawPage()
        for i in range(shapes.getCount()):
            shp = shapes.getByIndex(i)
            desc = (_shape_title(shp) + ' ' + _shape_description(shp)).strip()
            if TAG_PREFIX in desc:
                if tag_id is None or (TAG_PREFIX + tag_id) in desc:
                    return shp
    except Exception:
        pass
    try:
        graphics = doc.getGraphicObjects()
        for name in graphics.getElementNames():
            shp = graphics.getByName(name)
            desc = (_shape_title(shp) + ' ' + _shape_description(shp)).strip()
            if TAG_PREFIX in desc:
                if tag_id is None or (TAG_PREFIX + tag_id) in desc:
                    return shp
    except Exception:
        pass
    return None


def _insert_image(doc, png_bytes, latex, title='Equation', existing_shape=None):
    ctx, desktop = _current_doc()
    doc = doc or _active_doc(desktop)
    eq_id = 'eq_' + ''.join(ID_ALPHABET[b % 32] for b in os.urandom(12))
    rev = 1
    if existing_shape is not None:
        try:
            old = _shape_description(existing_shape)
            if TAG_PREFIX in old:
                eq_id = old.split(TAG_PREFIX, 1)[1].split()[0]
                raw = _get_prop(doc, 'eqe:' + eq_id)
                if raw:
                    try:
                        rev = int(json.loads(raw).get('rev', 1)) + 1
                    except Exception:
                        pass
        except Exception:
            pass
    # Store the PNG in the system temporary directory for this platform.
    fname = os.path.join(tempfile.gettempdir(), f'eqe_{uuid.uuid4().hex[:8]}.png')
    with open(fname, 'wb') as f:
        f.write(png_bytes)
    try:
        provider = ctx.ServiceManager.createInstanceWithContext('com.sun.star.graphic.GraphicProvider', ctx)
        pv = PropertyValue()
        pv.Name = 'URL'
        try:
            pv.Value = uno.systemPathToFileUrl(fname)
        except Exception:
            pv.Value = 'file://' + urllib.request.pathname2url(fname)
        graphic = provider.queryGraphic((pv,))
        if graphic is None:
            raise RuntimeError('Formularly service returned an image LibreOffice cannot read')
        dims = _png_size(png_bytes)
        shp = None
        if existing_shape is not None:
            try:
                existing_shape.setPropertyValue('Graphic', graphic)
                shp = existing_shape
            except Exception:
                shp = None
        if shp is None:
            shp = doc.createInstance('com.sun.star.text.TextGraphicObject')
            if shp is None:
                raise RuntimeError('Cannot create a text graphic object')
            shp.setPropertyValue('Graphic', graphic)
            try:
                shp.setPropertyValue('AnchorType', uno.Enum('com.sun.star.text.TextContentAnchorType', 'AS_CHARACTER'))
            except Exception:
                pass
            shp.setPropertyValue('Title', title)
            shp.setPropertyValue('Description', f'{TAG_PREFIX}{eq_id}')
            height = 3500
            width = 9000
            if dims:
                width = max(200, int(round(height * dims[0] / dims[1])))
            try:
                shp.setPropertyValue('Width', width)
                shp.setPropertyValue('Height', height)
            except Exception:
                pass
            text = doc.getText()
            cursor = doc.getCurrentController().getViewCursor()
            text.insertTextContent(cursor, shp, False)
        else:
            try:
                shp.setPropertyValue('Title', title)
                shp.setPropertyValue('Description', f'{TAG_PREFIX}{eq_id}')
                if dims:
                    cur_height = int(shp.getPropertyValue('Height') or 0)
                    if cur_height > 0:
                        shp.setPropertyValue('Width', max(200, int(round(cur_height * dims[0] / dims[1]))))
            except Exception:
                pass
        _store_prop(doc, 'eqe:' + eq_id, json.dumps({
            'id': eq_id,
            'latex': latex,
            'title': title,
            'rev': rev,
            'updatedAt': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        }))
        return eq_id
    finally:
        try:
            os.remove(fname)
        except Exception:
            pass


def insert_from_clipboard(*args):
    ctx, desktop = _current_doc()
    doc = _active_doc(desktop)
    if doc is None:
        raise RuntimeError('Open a Writer document first.')
    latex = _clipboard_text(ctx).strip()
    if not latex:
        raise RuntimeError('Clipboard is empty. Copy a LaTeX equation first.')
    png = _render_png(latex)
    _insert_image(doc, png, latex)
    return None


def replace_selected_from_clipboard(*args):
    ctx, desktop = _current_doc()
    doc = _active_doc(desktop)
    if doc is None:
        raise RuntimeError('Open a Writer document first.')
    latex = _clipboard_text(ctx).strip()
    if not latex:
        raise RuntimeError('Clipboard is empty. Copy a LaTeX equation first.')
    shape = _selected_shape(doc)
    if shape is None:
        return insert_from_clipboard()
    png = _render_png(latex)
    _insert_image(doc, png, latex, existing_shape=shape)
    return None


def edit_selected(*args):
    ctx, desktop = _current_doc()
    doc = _active_doc(desktop)
    if doc is None:
        raise RuntimeError('Open a Writer document first.')
    shape = _selected_shape(doc) or _find_tagged_shape(doc)
    if shape is None:
        raise RuntimeError('Select an equation image inserted by Formularly first.')
    desc = _shape_description(shape) + ' ' + _shape_title(shape)
    latex = ''
    if TAG_PREFIX in desc:
        eq_id = desc.split(TAG_PREFIX, 1)[1].split()[0]
        raw = _get_prop(doc, 'eqe:' + eq_id)
        if raw:
            try:
                latex = json.loads(raw).get('latex', '')
            except Exception:
                pass
    url = _service_url() + '/?latex=' + urllib.parse.quote(latex, safe='')
    webbrowser.open(url)
    _set_clipboard_text(ctx, latex)
    return None


def copy_selected_latex(*args):
    ctx, desktop = _current_doc()
    doc = _active_doc(desktop)
    if doc is None:
        raise RuntimeError('Open a Writer document first.')
    shape = _selected_shape(doc) or _find_tagged_shape(doc)
    if shape is None:
        raise RuntimeError('Select an equation image first.')
    desc = _shape_description(shape)
    latex = ''
    if TAG_PREFIX in desc:
        eq_id = desc.split(TAG_PREFIX, 1)[1].split()[0]
        raw = _get_prop(doc, 'eqe:' + eq_id)
        if raw:
            try:
                latex = json.loads(raw).get('latex', '')
            except Exception:
                pass
    _set_clipboard_text(ctx, latex)
    return None


def open_editor(*args):
    webbrowser.open(_service_url() + '/')
    return None


# LibreOffice Python script container expects a g_exportedScripts tuple.
g_exportedScripts = (insert_from_clipboard, replace_selected_from_clipboard, edit_selected, copy_selected_latex, open_editor)
