/**
 * EQP preference files (.eqp INI format) plus editor UI prefs.
 *
 * An equation's preferences carry three groups: the eleven styles (font name,
 * optional bold/italic), the seven typesizes and the spacing rules.  The
 * spacing rules hold the classic editor's thirty values plus the placement values that
 * position integral limits, limit columns, scripts, root indexes, labels,
 * fractions and fences.  Placement holds the defaults a new equation starts
 * with (limit placement for integrals and for sums/products/set operators, and
 * the fence alignment for pointed and other fences).  Language links a
 * keyboard language to the Text style or to the maths styles.
 */
export const DEFAULT_EQP = {
  styles: {
    Text: 'STIX Two Text', Function: 'STIX Two Math', Variable: 'STIX Two Math, I',
    LCGreek: 'STIX Two Math, I', UCGreek: 'STIX Two Math', Symbol: 'STIX Two Math',
    Vector: 'STIX Two Math, B', Number: 'STIX Two Text', User1: 'DejaVu Sans Mono',
    User2: 'STIX Two Text', MTExtra: 'STIX Two Math',
  },
  sizes: {
    Full: { value: 12, unit: 'pt' }, Script: { value: 58, unit: '%' }, ScriptScript: { value: 42, unit: '%' },
    Symbol: { value: 150, unit: '%' }, SubSymbol: { value: 100, unit: '%' }, User1: { value: 75, unit: '%' },
    User2: { value: 150, unit: '%' }, SmallLargeIncr: { value: 1, unit: 'pt' },
  },
  spacing: {
    LineSpacing: 150, MatrixRowSpacing: 150, MatrixColSpacing: 100, SuperscriptHeight: 45,
    SubscriptDepth: 25, SubSupGap: 8, LimHeight: 25, LimDepth: 100, LimLineSpacing: 100,
    NumerHeight: 35, DenomDepth: 100, FractBarOver: 8, FractBarThick: 5, SubFractBarThick: 2.5,
    FractGap: 8, FenceOver: 8, OperSpacing: 100, NonOperSpacing: 100, CharWidth: 0, MinGap: 8,
    VertRadGap: 17, HorizRadGap: 8, RadWidth: 100, EmbellGap: 12.5, PrimeHeight: 45,
    BoxStrokeThick: 5, StrikeThruThick: 5, MatrixLineThick: 5, RadStrokeThick: 5, HorizFenceGap: 10,
    // User placement values, in em.  The factory values are the distances the
    // drawing code used before they became settings.
    IntegralUpperGap: 0.03, IntegralUpperHeight: 0.35, IntegralLowerGap: 0.06,
    IntegralLowerShift: 0, IntegralBodyGap: 0.16,
    IntegralInlineUpperGap: 0.03, IntegralInlineUpperHeight: 0.35, IntegralInlineLowerGap: 0.06,
    IntegralInlineLowerShift: 0, IntegralInlineBodyGap: 0.16,
    LimitAboveGap: 0.25, LimitBelowGap: 0.25, LimitBesideGap: 0.1, OperatorBodyGap: 0.16,
    LimitMinHeight: 0.42, LimitMinDepth: 0.24,
    ScriptGap: 0.05, ScriptMinHeight: 0.42, ScriptMinDepth: 0.22, ScriptLineGap: 0.12, ScriptSideGap: 0.1,
    RootIndexGap: 0.06, RootIndexRaise: 0.42,
    LabelGap: 0.1, ArrowLabelGap: 0.14,
    FractionGap: 0.15, PieceFractionGap: 0.1, FractionPad: 0.14,
    FenceGap: 0.08, FencePad: 0.1, FenceMatrixGap: 0.18,
  },
  placement: {
    IntegralLimits: 'beside', IntegralInlineLimits: 'beside', SumLimits: 'abovebelow',
    FencePointed: 'center', FenceOther: 'baseline',
  },
  language: { TextStyle: '', MathStyles: '' },
};

/** Numeric value of a spacing entry, whether stored bare or as { value, unit }. */
export function spacingNumber(value, fallback = 0) {
  if (value && typeof value === 'object') {
    const n = Number(value.value);
    return Number.isFinite(n) ? n : fallback;
  }
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

/** Factory value of a spacing key. */
export function spacingFactory(key) {
  return spacingNumber(DEFAULT_EQP.spacing[key], 0);
}

/** Spacing value from a preference object (falling back to the factory value). */
export function spacingPref(spacing, key) {
  const raw = spacing && Object.prototype.hasOwnProperty.call(spacing, key)
    ? spacing[key]
    : DEFAULT_EQP.spacing[key];
  return spacingNumber(raw, spacingFactory(key));
}

export const PRESET_NAMES = [
  'Equa STIX 10', 'Equa STIX 12', 'Equa STIX 48', 'Equa Latin Modern 10', 'Equa Latin Modern 12',
  'Equa Serif 11', 'Equa Serif 12', 'Equa Serif 32', 'Equa Sans 11', 'Equa Sans 12',
  'Equa Sans 32', 'Equa Presentation 48',
];

function parseValue(raw) {
  // "% of normal" is the dialog's name for the two spacing factors; files store them as percentages.
  const text = String(raw).trim().replace(/\s*of\s+normal\s*$/i, '');
  const m = text.match(/^(-?[0-9.]+)\s*(pt|%|em|px)?$/i);
  if (!m) return raw.trim();
  return { value: parseFloat(m[1]), unit: (m[2] || '').toLowerCase() };
}

/** Parse an EQP INI string. Comments use ';' or '#'. */
export function parseEqp(text) {
  const result = { styles: {}, sizes: {}, spacing: {}, placement: {}, language: {}, name: 'Imported' };
  let section = null;
  for (const rawLine of String(text || '').split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith(';') || line.startsWith('#')) {
      if (line.toLowerCase().includes('preset') || line.includes('.eqp')) result.name = line.replace(/^[;#\s]*/, '').replace(/\.eqp$/i, '').slice(0, 80) || result.name;
      continue;
    }
    const sec = line.match(/^\[([^\]]+)\]$/);
    if (sec) { section = sec[1].toLowerCase(); continue; }
    const kv = line.match(/^([^=]+)=(.*)$/);
    if (!kv || !section) continue;
    const key = kv[1].trim(), val = kv[2].trim();
    if (section === 'styles') result.styles[key] = val;
    else if (section === 'sizes') result.sizes[key] = parseValue(val);
    else if (section === 'spacing') result.spacing[key] = parseValue(val);
    else if (section === 'placement') result.placement[key] = val;
    else if (section === 'language') result.language[key] = val;
  }
  return result;
}

export function serializeEqp(prefs) {
  const lines = ['; Open Equation Editor preference preset (EQP-compatible INI)', `; ${prefs.name || 'Custom preset'}`, '', '[Styles]'];
  for (const [k, v] of Object.entries(prefs.styles || {})) lines.push(`${k}=${v}`);
  lines.push('', '[Sizes]');
  for (const [k, v] of Object.entries(prefs.sizes || {})) lines.push(`${k}=${fmtVal(v)}`);
  lines.push('', '[Spacing]');
  for (const [k, v] of Object.entries(prefs.spacing || {})) lines.push(`${k}=${fmtVal(v, spacingUnitFor(k))}`);
  const placement = Object.entries(prefs.placement || {}).filter(([, v]) => v != null && v !== '');
  if (placement.length) {
    lines.push('', '[Placement]');
    for (const [k, v] of placement) lines.push(`${k}=${v}`);
  }
  const language = Object.entries(prefs.language || {}).filter(([, v]) => v != null && v !== '');
  if (language.length) {
    lines.push('', '[Language]');
    for (const [k, v] of language) lines.push(`${k}=${v}`);
  }
  lines.push('');
  return lines.join('\n');
}

/** Unit written to a file for a spacing value: em for the placement distances, % for the rest. */
function spacingUnitFor(key) {
  return SPACING_UNITS[key] === 'em' ? 'em' : '%';
}

/**
 * Units of the spacing values: the classic editor's thirty values are percentages of
 * the full size (the two spacing factors are percentages of the normal
 * spacing); the user placement values are distances in em.
 */
export const SPACING_UNITS = Object.freeze({
  LineSpacing: '%', MatrixRowSpacing: '%', MatrixColSpacing: '%', SuperscriptHeight: '%',
  SubscriptDepth: '%', SubSupGap: '%', LimHeight: '%', LimDepth: '%', LimLineSpacing: '%',
  NumerHeight: '%', DenomDepth: '%', FractBarOver: '%', FractBarThick: '%', SubFractBarThick: '%',
  FractGap: '%', FenceOver: '%', OperSpacing: '% of normal', NonOperSpacing: '% of normal',
  CharWidth: '%', MinGap: '%', VertRadGap: '%', HorizRadGap: '%', RadWidth: '%', EmbellGap: '%',
  PrimeHeight: '%', BoxStrokeThick: '%', StrikeThruThick: '%', MatrixLineThick: '%',
  RadStrokeThick: '%', HorizFenceGap: '%',
  IntegralUpperGap: 'em', IntegralUpperHeight: 'em', IntegralLowerGap: 'em', IntegralLowerShift: 'em',
  IntegralBodyGap: 'em', IntegralInlineUpperGap: 'em', IntegralInlineUpperHeight: 'em',
  IntegralInlineLowerGap: 'em', IntegralInlineLowerShift: 'em', IntegralInlineBodyGap: 'em',
  LimitAboveGap: 'em', LimitBelowGap: 'em', LimitBesideGap: 'em', OperatorBodyGap: 'em',
  LimitMinHeight: 'em', LimitMinDepth: 'em',
  ScriptGap: 'em', ScriptMinHeight: 'em', ScriptMinDepth: 'em', ScriptLineGap: 'em', ScriptSideGap: 'em',
  RootIndexGap: 'em', RootIndexRaise: 'em',
  LabelGap: 'em', ArrowLabelGap: 'em',
  FractionGap: 'em', PieceFractionGap: 'em', FractionPad: 'em',
  FenceGap: 'em', FencePad: 'em', FenceMatrixGap: 'em',
});

function fmtVal(v, unit = '%') {
  if (v && typeof v === 'object') return `${v.value} ${v.unit || unit}`.trim();
  if (typeof v === 'number') return `${v} ${unit}`;
  return String(v ?? '');
}

export function mergeEqp(base, incoming) {
  const mergeSection = (name) => ({ ...(base?.[name] || {}), ...(incoming?.[name] || {}) });
  return {
    name: incoming?.name || base?.name || 'Custom',
    styles: mergeSection('styles'),
    sizes: mergeSection('sizes'),
    spacing: mergeSection('spacing'),
    placement: mergeSection('placement'),
    language: mergeSection('language'),
  };
}

export function prefsToCssVars(prefs) {
  const full = prefs.sizes?.Full;
  const pt = full && typeof full === 'object' ? full.value : 12;
  return {
    '--eq-font-size': `${Math.round(pt * 2.15)}px`,
    '--eq-font-variable': prefs.styles?.Variable || 'STIX Two Math',
    '--eq-font-text': prefs.styles?.Text || 'STIX Two Text',
  };
}

export default { DEFAULT_EQP, PRESET_NAMES, spacingNumber, spacingFactory, spacingPref, SPACING_UNITS, parseEqp, serializeEqp, mergeEqp, prefsToCssVars };
