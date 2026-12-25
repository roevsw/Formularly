// PowerPoint Office.js add-in logic. PowerPoint has no getOoxml/insertOoxml for
// shapes, so Formularly's own equation slides are built by the local service
// (OLE object + vector EMF picture + payload) and inserted with
// Presentation.insertSlidesFromBase64 (PowerPointApi 1.2). Metadata can be
// attached to shapes via tags (1.3) and shape customXmlParts (1.7).
import { escapeAttr, base64ToBytes } from "./xml.js";
import { parseMetaXml, buildMetaXml, namespaceForId, tagForId, idFromTag, parseAltTextReference, isValidEquationId } from "./equation-meta.js";
import { insertOwnEquationSlide, powerpointCustomXmlSupported, savePresentationEquationMeta, readPresentationEquationMeta } from "./own-equation.js";

export const PPTX_CAPABILITIES = Object.freeze({
  slideInsertFromBase64: { apiSet: "PowerPointApi 1.2", production: true },
  shapeTags: { apiSet: "PowerPointApi 1.3", production: true },
  shapeCustomXmlParts: { apiSet: "PowerPointApi 1.7", production: true },
  getSelectedShapes: { apiSet: "PowerPointApi 1.5", production: true },
  addPicture: { apiSet: "PowerPointApi BETA", production: false },
  getOoxml: null,
  insertOoxml: null,
});

export function capabilityReport(isSetSupported) {
  const has = (v) => { try { return !!isSetSupported("PowerPointApi", v); } catch { return false; } };
  return {
    slideInsertFromBase64: has("1.2"),
    shapeTags: has("1.3"),
    getSelectedShapes: has("1.5"),
    shapeCustomXmlParts: has("1.7"),
    presentationCustomXmlParts: has("1.7"),
    notes: [
      "No PowerPointApi requirement set exposes Shape/Range getOoxml or insertOoxml.",
      "Formularly's own equation slides are built by the local service and inserted with insertSlidesFromBase64.",
      "Shape.customXmlParts is PowerPointApi 1.7: supported on web, Windows 2412+, Mac 16.92+; unavailable on iPad and volume-licensed/LTSC builds per Learn requirement-set table.",
    ],
  };
}

export async function saveEquationMetaOnShape(context, shape, meta) {
  const tagId = meta.id;
  const rev = String(meta.rev ?? 1);
  // Canonical PowerPoint tags written by the native document services.
  shape.tags.add("FEQ_ID", tagId);
  shape.tags.add("FEQ_REV", rev);
  shape.tags.add("FEQ_KIND", meta.display === false ? "inline" : "display");
  const hash = meta.hash || meta.ommlSha256 || meta.sha256 || "";
  if (hash) shape.tags.add("FEQ_HASH", hash);
  const xml = buildMetaXml({ ...meta, host: "powerpoint" });
  // customXmlParts on a shape is PowerPointApi 1.7; feature-detect at runtime.
  let stored = "tags";
  if (powerpointCustomXmlSupported(context) && shape.customXmlParts) {
    const scoped = shape.customXmlParts.getByNamespace(namespaceForId(meta.id));
    const existing = scoped.getOnlyItemOrNullObject();
    existing.load("id");
    await context.sync();
    if (existing.isNullObject) shape.customXmlParts.add(xml);
    else existing.setXml(xml);
    await context.sync();
    stored = "tags+customXmlPart";
  } else {
    await context.sync();
  }
  let presentationStored = false;
  try {
    const mirrored = await savePresentationEquationMeta(context, meta);
    presentationStored = !!mirrored.stored;
  } catch {
    presentationStored = false;
  }
  return {
    stored, presentationStored, id: meta.id, namespace: namespaceForId(meta.id),
  };
}

async function readFirstTag(context, shape, keys) {
  for (const key of keys) {
    const tag = shape.tags.getItemOrNullObject(key);
    tag.load("key,value");
    await context.sync();
    if (!tag.isNullObject && tag.value != null && String(tag.value) !== "") {
      return { key, value: String(tag.value) };
    }
  }
  return null;
}

export async function readEquationMetaFromShape(context, shape) {
  let idHit = await readFirstTag(context, shape, ["FEQ_ID", "eqe.id", "MEQ_EQUATION", "EQE_ID"]);
  let revHit = await readFirstTag(context, shape, ["FEQ_REV", "eqe.rev", "MEQ_REV", "EQE_REV"]);
  if (!idHit) {
    const fromName = parseAltTextReference(shape.name || "");
    if (fromName && isValidEquationId(fromName.id)) {
      idHit = { key: "shape-name", value: fromName.id };
      if (fromName.rev != null && !revHit) revHit = { key: "shape-name", value: String(fromName.rev) };
    }
  }
  if (!idHit) return { found: false, reason: "shape-has-no-equation-id-tag" };
  const id = idHit.value || null;
  let metadata = null, xml = null, metaSource = "none";
  if (id && powerpointCustomXmlSupported(context) && shape.customXmlParts) {
    const part = shape.customXmlParts.getByNamespace(namespaceForId(id)).getOnlyItemOrNullObject();
    part.load("id");
    await context.sync();
    if (!part.isNullObject) {
      const r = part.getXml();
      await context.sync();
      xml = r.value;
      try {
        metadata = parseMetaXml(xml);
        if (metadata) metaSource = "shape-customXmlPart";
      } catch { metadata = null; }
    }
  }
  if (id && !metadata) {
    try {
      const fromPresentation = await readPresentationEquationMeta(context, id);
      if (fromPresentation && fromPresentation.metadata) {
        metadata = fromPresentation.metadata;
        xml = fromPresentation.xml;
        metaSource = "presentation-customXmlPart";
      }
    } catch { metadata = null; }
  }
  return {
    found: true, id, tag: tagForId(id),
    rev: Number(revHit ? revHit.value : 0) || metadata?.rev || null,
    metadata, metaXml: xml, metaSource,
  };
}

export async function getSelectedShapeOrNull(context) {
  const coll = context.presentation.getSelectedShapes();
  coll.load("items/id,items/name");
  await context.sync();
  return coll.items[0] || null;
}

// Insert a new slide holding Formularly's own equation (OLE object + vector
// picture + payload) through the local service and insertSlidesFromBase64.
export async function insertEquationAsNewSlide(context, {
  templatePptxBase64 = null, ast = null, latex = null, title = 'Formularly equation',
  fallbackPngBase64 = null, targetSlideId = null, picture = null, platform = null,
  fetchImpl = null, baseUrl = '',
} = {}) {
  const result = await insertOwnEquationSlide(context, {
    latex, ast, title, targetSlideId, picture, platform, fetchImpl, baseUrl,
  });
  return { ...result, templatePptxBase64, fallbackPngBase64 };
}

// In-place edit strategy report used by the taskpane to pick a path at runtime.
export function inPlaceEditStrategy() {
  return {
    wordDesktop: "Formularly own equation inserted with insertFileFromBase64; metadata in customXmlParts; double-click runs the Formularly OLE server.",
    wordWeb: "Formularly own equation inserted through the local service; open or edit through the add-in pane and the single-use open link.",
    powerpointNative: "Formularly own equation slide built by the local service and inserted with insertSlidesFromBase64; editing the stored equation happens in Formularly, which rewrites the data and picture.",
    powerpointMetadata: "shape.tags (1.3) + shape.customXmlParts (1.7) persist the equation id, revision and JSON next to the shape.",
    powerpointFallback: "The p:pic fallback with the vector EMF picture is part of the own equation frame.",
  };
}

