/**
 * Plain-language catalogue of Formularly's equation preferences.
 *
 * Every value the Define Spacing, Define Sizes, Define Styles, Fence Alignment
 * and Cut and Copy dialogs show comes from here: the label a person reads, the
 * unit it is measured in, the group it belongs to and the picture that shows
 * what it measures.  Internal preference keys stay in the data only.
 */
import { DEFAULT_EQP, SPACING_UNITS } from './preferences.js';

/** Spacing values in the order and groups the dialog shows them. */
export const SPACING_GROUPS = Object.freeze([
  {
    title: 'Lines and matrices',
    keys: ['LineSpacing', 'MatrixRowSpacing', 'MatrixColSpacing', 'LimLineSpacing'],
  },
  {
    title: 'Integral limits, display',
    keys: ['IntegralUpperGap', 'IntegralUpperHeight', 'IntegralLowerGap', 'IntegralLowerShift', 'IntegralBodyGap'],
  },
  {
    title: 'Integral limits, inline',
    keys: ['IntegralInlineUpperGap', 'IntegralInlineUpperHeight', 'IntegralInlineLowerGap', 'IntegralInlineLowerShift', 'IntegralInlineBodyGap'],
  },
  {
    title: 'Sums, products and set operators',
    keys: ['LimitAboveGap', 'LimitBelowGap', 'LimitBesideGap', 'OperatorBodyGap', 'LimitMinHeight', 'LimitMinDepth'],
  },
  {
    title: 'Scripts and limits',
    keys: ['SuperscriptHeight', 'SubscriptDepth', 'SubSupGap', 'LimHeight', 'LimDepth', 'ScriptGap', 'ScriptMinHeight', 'ScriptMinDepth', 'ScriptLineGap', 'ScriptSideGap'],
  },
  {
    title: 'Fractions',
    keys: ['NumerHeight', 'DenomDepth', 'FractBarOver', 'FractBarThick', 'SubFractBarThick', 'FractGap', 'FractionGap', 'PieceFractionGap', 'FractionPad'],
  },
  {
    title: 'Radicals and root indexes',
    keys: ['VertRadGap', 'HorizRadGap', 'RadWidth', 'RadStrokeThick', 'RootIndexGap', 'RootIndexRaise'],
  },
  {
    title: 'Fences',
    keys: ['FenceOver', 'HorizFenceGap', 'FenceGap', 'FencePad', 'FenceMatrixGap'],
  },
  {
    title: 'Labels and accents',
    keys: ['EmbellGap', 'PrimeHeight', 'LabelGap', 'ArrowLabelGap'],
  },
  {
    title: 'Spacing around symbols',
    keys: ['OperSpacing', 'NonOperSpacing', 'CharWidth', 'MinGap'],
  },
  {
    title: 'Lines and boxes',
    keys: ['BoxStrokeThick', 'StrikeThruThick', 'MatrixLineThick'],
  },
]);

const spacingName = (label, hint, extra = {}) => ({ label, hint, ...extra });

/** Plain name and one-line explanation for every spacing value. */
export const SPACING_NAMES = Object.freeze({
  LineSpacing: spacingName('Line spacing', 'Distance from one line to the next, as a percentage of the normal spacing.'),
  MatrixRowSpacing: spacingName('Matrix row spacing', 'Distance between the rows of a matrix.'),
  MatrixColSpacing: spacingName('Matrix column spacing', 'Distance between the columns of a matrix.'),
  LimLineSpacing: spacingName('Limit line spacing', 'Distance between the lines inside a limit.'),
  SuperscriptHeight: spacingName('Superscript height', 'How far a superscript rises above the line.'),
  SubscriptDepth: spacingName('Subscript depth', 'How far a subscript drops below the line.'),
  SubSupGap: spacingName('Sub/superscript gap', 'Space between a subscript and a superscript on the same base.'),
  LimHeight: spacingName('Limit height', 'Space above the sign for a limit set above it.'),
  LimDepth: spacingName('Limit depth', 'Space below the sign for a limit set below it.'),
  NumerHeight: spacingName('Numerator height', 'Space above the fraction bar for the numerator.'),
  DenomDepth: spacingName('Denominator depth', 'Space below the fraction bar for the denominator.'),
  FractBarOver: spacingName('Fraction bar overhang', 'How far the fraction bar reaches past the numerator and denominator.'),
  FractBarThick: spacingName('Fraction bar thickness', 'Thickness of the fraction bar.'),
  SubFractBarThick: spacingName('Sub-fraction bar thickness', 'Thickness of a fraction bar inside a fraction.'),
  FractGap: spacingName('Fraction gap', 'Space between the fraction bar and its parts.'),
  FenceOver: spacingName('Fence overhang', 'How far a fence reaches past the top and bottom of its contents.'),
  OperSpacing: spacingName('Operator spacing', 'Space around binary operators and relations; 100% is the normal rule.'),
  NonOperSpacing: spacingName('Non-operator spacing', 'Space around ordinary symbols; 100% is the normal rule.'),
  CharWidth: spacingName('Character spacing adjustment', 'Extra space added to every character.'),
  MinGap: spacingName('Minimum gap', 'Smallest gap kept between neighbouring parts.'),
  VertRadGap: spacingName('Radical gap above', 'Space between the radical bar and the top of its contents.'),
  HorizRadGap: spacingName('Radical gap at the side', 'Space between the radical sign and its contents.'),
  RadWidth: spacingName('Radical width', 'Width of the radical sign.'),
  EmbellGap: spacingName('Accent gap', 'Space between an accent or bar and the character below it.'),
  PrimeHeight: spacingName('Prime height', 'Height of primes and similar marks.'),
  BoxStrokeThick: spacingName('Box stroke thickness', 'Line thickness of a box or frame.'),
  StrikeThruThick: spacingName('Strike-through thickness', 'Line thickness of a strike-through.'),
  MatrixLineThick: spacingName('Matrix line thickness', 'Line thickness of the dividers drawn in a matrix.'),
  RadStrokeThick: spacingName('Radical stroke thickness', 'Line thickness of the radical sign.'),
  HorizFenceGap: spacingName('Horizontal fence gap', 'Space between a fence and the contents beside it.'),
  IntegralUpperGap: spacingName('Upper limit gap from the hook', 'White space between the top hook of the integral sign and the upper limit (display integrals).'),
  IntegralUpperHeight: spacingName('Upper limit height', 'How far the top of the upper limit stands above the top of the integral sign (display integrals).'),
  IntegralLowerGap: spacingName('Lower limit gap under the sign', 'Space between the bottom of the integral sign and the lower limit (display integrals).'),
  IntegralLowerShift: spacingName('Lower limit sideways position', 'Move the lower limit sideways; 0 keeps it centred under the sign (display integrals).'),
  IntegralBodyGap: spacingName('Space before the integrand', 'Space between the furthest-right part of the sign and its limits and the integrand (display integrals).'),
  IntegralInlineUpperGap: spacingName('Inline upper limit gap from the hook', 'White space between the top hook of an inline integral sign and its upper limit.'),
  IntegralInlineUpperHeight: spacingName('Inline upper limit height', 'How far the top of the upper limit stands above an inline integral sign.'),
  IntegralInlineLowerGap: spacingName('Inline lower limit gap under the sign', 'Space between the bottom of an inline integral sign and its lower limit.'),
  IntegralInlineLowerShift: spacingName('Inline lower limit sideways position', 'Move the lower limit of an inline integral sideways; 0 keeps it centred under the sign.'),
  IntegralInlineBodyGap: spacingName('Inline space before the integrand', 'Space between an inline integral sign and its limits and the integrand.'),
  LimitAboveGap: spacingName('Limit gap above the sign', 'Space between the sign and a limit set above it (sums, products and set operators).'),
  LimitBelowGap: spacingName('Limit gap below the sign', 'Space between the sign and a limit set below it (sums, products and set operators).'),
  LimitBesideGap: spacingName('Gap to a limit beside the sign', 'Space between the sign and a limit set beside it.'),
  OperatorBodyGap: spacingName('Space before the operand', 'Space between a sum, product or set operator with its limits and the operand that follows.'),
  LimitMinHeight: spacingName('Minimum limit height above', 'Smallest height a limit beside the sign keeps above the line.'),
  LimitMinDepth: spacingName('Minimum limit depth below', 'Smallest depth a limit beside the sign keeps below the line.'),
  ScriptGap: spacingName('Gap between a script and its base', 'Space between the base and its superscript or subscript.'),
  ScriptMinHeight: spacingName('Minimum superscript height', 'Smallest distance a superscript rises above the base.'),
  ScriptMinDepth: spacingName('Minimum subscript depth', 'Smallest distance a subscript drops below the base.'),
  ScriptLineGap: spacingName('Gap between a subscript and a superscript', 'Smallest gap kept between a superscript and a subscript on one base.'),
  ScriptSideGap: spacingName('Gap before a left script', 'Space between a script written to the left and its base.'),
  RootIndexGap: spacingName('Root index gap', 'Space between a root index and the radical sign.'),
  RootIndexRaise: spacingName('Root index height', 'How far a root index is raised above the radical.'),
  LabelGap: spacingName('Label gap', 'Space between an arrow or brace and its label.'),
  ArrowLabelGap: spacingName('Arrow label gap', 'Space between an arrow and a label set above or below it.'),
  FractionGap: spacingName('Fraction bar gap', 'Space between the fraction bar and the numerator and denominator.'),
  PieceFractionGap: spacingName('Piece fraction gap', 'Fraction bar gap inside a fraction that is already inside a fraction.'),
  FractionPad: spacingName('Fraction side padding', 'Space added on each side of the widest part of a fraction.'),
  FenceGap: spacingName('Fence gap', 'Space between a fence and its contents.'),
  FencePad: spacingName('Fence padding', 'Space kept above and below fenced contents inside the fence.'),
  FenceMatrixGap: spacingName('Fence gap around a matrix', 'Space between a fence and a matrix inside it.'),
});

/** Catalogue entry for every spacing key, in dialog order. */
export const SPACING_CATALOG = Object.freeze(SPACING_GROUPS.flatMap(group => group.keys.map((key, index) => Object.freeze({
  key, group: group.title, order: index, ...SPACING_NAMES[key],
}))));

/** Placement values that order the way limits and fences are placed. */
export const LIMIT_PLACEMENTS = Object.freeze([
  { id: 'beside', label: 'Beside the sign', note: 'Limits sit to the right of the sign as scripts.' },
  { id: 'abovebelow', label: 'Above and below the sign', note: 'Limits sit centred above and below the sign.' },
]);

export const PLACEMENT_FIELDS = Object.freeze([
  { key: 'IntegralLimits', label: 'New integrals (display)', options: LIMIT_PLACEMENTS, factory: 'beside' },
  { key: 'IntegralInlineLimits', label: 'New integrals (inline)', options: LIMIT_PLACEMENTS, factory: 'beside' },
  { key: 'SumLimits', label: 'New sums, products and set operators', options: LIMIT_PLACEMENTS, factory: 'abovebelow' },
]);

/** The seven typesizes: factory values and what each one resizes. */
export const SIZE_CATALOG = Object.freeze([
  { key: 'Full', id: 'full', label: 'Full', unit: 'pt', factory: 12, affects: 'The whole equation; the other sizes follow it when they are percentages.' },
  { key: 'Script', id: 'sub', label: 'Subscript/Superscript', unit: '%', factory: 58, affects: 'Superscripts and subscripts.' },
  { key: 'ScriptScript', id: 'subsub', label: 'Sub-Subscript/Superscript', unit: '%', factory: 42, affects: 'Scripts of scripts, such as the exponent inside an exponent.' },
  { key: 'Symbol', id: 'symbol', label: 'Symbol', unit: '%', factory: 150, affects: 'Big operators: integrals, sums, products, unions and intersections.' },
  { key: 'SubSymbol', id: 'subsymbol', label: 'Sub-Symbol', unit: '%', factory: 100, affects: 'Limits placed beside a big operator.' },
  { key: 'User1', id: 'user1', label: 'User 1', unit: '%', factory: 75, affects: 'Characters in the User 1 style.' },
  { key: 'User2', id: 'user2', label: 'User 2', unit: '%', factory: 150, affects: 'Characters in the User 2 style.' },
]);

export const SIZE_INCREMENT = Object.freeze({ key: 'SmallLargeIncr', label: 'Smaller / Larger step', unit: 'pt', factory: 1 });

/** The eleven styles of the classic editor's Advanced view, with their preference keys. */
export const STYLE_CATALOG = Object.freeze([
  { key: 'Text', label: 'Text', factory: 'STIX Two Text' },
  { key: 'Function', label: 'Function', factory: 'STIX Two Math' },
  { key: 'Variable', label: 'Variable', factory: 'STIX Two Math, I' },
  { key: 'LCGreek', label: 'Lower-case Greek', factory: 'STIX Two Math, I' },
  { key: 'UCGreek', label: 'Upper-case Greek', factory: 'STIX Two Math' },
  { key: 'Symbol', label: 'Symbol', factory: 'STIX Two Math' },
  { key: 'Vector', label: 'Vector-Matrix', factory: 'STIX Two Math, B' },
  { key: 'Number', label: 'Number', factory: 'STIX Two Text' },
  { key: 'MTExtra', label: 'Extra Math', factory: 'STIX Two Math' },
  { key: 'User1', label: 'User 1', factory: 'DejaVu Sans Mono' },
  { key: 'User2', label: 'User 2', factory: 'STIX Two Text' },
]);

/** Simple view: one font sets these styles (Vector-Matrix is set bold). */
export const STYLE_SIMPLE_GROUPS = Object.freeze([
  { id: 'primary', label: 'Primary font', keys: ['Text', 'Function', 'Variable', 'Vector', 'Number'], note: 'Sets Text, Function, Variable, Vector-Matrix (bold) and Number.' },
  { id: 'greek', label: 'Greek and math fonts', keys: ['LCGreek', 'UCGreek', 'Symbol', 'MTExtra'], note: 'Sets Lower-case Greek, Upper-case Greek, Symbol and Extra Math.' },
]);

/** Fence alignment: the classic editor's three placements plus Formularly's two extras. */
export const FENCE_PLACEMENTS = Object.freeze([
  { id: 'center', classic: true, label: 'Fence centred on the axis', note: 'The contents sit on the maths axis and the fence is centred on the axis, sized to cover the contents.' },
  { id: 'baseline', classic: true, label: 'Fence covers the contents', note: 'The contents sit on the maths axis and the fence is sized to cover them, without re-centring.' },
  { id: 'group', classic: true, label: 'Fence and contents centred on the axis', note: 'The fence is sized to the contents, then the whole fence group is centred on the maths axis.' },
  { id: 'top', classic: false, label: 'Top of the fence at the line', note: 'Formularly extra: the top of the fence sits at the height of the surrounding letters.' },
  { id: 'bottom', classic: false, label: 'Bottom of the fence on the baseline', note: 'Formularly extra: the bottom of the fence sits on the baseline.' },
]);

export const FENCE_GROUPS = Object.freeze([
  { id: 'pointed', label: 'Pointed fences: angle brackets ⟨ ⟩ and braces { }', prefKey: 'FencePointed', factory: 'center' },
  { id: 'other', label: 'Other fences: parentheses ( ) [ ] and bars | | ‖ ‖', prefKey: 'FenceOther', factory: 'baseline' },
]);

/** Characters that make a fence a pointed fence (angle brackets and braces). */
export const POINTED_FENCE_CHARS = '{}⟨⟩〈〉《》「」『』⟪⟫';

export const PLACEMENT_KEYS = Object.freeze(['IntegralLimits', 'IntegralInlineLimits', 'SumLimits', 'FencePointed', 'FenceOther']);

export function spacingEntry(key) {
  return SPACING_CATALOG.find(entry => entry.key === key) || { key, label: key, hint: '', group: '' };
}

export function spacingUnit(key) {
  return SPACING_UNITS[key] || '%';
}

export default {
  SPACING_GROUPS, SPACING_CATALOG, SPACING_NAMES, LIMIT_PLACEMENTS, PLACEMENT_FIELDS,
  SIZE_CATALOG, SIZE_INCREMENT, STYLE_CATALOG, STYLE_SIMPLE_GROUPS, FENCE_PLACEMENTS, FENCE_GROUPS,
  POINTED_FENCE_CHARS, PLACEMENT_KEYS, spacingEntry, spacingUnit,
};
