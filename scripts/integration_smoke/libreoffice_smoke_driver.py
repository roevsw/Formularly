"""In-process smoke test for the Formularly LibreOffice extension.

Runs inside LibreOffice (location=user) so XSCRIPTCONTEXT, the clipboard and
the script provider behave exactly as they do from the menu.
"""
import json
import os
import time
import traceback
import urllib.parse
import uno
import unohelper
from com.sun.star.beans import PropertyValue
from com.sun.star.datatransfer import XTransferable, DataFlavor

TAG = "eqe:v1:"
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append({"name": name, "ok": bool(ok), "detail": str(detail)})
    print(("PASS " if ok else "FAIL ") + name + ((" :: " + str(detail)) if detail else ""))


def set_clipboard(ctx, desktop, text):
    """Put text on the office clipboard the way a user copy does."""
    scratch = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, ())
    try:
        scratch.getText().setString(text)
        ctrl = scratch.getCurrentController()
        cur = scratch.getText().createTextCursor()
        cur.gotoEnd(True)
        ctrl.select(cur)
        helper = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.frame.DispatchHelper", ctx)
        helper.executeDispatch(ctrl.getFrame(), ".uno:Copy", "", 0, ())
    finally:
        scratch.close(True)


def clipboard_flavors(ctx):
    clip = ctx.ServiceManager.createInstanceWithContext(
        "com.sun.star.datatransfer.clipboard.SystemClipboard", ctx)
    data = clip.getContents()
    if data is None:
        return ""
    for f in data.getTransferDataFlavors():
        if f.MimeType.startswith("text/plain"):
            raw = data.getTransferData(f)
            if isinstance(raw, bytes):
                enc = "utf-8"
                if "utf-16" in f.MimeType.lower():
                    enc = "utf-16"
                return raw.decode(enc, "replace")
            return str(raw)
    return ""


def script_url(pkg, func):
    return ("vnd.sun.star.script:%s|Scripts|python|equation_editor_uno.py$%s"
            "?language=Python&location=user:uno_packages" % (pkg, func))


def invoke(ctx, pkg, func):
    smgr = ctx.ServiceManager
    factory = smgr.createInstanceWithContext(
        "com.sun.star.script.provider.MasterScriptProviderFactory", ctx)
    prov = factory.createScriptProvider("")
    script = prov.getScript(script_url(pkg, func))
    return script.invoke((), (), ())


def prop_get(obj, name, default=None):
    try:
        return obj.getPropertyValue(name)
    except Exception:
        try:
            return getattr(obj, name)
        except Exception:
            return default


def shape_info(shp):
    info = {}
    for key in ("Title", "Description"):
        info[key] = prop_get(shp, key)
    geom = None
    try:
        w = int(shp.getPropertyValue("Width"))
        h = int(shp.getPropertyValue("Height"))
        geom = [w, h]
    except Exception as exc:
        geom = "err:%r" % (exc,)
    info["geom"] = geom
    try:
        info["anchor"] = str(shp.getPropertyValue("AnchorType"))
    except Exception as exc:
        info["anchor"] = "err:%r" % (exc,)
    g = prop_get(shp, "Graphic")
    info["has_graphic"] = g is not None
    return info


def user_props(doc):
    props = doc.getDocumentProperties().getUserDefinedProperties()
    out = {}
    try:
        for p in props.getPropertySetInfo().getProperties():
            out[p.Name] = props.getPropertyValue(p.Name)
    except Exception as exc:
        out["__error__"] = repr(exc)
    return out


def all_shapes(doc):
    out = []
    try:
        go = doc.getGraphicObjects()
        for n in go.getElementNames():
            out.append(go.getByName(n))
    except Exception:
        pass
    if not out:
        page = doc.getDrawPage()
        for i in range(page.getCount()):
            out.append(page.getByIndex(i))
    return out


def find_shape(doc):
    shapes = all_shapes(doc)
    return shapes[0] if shapes else None


def cfg_value(node, name):
    try:
        return node.getPropertyValue(name)
    except Exception:
        return node.getByName(name)


def check_addons(ctx):
    try:
        cp = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.configuration.ConfigurationProvider", ctx)
        pv = PropertyValue()
        pv.Name = "nodepath"
        pv.Value = "/org.openoffice.Office.Addons/AddonUI/OfficeMenuBar/org.equationeditor.libreoffice"
        acc = cp.createInstanceWithArguments(
            "com.sun.star.configuration.ConfigurationAccess", (pv,))
        title = cfg_value(acc, "Title")
        check("Addons menu registered", title == "~Formularly", title)
        sub = cfg_value(acc, "Submenu")
        names = list(sub.getElementNames())
        check("Addons submenu has 4 commands", len(names) == 4, names)
        factory = ctx.ServiceManager.createInstanceWithContext(
            "com.sun.star.script.provider.MasterScriptProviderFactory", ctx)
        prov = factory.createScriptProvider("")
        resolved = 0
        details = []
        for n in sorted(names):
            node = sub.getByName(n)
            t = cfg_value(node, "Title")
            cmd = cfg_value(node, "URL")
            try:
                prov.getScript(cmd)
                resolved += 1
                details.append("%s -> ok" % t)
            except Exception as exc:
                details.append("%s -> %s" % (t, str(exc)[:120]))
        check("Addons menu URLs resolve", resolved == len(names), "; ".join(details))
    except Exception as exc:
        check("Addons menu registered", False, repr(exc))


def run(*_args):
    ctx = XSCRIPTCONTEXT.getComponentContext()
    desktop = XSCRIPTCONTEXT.getDesktop()
    pkg = os.environ.get("LO_SMOKE_PKG", "formularly-libreoffice.oxt")
    out_path = os.environ.get("LO_SMOKE_OUT", "")
    results = RESULTS
    del results[:]
    doc = None
    try:
        check("service url", True, os.environ.get("EQUATION_SERVICE_URL", "(default)"))
        doc = desktop.loadComponentFromURL("private:factory/swriter", "_blank", 0, ())
        check("writer document loaded", doc is not None)
        ctrl = doc.getCurrentController()
        check_addons(ctx)

        # 1. Insert from clipboard through the script provider (menu path).
        set_clipboard(ctx, desktop, "x^2+1")
        check("clipboard set", clipboard_flavors(ctx) == "x^2+1", repr(clipboard_flavors(ctx)))
        invoke(ctx, pkg, "insert_from_clipboard")
        shapes = all_shapes(doc)
        check("insert_from_clipboard creates one shape", len(shapes) == 1, len(shapes))
        shp = find_shape(doc)
        info = shape_info(shp) if shp is not None else {}
        check("insert: title is Equation", info.get("Title") == "Equation", info.get("Title"))
        desc = info.get("Description") or ""
        check("insert: description tagged eqe:v1:", desc.startswith(TAG), desc)
        eq_id = desc[len(TAG):].split()[0] if desc.startswith(TAG) else ""
        check("insert: equation id non-empty", bool(eq_id), eq_id)
        check("insert: shape has graphic", info.get("has_graphic") is True, info.get("has_graphic"))
        props = user_props(doc)
        raw = props.get("eqe:" + eq_id)
        rec = {}
        try:
            rec = json.loads(raw or "{}")
        except Exception as exc:
            rec = {"__parse_error__": repr(exc)}
        check("insert: user property stored", raw is not None, sorted(k for k in props if k.startswith("eqe:")))
        check("insert: stored latex", rec.get("latex") == "x^2+1", rec.get("latex"))
        check("insert: stored id matches", rec.get("id") == eq_id, (rec.get("id"), eq_id))
        check("insert: stored timestamp UTC", str(rec.get("updatedAt", "")).endswith("Z"), rec.get("updatedAt"))
        try:
            gcount = doc.getGraphicObjects().getCount()
        except Exception as exc:
            gcount = "err:%r" % (exc,)
        check("insert: anchored graphic object exists", gcount == 1, gcount)
        try:
            anchor = str(shp.getPropertyValue("AnchorType"))
            check("insert: inline (as-character) anchor", "AS_CHARACTER" in anchor, anchor)
            w = int(shp.getPropertyValue("Width")); h = int(shp.getPropertyValue("Height"))
            check("insert: width follows image aspect ratio", h == 3500 and abs(w - round(3500 * 287 / 112)) <= 2, (w, h))
        except Exception as exc:
            check("insert: size/anchor readable", False, repr(exc))

        # 2. copy_selected_latex
        ctrl.select(shp)
        set_clipboard(ctx, desktop, " ")
        invoke(ctx, pkg, "copy_selected_latex")
        got = clipboard_flavors(ctx)
        check("copy_selected_latex restores latex", got == "x^2+1", repr(got))

        # 3. edit_selected
        set_clipboard(ctx, desktop, " ")
        ctrl.select(shp)
        invoke(ctx, pkg, "edit_selected")
        got = clipboard_flavors(ctx)
        check("edit_selected copies latex", got == "x^2+1", repr(got))
        blog = os.environ.get("LO_BROWSER_LOG", "")
        if blog and os.path.isfile(blog):
            urls = open(blog, encoding="utf-8").read().splitlines()
            want = "?latex=" + urllib.parse.quote("x^2+1", safe="")
            check("edit_selected opens editor with pre-filled latex", urls and urls[-1].endswith(want), urls[-1] if urls else "")

        # 4. replace_selected_from_clipboard
        set_clipboard(ctx, desktop, r"\frac{a}{b}")
        shp = find_shape(doc)
        ctrl = doc.getCurrentController()
        ctrl.select(shp)
        ctrl = doc.getCurrentController()
        ctrl.select(doc.getDrawPage().getByIndex(0))
        invoke(ctx, pkg, "replace_selected_from_clipboard")
        shapes2 = all_shapes(doc)
        check("replace keeps one shape", len(shapes2) == 1, len(shapes2))
        shp2 = find_shape(doc)
        info2 = shape_info(shp2) if shp2 is not None else {}
        desc2 = info2.get("Description") or ""
        check("replace keeps equation id", desc2.startswith(TAG + eq_id), desc2)
        props2 = user_props(doc)
        try:
            rec2 = json.loads(props2.get("eqe:" + eq_id) or "{}")
        except Exception:
            rec2 = {}
        check("replace updates stored latex", rec2.get("latex") == r"\frac{a}{b}", rec2.get("latex"))
        check("replace bumps revision", rec2.get("rev") == 2, rec2.get("rev"))
        check("replace keeps graphic", info2.get("has_graphic") is True, info2.get("has_graphic"))
        set_clipboard(ctx, desktop, " ")
        ctrl2 = doc.getCurrentController()
        ctrl2.select(shp2)
        invoke(ctx, pkg, "edit_selected")
        blog2 = os.environ.get("LO_BROWSER_LOG", "")
        if blog2 and os.path.isfile(blog2):
            urls2 = open(blog2, encoding="utf-8").read().splitlines()
            want2 = "?latex=" + urllib.parse.quote(r"\frac{a}{b}", safe="")
            check("edit_selected after replace uses new latex", urls2 and urls2[-1].endswith(want2), urls2[-1] if urls2 else "")

        # 5. save to odt, close, reopen
        out_doc = os.environ.get("LO_SMOKE_DOC", "")
        if out_doc:
            p = PropertyValue()
            p.Name = "FilterName"
            p.Value = "writer8"
            doc.storeToURL(uno.systemPathToFileUrl(out_doc), (p,))
            check("document saved to odt", os.path.isfile(out_doc), out_doc)
            doc.close(True)
            doc = desktop.loadComponentFromURL(uno.systemPathToFileUrl(out_doc), "_blank", 0, ())
            shapes3 = all_shapes(doc)
            check("reopen: one shape", len(shapes3) == 1, len(shapes3))
            shp3 = find_shape(doc)
            info3 = shape_info(shp3)
            check("reopen: description kept", (info3.get("Description") or "").startswith(TAG + eq_id), info3.get("Description"))
            props3 = user_props(doc)
            try:
                rec3 = json.loads(props3.get("eqe:" + eq_id) or "{}")
            except Exception:
                rec3 = {}
            check("reopen: stored latex kept", rec3.get("latex") == r"\frac{a}{b}", rec3.get("latex"))
            check("reopen: graphic present", info3.get("has_graphic") is True)

        # 6. replace with no selection inserts a second equation
        try:
            ctrl = doc.getCurrentController()
            ctrl.select(doc.getText().createTextCursor())
        except Exception:
            pass
        set_clipboard(ctx, desktop, r"\int_{-\infty}^{\infty} e^{-x^2} dx = \sqrt{\pi}")
        try:
            invoke(ctx, pkg, "replace_selected_from_clipboard")
            n = len(all_shapes(doc))
            check("replace with cursor selection inserts new shape", n == 2, n)
        except Exception as exc:
            check("replace with cursor selection inserts new shape", False, repr(exc))

    except Exception as exc:
        check("driver completed without exception", False, "%s: %s" % (type(exc).__name__, exc))
        traceback.print_exc()
    finally:
        if doc is not None:
            try:
                doc.close(True)
            except Exception:
                pass
        summary = {"ok": all(r["ok"] for r in RESULTS), "results": list(RESULTS)}
        if out_path:
            with open(out_path, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, indent=2)
        print("SUMMARY %d/%d" % (sum(1 for r in RESULTS if r["ok"]), len(RESULTS)))
    return 0


g_exportedScripts = (run,)
