/**
 * Mathematical role → Unicode Mathematical Alphanumeric glyph mapping.
 * Rendering base letters as math alphanumerics guarantees identical appearance
 * in the SVG renderer, exported SVG and PDF (no reliance on CSS font synthesis).
 */
const LATIN_UPPER = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const LATIN_LOWER = 'abcdefghijklmnopqrstuvwxyz';
const GREEK_UPPER = 'ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩ';
const GREEK_LOWER = 'αβγδεζηθικλμνξοπρστυφχψω';

const SCRIPT_UPPER_EXC = { B: 'ℬ', E: 'ℰ', F: 'ℱ', H: 'ℋ', I: 'ℐ', L: 'ℒ', M: 'ℳ', R: 'ℛ' };
const SCRIPT_LOWER_EXC = { e: 'ℯ', g: 'ℊ', o: 'ℴ' };
const FRAKTUR_UPPER_EXC = { C: 'ℭ', H: 'ℌ', I: 'ℑ', R: 'ℜ', Z: 'ℨ' };
const DOUBLE_UPPER_EXC = { C: 'ℂ', H: 'ℍ', N: 'ℕ', P: 'ℙ', Q: 'ℚ', R: 'ℝ', Z: 'ℤ' };

function mapLatin(ch, style) {
  const isUpper = ch >= 'A' && ch <= 'Z';
  const isLower = ch >= 'a' && ch <= 'z';
  if (!isUpper && !isLower) return null;
  const idx = isUpper ? ch.charCodeAt(0) - 65 : ch.charCodeAt(0) - 97;
  switch (style) {
    case 'bold': return isUpper ? 0x1D400 + idx : 0x1D41A + idx;
    case 'italic':
      if (isLower && ch === 'h') return 0x210E;
      return isUpper ? 0x1D434 + idx : 0x1D44E + idx;
    case 'bolditalic': return isUpper ? 0x1D468 + idx : 0x1D482 + idx;
    case 'script': {
      if (isUpper) {
        if (SCRIPT_UPPER_EXC[ch]) return SCRIPT_UPPER_EXC[ch].codePointAt(0);
        // The block keeps a slot for every letter; exceptions live in Letterlike Symbols.
        return 0x1D49C + idx - countScriptHolesU(ch);
      }
      if (SCRIPT_LOWER_EXC[ch]) return SCRIPT_LOWER_EXC[ch].codePointAt(0);
      return 0x1D4B6 + idx;
    }
    case 'fraktur': {
      if (isUpper) {
        if (FRAKTUR_UPPER_EXC[ch]) return FRAKTUR_UPPER_EXC[ch].codePointAt(0);
        return 0x1D504 + idx - countFrakturHolesU(ch);
      }
      return 0x1D51E + idx;
    }
    case 'double-struck': {
      if (isUpper) {
        if (DOUBLE_UPPER_EXC[ch]) return DOUBLE_UPPER_EXC[ch].codePointAt(0);
        return 0x1D538 + idx - countDoubleHolesU(ch);
      }
      return 0x1D552 + idx;
    }
    case 'sans': return isUpper ? 0x1D5A0 + idx : 0x1D5BA + idx;
    case 'sansbold': return isUpper ? 0x1D5D4 + idx : 0x1D5EE + idx;
    case 'sansitalic': return isUpper ? 0x1D608 + idx : 0x1D622 + idx;
    case 'sansbolditalic': return isUpper ? 0x1D63C + idx : 0x1D656 + idx;
    case 'mono': return isUpper ? 0x1D670 + idx : 0x1D68A + idx;
    default: return null;
  }
}

// Unicode leaves holes where a letter already exists in Letterlike Symbols.
function countScriptHolesU(ch) {
  // Script capitals exist continuously from A..Z in U+1D49C..U+1D4B5 (26 code points);
  // the holes are represented by the pre-existing letterlike characters and are NOT
  // skipped in the math alphanumeric block. Therefore no offset adjustment is needed.
  return 0;
}
function countFrakturHolesU(ch) { return 0; }
function countDoubleHolesU(ch) { return 0; }

function mapGreek(ch, style) {
  const upIdx = GREEK_UPPER.indexOf(ch);
  const loIdx = GREEK_LOWER.indexOf(ch);
  if (upIdx === -1 && loIdx === -1) return null;
  const bold = style === 'bold' || style === 'bolditalic';
  const italic = style === 'italic' || style === 'bolditalic';
  if (!bold && !italic) return null;
  if (loIdx >= 0) {
    let offset = loIdx;
    // Final sigma is inserted before sigma in the Unicode math Greek sequence.
    if (loIdx >= 17) offset += 1;
    const base = style === 'bolditalic' ? 0x1D736 : style === 'bold' ? 0x1D6C2 : 0x1D6FC;
    return base + offset;
  }
  // Uppercase Greek math alphabets include capital theta symbol after rho:
  // Α..Ρ (17), ϴ (1), Σ..Ω (8) = 26 code points.
  let offset = upIdx;
  if (upIdx >= 17) offset += 1;
  const base = style === 'bolditalic' ? 0x1D71C : style === 'bold' ? 0x1D6A8 : 0x1D6E2;
  return base + offset;
}

function mapDigit(ch, style) {
  if (ch < '0' || ch > '9') return null;
  const d = ch.charCodeAt(0) - 48;
  switch (style) {
    case 'bold': return 0x1D7CE + d;
    case 'double-struck': return 0x1D7D8 + d;
    case 'sans': return 0x1D7E2 + d;
    case 'sansbold': return 0x1D7EC + d;
    case 'mono': return 0x1D7F6 + d;
    default: return null;
  }
}

const styleGlyphs = { user1: 'mono', user2: null };

/** Choose the glyph alphabet used by the User 1 and User 2 styles. */
export function configureStyleFonts(fonts = {}) {
  const pick = font => {
    const name = String(font || '').toLowerCase();
    if (!name) return null;
    if (/mono|consol|courier|code/.test(name)) return 'mono';
    if (/sans|arial|helvet|verdana/.test(name)) return 'sans';
    if (/blackboard|double/.test(name)) return 'double-struck';
    if (/fraktur|gothic/.test(name)) return 'fraktur';
    if (/script|callig/.test(name)) return 'script';
    return null;
  };
  if ('User1' in fonts || 'user1' in fonts) styleGlyphs.user1 = pick(fonts.User1 ?? fonts.user1);
  if ('User2' in fonts || 'user2' in fonts) styleGlyphs.user2 = pick(fonts.User2 ?? fonts.user2);
}

function styleFromRole(role, style, ch) {
  if (style === 'bold') return 'bold';
  if (style === 'italic') return 'italic';
  if (style === 'bolditalic' || style === 'bold-italic') return 'bolditalic';
  switch (role) {
    case 'vector': case 'matrix': return 'bold';
    case 'tensor': return 'bolditalic';
    case 'blackboard': return 'double-struck';
    case 'fraktur': return 'fraktur';
    case 'script': return 'script';
    case 'mono': return 'mono';
    case 'sans': return 'sans';
    case 'user1': return styleGlyphs.user1;
    case 'user2': return styleGlyphs.user2;
    case 'variable':
      // Uppercase Greek is upright by convention; Latin variables and lowercase Greek are italic.
      if (GREEK_UPPER.includes(ch)) return null;
      return 'italic';
    default: return null;
  }
}

/** Map a character to its Mathematical Alphanumeric equivalent for a role. */
export function styledChar(ch, role = 'symbol', style = null) {
  if (!ch) return '';
  const cp = ch.codePointAt(0);
  // Leave characters that are already mathematical alphanumerics untouched.
  if (cp >= 0x1D400 && cp <= 0x1D7FF) return ch;
  const st = styleFromRole(role, style, ch);
  if (!st) return ch;
  let mapped = null;
  if (/^[A-Za-z]$/.test(ch)) mapped = mapLatin(ch, st);
  else if (GREEK_UPPER.includes(ch) || GREEK_LOWER.includes(ch)) mapped = mapGreek(ch, st);
  else if (/[0-9]/.test(ch)) mapped = mapDigit(ch, st);
  return mapped ? String.fromCodePoint(mapped) : ch;
}

/** Font CSS style used for characters that have no Unicode styled variant. */
export function cssFontStyle(role, style) {
  const st = style || role;
  if (st === 'bold') return { weight: 700, italic: false };
  if (st === 'italic' || role === 'variable') return { weight: 400, italic: true };
  if (role === 'vector' || role === 'matrix') return { weight: 700, italic: false };
  if (role === 'tensor') return { weight: 700, italic: true };
  return { weight: 400, italic: false };
}

export default { styledChar, cssFontStyle, configureStyleFonts };
