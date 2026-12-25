/**
 * Symbol-palette ordering.
 *
 * The Unicode symbol table is stored in code-point order, which opens with
 * ASCII punctuation and archaic Greek letters. The palette should instead open
 * with the symbols people reach for most often: common maths symbols come
 * first, ordinary symbols follow, and ASCII punctuation, whitespace and
 * archaic Greek are placed last. Every symbol remains searchable and remains
 * available under its filter.
 */

// Constants, arithmetic and calculus, then relations, sets/logic, arrows,
// Greek letters, geometry/letterlike and a few extras. Every entry exists in
// app/data/symbols.json.
export const COMMON_MATH_SYMBOLS = [
  ...'π∞±∓×÷−√∛∜∑∏∐∫∬∭∮∯∰∂∇′″‴',
  ...'≠≈≡≤≥∼≅∝≃',
  ...'∈∉∋⊂⊆⊃⊇∪∩∅∀∃∄∧∨¬',
  ...'→←↔⇒⇔↦↑↓⇌⇄',
  ...'αβγδεζηθικλμνξορστυφχψω',
  ...'ΓΔΘΛΞΠΣΦΨΩ',
  ...'∠⊥∥∣∤‖∴∵∘⊕⊗⊙⊖⊘ℝℕℤℚℂℓ℘ℵ∟∡',
  ...'∆ℎℜℑ',
];

const COMMON_RANK = new Map(COMMON_MATH_SYMBOLS.map((ch, index) => [ch, index]));

// Characters that are valid input but a poor first impression: keyboard
// punctuation, whitespace and archaic Greek letters.
const DEMOTED_CHARS = new Set(['#', '$', '%', '&', '_', '{', '|', '}']);
const ARCHAIC_GREEK_RANGES = [
  [0x0370, 0x037f], // Heta, archaic Sampi, Pamphylian Digamma, numeral signs
  [0x03d8, 0x03e1], // archaic Koppa, Stigma, Digamma, Sampi
  [0x03f7, 0x03ff], // Sho, San, lunate sigma variants, rho with stroke
];

/** True for Greek characters outside the standard 24-letter alphabet. */
export function isArchaicGreek(ch) {
  const cp = String(ch ?? '').codePointAt(0);
  if (cp === undefined) return false;
  return ARCHAIC_GREEK_RANGES.some(([lo, hi]) => cp >= lo && cp <= hi);
}

/** True when a symbol should sort after the ordinary symbols. */
export function isDemotedSymbol(symbol) {
  const ch = typeof symbol === 'string' ? symbol : symbol?.char ?? '';
  if (!ch) return false;
  if (DEMOTED_CHARS.has(ch)) return true;
  if (/\s/.test(ch) || ch.codePointAt(0) === 0x200b) return true;
  if (typeof symbol === 'object') {
    const category = symbol?.category ?? '';
    if (/^[ZC]/.test(category) || symbol?.tags?.includes('space')) return true;
  }
  return isArchaicGreek(ch);
}

/** Sort key: curated common symbols first, then ordinary, then demoted. */
export function symbolRank(symbol) {
  const ch = typeof symbol === 'string' ? symbol : symbol?.char ?? '';
  const common = COMMON_RANK.get(ch);
  if (common !== undefined) return common;
  return COMMON_MATH_SYMBOLS.length + (isDemotedSymbol(symbol) ? 1 : 0);
}

/** Return a new array ordered for the palette; ties keep the data order. */
export function orderSymbols(symbols) {
  return symbols
    .map((symbol, index) => ({ symbol, index }))
    .sort((a, b) => symbolRank(a.symbol) - symbolRank(b.symbol) || a.index - b.index)
    .map(entry => entry.symbol);
}
