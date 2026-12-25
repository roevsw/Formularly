"""OOXML namespaces, relationship types and content types used by eqbridge."""

# --- element namespaces -----------------------------------------------------
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
WP14 = "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"
PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
A14 = "http://schemas.microsoft.com/office/drawing/2010/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
ASVG = "http://schemas.microsoft.com/office/drawing/2016/SVG/main"
WPS = "http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
WPG = "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"
V = "urn:schemas-microsoft-com:vml"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
P15 = "http://schemas.microsoft.com/office/powerpoint/2012/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
PR = "http://schemas.openxmlformats.org/package/2006/relationships"
DS = "http://schemas.openxmlformats.org/officeDocument/2006/customXml"
XML = "http://www.w3.org/XML/1998/namespace"
MEQ = "urn:openmath:eq:1"                       # our custom XML namespace
M2004 = "http://schemas.microsoft.com/office/2004/12/omml"  # Office HTML clipboard OMML

PREFIX = {
    W: "w", M: "m", R: "r", WP: "wp", WP14: "wp14", A: "a", PIC: "pic",
    MC: "mc", A14: "a14", P: "p", ASVG: "asvg", WPS: "wps", WPG: "wpg",
    V: "v", W14: "w14", W15: "w15", P14: "p14", P15: "p15", CT: "ct",
    PR: "pr", DS: "ds", XML: "xml", MEQ: "meq", M2004: "m",
}

# MCE prefixes that this library understands when selecting mc:Choice.
# (a14 is the PowerPoint 2010 math namespace; wps/wpg 2010 Word shapes, etc.)
UNDERSTOOD_REQUIRES = {
    "a14", "wp14", "w14", "w15", "w16", "w16se", "w16cid", "w16cex",
    "w16sdtdh", "w16du", "p14", "p15", "p16", "asvg", "wps", "wpg",
    "m", "w", "a", "p", "r", "wp", "pic", "mc",
}

# --- relationship types -----------------------------------------------------
RT_CUSTOM_XML = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml"
RT_CUSTOM_XML_PROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXmlProps"
RT_IMAGE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RT_TAGS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tags"
RT_HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"
RT_HEADER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/header"
RT_FOOTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer"
RT_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
RT_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
RT_OFFICE_DOCUMENT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"

# --- content types ----------------------------------------------------------
CT_CUSTOM_XML_PROPS = "application/vnd.openxmlformats-officedocument.customXmlProperties+xml"
CT_TAGS = "application/vnd.openxmlformats-officedocument.presentationml.tags+xml"
CT_PNG = "image/png"
CT_SVG = "image/svg+xml"
CT_XML = "application/xml"
CT_RELS = "application/vnd.openxmlformats-package.relationships+xml"
# [Content_Types].xml has no content-type entry of its own in the package.
CT_CONTENT_TYPES = "application/vnd.openxmlformats-officedocument.package.contentTypes+xml"

# OMML element local names that are "math units" (what a user sees as one equation)
MATH_UNIT_TAGS = {"oMathPara", "oMath"}
