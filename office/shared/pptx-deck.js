// Builds a real single-slide .pptx containing a native PowerPoint equation
// (mc:AlternateContent / mc:Choice Requires="a14" / a14:m / m:oMathPara) plus the
// fallback picture shape PowerPoint expects. Reference: [MS-ODRAWXML] §2.2.5 "Math".
import {
  NS, parseXml, serializeXml, escapeAttr, escapeText, base64ToBytes, bytesToBase64,
} from "./xml.js";
import { readZip, writeZip, zipText, zipSetText } from "./zip.js";
import { astToOmml } from "./omml-adapter.js";
import { addRelationship, contentTypesEnsure } from "./word-package.js";

const EMU_PER_INCH = 914400;
const SLIDE_REL_IMAGE = `${NS.r}/image`;

function nextMediaName(entries) {
  let i = 1;
  while (entries.has(`ppt/media/eqe_fallback${i}.png`)) i++;
  return `ppt/media/eqe_fallback${i}.png`;
}

export function buildEquationAlternateContent({ ommlPpt, shapeId = 100, name = "Equation", left = 1, top = 1.5, width = 6, height = 1.2, imageRid }) {
  const x = Math.round(left * EMU_PER_INCH), y = Math.round(top * EMU_PER_INCH);
  const cx = Math.round(width * EMU_PER_INCH), cy = Math.round(height * EMU_PER_INCH);
  const xfrm = `<a:xfrm><a:off x="${x}" y="${y}"/><a:ext cx="${cx}" cy="${cy}"/></a:xfrm>`;
  return `<mc:AlternateContent xmlns:mc="${NS.mc}">` +
    `<mc:Choice xmlns:a14="${NS.a14}" Requires="a14"><p:sp>` +
      `<p:nvSpPr><p:cNvPr id="${shapeId}" name="${escapeAttr(name)}"/><p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>` +
      `<p:spPr>${xfrm}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>` +
      `<p:txBody><a:bodyPr wrap="square" lIns="0" tIns="0" rIns="0" bIns="0"><a:spAutoFit/></a:bodyPr><a:lstStyle/>` +
      `<a:p><a14:m>${ommlPpt}</a14:m><a:endParaRPr lang="en-US"/></a:p></p:txBody>` +
    `</p:sp></mc:Choice>` +
    `<mc:Fallback><p:sp>` +
      `<p:nvSpPr><p:cNvPr id="${shapeId}" name="${escapeAttr(name)}"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>` +
      `<p:spPr>${xfrm}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>` +
        `<a:blipFill><a:blip r:embed="${escapeAttr(imageRid)}"/><a:stretch><a:fillRect/></a:stretch></a:blipFill>` +
      `</p:spPr>` +
    `</p:sp></mc:Fallback></mc:AlternateContent>`;
}

export function buildEquationDeck({ templateBytes, ast, fallbackPngBase64, slidePath = "ppt/slides/slide1.xml", shapeId = 100, name = "Equation", left = 1, top = 1.5, width = 6, height = 1.2 } = {}) {
  if (!templateBytes) throw new Error("buildEquationDeck: templateBytes required");
  if (!fallbackPngBase64) throw new Error("buildEquationDeck: fallbackPngBase64 required");
  const entries = readZip(templateBytes);
  const slideXml = zipText(entries, slidePath);
  if (!slideXml) throw new Error("buildEquationDeck: slide part missing: " + slidePath);
  if (!slideXml.includes("</p:spTree>")) throw new Error("buildEquationDeck: template slide has no p:spTree");

  const a = Array.isArray(ast) ? { version: 1, display: true, nodes: ast } : { ...ast, display: true };
  const ommlPpt = astToOmml(a, { host: "ppt" });
  const mediaName = nextMediaName(entries);
  const target = "../media/" + mediaName.split("/").pop();
  const imageRid = addRelationship(entries, slidePath, SLIDE_REL_IMAGE, target);
  entries.set(mediaName, base64ToBytes(fallbackPngBase64));
  contentTypesEnsure(entries, { defaults: [{ extension: "png", contentType: "image/png" }] });

  const alt = buildEquationAlternateContent({ ommlPpt, shapeId, name, left, top, width, height, imageRid });
  const newSlideXml = slideXml.replace("</p:spTree>", `${alt}</p:spTree>`);
  zipSetText(entries, slidePath, newSlideXml);
  return writeZip([...entries.entries()].map(([n, data]) => ({ name: n, data })));
}

export function buildEquationDeckBase64(opts) {
  return bytesToBase64(buildEquationDeck(opts));
}
