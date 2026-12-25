/**
 * classic-style symbol palettes, small-symbol bar and small templates.
 *
 * The category layout follows the symbol row of the classic toolbar:
 * relations, spaces and ellipses, embellishments, operators, arrows, logic,
 * sets, miscellaneous, lowercase Greek and uppercase Greek. Each menu is a
 * plain data structure so the toolbar shell can render pictures and the
 * insertion helpers below can put the chosen item into the equation AST.
 *
 * Symbol names and LaTeX commands come from the application's own symbol
 * table (`app/data/symbols.json`). The static menus carry the names and
 * primary commands; pass the loaded table to `buildSymbolMenus(symbols)` and
 * `buildSmallBar(symbols)` to attach every LaTeX alias, code point and tag.
 */
import * as A from '../core/ast.js';

// A few ordinary characters people expect in the relations palette are not in
// the Unicode blocks covered by the symbol table. Their metadata is kept here.
export const FALLBACK_SYMBOLS = {
  '<': { char: '<', name: 'LESS-THAN SIGN', codePoint: 'U+003C', latex: ['<'], description: 'Less-than sign', tags: ['relations'] },
  '>': { char: '>', name: 'GREATER-THAN SIGN', codePoint: 'U+003E', latex: ['>'], description: 'Greater-than sign', tags: ['relations'] },
  '=': { char: '=', name: 'EQUALS SIGN', codePoint: 'U+003D', latex: ['='], description: 'Equals sign', tags: ['relations'] },
  '+': { char: '+', name: 'PLUS SIGN', codePoint: 'U+002B', latex: ['+'], description: 'Plus sign', tags: ['operators'] },
  '°': { char: '°', name: 'DEGREE SIGN', codePoint: 'U+00B0', latex: ['^{\\circ}'], description: 'Degree sign', tags: ['miscellaneous'] },
};

// Names and primary LaTeX commands for the curated symbols, copied from
// app/data/symbols.json so the static menus carry readable tooltips.
const SYMBOL_LABELS = {
  "≤": ["Less than or equal to", "\\le"],
  "≥": ["Greater than or equal to", "\\ge"],
  "≠": ["Not equal to", "\\ne"],
  "≈": ["Almost equal to", "\\approx"],
  "≡": ["Identical to", "\\equiv"],
  "∼": ["Tilde operator", "\\sim"],
  "≅": ["Approximately equal to", "\\cong"],
  "≃": ["Asymptotically equal to", "\\simeq"],
  "≄": ["Not asymptotically equal to", ""],
  "≇": ["Neither approximately nor actually equal to", ""],
  "≉": ["Not almost equal to", ""],
  "≊": ["Almost equal or equal to", ""],
  "≋": ["Triple tilde", ""],
  "≌": ["All equal to", ""],
  "≍": ["Equivalent to", "\\asymp"],
  "≎": ["Geometrically equivalent to", ""],
  "≏": ["Difference between", ""],
  "≐": ["Approaches the limit", "\\doteq"],
  "≑": ["Geometrically equal to", "\\doteqdot"],
  "≒": ["Approximately equal to or the image of", "\\fallingdotseq"],
  "≓": ["Image of or approximately equal to", "\\risingdotseq"],
  "≔": ["Colon equals", ""],
  "≕": ["Equals colon", ""],
  "≖": ["Ring in equal to", "\\eqcirc"],
  "≗": ["Ring equal to", "\\circeq"],
  "≘": ["Corresponds to", ""],
  "≙": ["Estimates", ""],
  "≚": ["Equiangular to", ""],
  "≛": ["Star equals", ""],
  "≜": ["Delta equal to", "\\triangleq"],
  "≝": ["Equal to by definition", ""],
  "≞": ["Measured by", ""],
  "≟": ["Questioned equal to", ""],
  "≪": ["Much less than", "\\ll"],
  "≫": ["Much greater than", "\\gg"],
  "≬": ["Between", "\\between"],
  "≭": ["Not equivalent to", ""],
  "≮": ["Not less than", ""],
  "≯": ["Not greater than", ""],
  "≰": ["Neither less than nor equal to", ""],
  "≱": ["Neither greater than nor equal to", ""],
  "≲": ["Less than or equivalent to", "\\lesssim"],
  "≳": ["Greater than or equivalent to", "\\gtrsim"],
  "≴": ["Neither less than nor equivalent to", ""],
  "≵": ["Neither greater than nor equivalent to", ""],
  "≶": ["Less than or greater than", ""],
  "≷": ["Greater than or less than", ""],
  "≸": ["Neither less than nor greater than", ""],
  "≹": ["Neither greater than nor less than", ""],
  "≺": ["Precedes", "\\prec"],
  "≻": ["Succeeds", "\\succ"],
  "≼": ["Precedes or equal to", ""],
  "≽": ["Succeeds or equal to", ""],
  "≾": ["Precedes or equivalent to", ""],
  "≿": ["Succeeds or equivalent to", ""],
  "⊀": ["Does not precede", ""],
  "⊁": ["Does not succeed", ""],
  "∝": ["Proportional to", "\\propto"],
  "∣": ["Divides", "\\mid"],
  "∤": ["Does not divide", "\\nmid"],
  "∥": ["Parallel to", "\\parallel"],
  "∦": ["Not parallel to", "\\nparallel"],
  "⊥": ["Up tack", "\\bot"],
  "⟂": ["Perpendicular", ""],
  "…": ["Horizontal ellipsis", "\\dots"],
  "⋯": ["Midline horizontal ellipsis", "\\cdots"],
  "⋮": ["Vertical ellipsis", "\\vdots"],
  "⋱": ["Down right diagonal ellipsis", "\\ddots"],
  "⋰": ["Up right diagonal ellipsis", ""],
  "′": ["Prime", "\\prime"],
  "″": ["Double prime", "\\second"],
  "‴": ["Triple prime", "\\third"],
  "⁗": ["Quadruple prime", ""],
  "−": ["Minus sign", ""],
  "±": ["Plus minus sign", "\\pm"],
  "∓": ["Minus or plus sign", "\\mp"],
  "×": ["Multiplication sign", "\\times"],
  "÷": ["Division sign", "\\div"],
  "⋅": ["Dot operator", "\\cdot"],
  "•": ["Bullet", ""],
  "∙": ["Bullet operator", "\\bullet"],
  "∘": ["Ring operator", "\\circ"],
  "∗": ["Asterisk operator", "\\ast"],
  "∔": ["Dot plus", "\\dotplus"],
  "∸": ["Dot minus", ""],
  "∖": ["Set minus", "\\setminus"],
  "∕": ["Division slash", ""],
  "≀": ["Wreath product", "\\wr"],
  "⋆": ["Star operator", "\\star"],
  "⋄": ["Diamond operator", "\\diamond"],
  "√": ["Square root", ""],
  "∛": ["Cube root", ""],
  "∜": ["Fourth root", ""],
  "⊕": ["Circled plus", "\\oplus"],
  "⊖": ["Circled minus", "\\ominus"],
  "⊗": ["Circled times", "\\otimes"],
  "⊘": ["Circled division slash", "\\oslash"],
  "⊙": ["Circled dot operator", "\\odot"],
  "⊚": ["Circled ring operator", "\\circledcirc"],
  "⊛": ["Circled asterisk operator", "\\circledast"],
  "⊜": ["Circled equals", ""],
  "⊝": ["Circled dash", "\\circleddash"],
  "⊞": ["Squared plus", "\\boxplus"],
  "⊟": ["Squared minus", "\\boxminus"],
  "⊠": ["Squared times", "\\boxtimes"],
  "⊡": ["Squared dot operator", "\\boxdot"],
  "⨁": ["N ary circled plus operator", "\\bigoplus"],
  "⨂": ["N ary circled times operator", "\\bigotimes"],
  "⨀": ["N ary circled dot operator", "\\bigodot"],
  "⨄": ["N ary union operator with plus", "\\biguplus"],
  "⨆": ["N ary square union operator", "\\bigsqcup"],
  "→": ["Rightwards arrow", "\\arrow"],
  "←": ["Leftwards arrow", "\\gets"],
  "↔": ["Left right arrow", "\\leftrightarrow"],
  "⇒": ["Rightwards double arrow", "\\Rightarrow"],
  "⇐": ["Leftwards double arrow", "\\Leftarrow"],
  "⇔": ["Left right double arrow", "\\Leftrightarrow"],
  "↑": ["Upwards arrow", "\\uparrow"],
  "↓": ["Downwards arrow", "\\downarrow"],
  "↕": ["Up down arrow", "\\updownarrow"],
  "↗": ["North east arrow", "\\nearrow"],
  "↘": ["South east arrow", "\\searrow"],
  "↖": ["North west arrow", "\\nwarrow"],
  "↙": ["South west arrow", "\\swarrow"],
  "⇑": ["Upwards double arrow", "\\Uparrow"],
  "⇓": ["Downwards double arrow", "\\Downarrow"],
  "⇕": ["Up down double arrow", "\\Updownarrow"],
  "⇗": ["North east double arrow", ""],
  "⇘": ["South east double arrow", ""],
  "⇙": ["South west double arrow", ""],
  "⇚": ["Leftwards triple arrow", ""],
  "⇛": ["Rightwards triple arrow", ""],
  "⇝": ["Rightwards squiggle arrow", "\\leadsto"],
  "⇠": ["Leftwards dashed arrow", ""],
  "⇢": ["Rightwards dashed arrow", ""],
  "⇡": ["Upwards dashed arrow", ""],
  "⇣": ["Downwards dashed arrow", ""],
  "↦": ["Rightwards arrow from bar", "\\mapsto"],
  "↤": ["Leftwards arrow from bar", ""],
  "↥": ["Upwards arrow from bar", ""],
  "↧": ["Downwards arrow from bar", ""],
  "⇌": ["Rightwards harpoon over leftwards harpoon", "\\equilibrium"],
  "⇄": ["Rightwards arrow over leftwards arrow", ""],
  "⇋": ["Leftwards harpoon over rightwards harpoon", "\\leftrightharpoons"],
  "⇀": ["Rightwards harpoon with barb upwards", "\\rightharpoonup"],
  "⇁": ["Rightwards harpoon with barb downwards", "\\rightharpoondown"],
  "↼": ["Leftwards harpoon with barb upwards", "\\leftharpoonup"],
  "↽": ["Leftwards harpoon with barb downwards", "\\leftharpoondown"],
  "↿": ["Upwards harpoon with barb leftwards", ""],
  "↾": ["Upwards harpoon with barb rightwards", ""],
  "⇃": ["Downwards harpoon with barb leftwards", ""],
  "⇈": ["Upwards paired arrows", ""],
  "⇊": ["Downwards paired arrows", ""],
  "⟶": ["Long rightwards arrow", "\\longrightarrow"],
  "⟵": ["Long leftwards arrow", "\\longleftarrow"],
  "⟷": ["Long left right arrow", "\\longleftrightarrow"],
  "⟹": ["Long rightwards double arrow", "\\Longrightarrow"],
  "⟸": ["Long leftwards double arrow", "\\Longleftarrow"],
  "⟺": ["Long left right double arrow", "\\Longleftrightarrow"],
  "∴": ["Therefore", "\\therefore"],
  "∵": ["Because", "\\because"],
  "∀": ["For all", "\\forall"],
  "∃": ["There exists", "\\exists"],
  "∄": ["There does not exist", "\\nexists"],
  "∧": ["Logical and", "\\land"],
  "∨": ["Logical or", "\\lor"],
  "¬": ["Not sign", "\\neg"],
  "⊤": ["Down tack", "\\top"],
  "⊢": ["Right tack", "\\vdash"],
  "⊣": ["Left tack", "\\dashv"],
  "⊨": ["True", "\\models"],
  "⊩": ["Forces", "\\Vdash"],
  "⊪": ["Triple vertical bar right turnstile", "\\Vvdash"],
  "⊫": ["Double vertical bar double right turnstile", ""],
  "⊬": ["Does not prove", "\\nvdash"],
  "⊭": ["Not true", "\\nvDash"],
  "⊮": ["Does not force", ""],
  "⊯": ["Negated double vertical bar double right turnstile", ""],
  "⋀": ["N ary logical and", "\\bigwedge"],
  "⋁": ["N ary logical or", "\\bigvee"],
  "∈": ["Element of", "\\in"],
  "∉": ["Not an element of", "\\notin"],
  "∊": ["Small element of", ""],
  "∋": ["Contains as member", "\\ni"],
  "∌": ["Does not contain as member", ""],
  "⊂": ["Subset of", "\\subset"],
  "⊃": ["Superset of", "\\supset"],
  "⊄": ["Not a subset of", ""],
  "⊅": ["Not a superset of", ""],
  "⊆": ["Subset of or equal to", "\\subseteq"],
  "⊇": ["Superset of or equal to", "\\supseteq"],
  "⊈": ["Neither a subset of nor equal to", "\\nsubseteq"],
  "⊉": ["Neither a superset of nor equal to", "\\nsupseteq"],
  "⊊": ["Subset of with not equal to", "\\subsetneq"],
  "⊋": ["Superset of with not equal to", "\\supsetneq"],
  "⊎": ["Multiset union", "\\uplus"],
  "∪": ["Union", "\\cup"],
  "∩": ["Intersection", "\\cap"],
  "∅": ["Empty set", "\\emptyset"],
  "⋐": ["Double subset", ""],
  "⋑": ["Double superset", ""],
  "⋒": ["Double intersection", "\\Cap"],
  "⋓": ["Double union", "\\Cup"],
  "⋃": ["N ary union", "\\bigcup"],
  "⋂": ["N ary intersection", "\\bigcap"],
  "℘": ["Script capital p", "\\wp"],
  "∁": ["Complement", ""],
  "∂": ["Partial differential", "\\partial"],
  "∞": ["Infinity", "\\infty"],
  "ℓ": ["Script small l", "\\ell"],
  "ℏ": ["Planck constant over two pi", "\\hbar"],
  "ℵ": ["Alef symbol", "\\aleph"],
  "ℜ": ["Black letter capital r", "\\R"],
  "ℑ": ["Black letter capital i", "\\I"],
  "∆": ["Increment", ""],
  "∇": ["Nabla", "\\nabla"],
  "∠": ["Angle", "\\angle"],
  "∟": ["Right angle", ""],
  "∡": ["Measured angle", "\\measuredangle"],
  "ℝ": ["Double struck capital r", "\\R"],
  "ℕ": ["Double struck capital n", "\\N"],
  "ℤ": ["Double struck capital z", "\\Z"],
  "ℚ": ["Double struck capital q", "\\Q"],
  "ℂ": ["Double struck capital c", "\\C"],
  "♠": ["Black spade suit", "\\spadesuit"],
  "♥": ["Black heart suit", ""],
  "♦": ["Black diamond suit", ""],
  "♣": ["Black club suit", "\\clubsuit"],
  "⊾": ["Right angle with arc", ""],
  "⊿": ["Right triangle", ""],
  "α": ["Greek small letter alpha", "\\alpha"],
  "β": ["Greek small letter beta", "\\beta"],
  "γ": ["Greek small letter gamma", "\\gamma"],
  "δ": ["Greek small letter delta", "\\delta"],
  "ε": ["Greek small letter epsilon", "\\epsilon"],
  "ζ": ["Greek small letter zeta", "\\zeta"],
  "η": ["Greek small letter eta", "\\eta"],
  "θ": ["Greek small letter theta", "\\theta"],
  "ι": ["Greek small letter iota", "\\iota"],
  "κ": ["Greek small letter kappa", "\\kappa"],
  "λ": ["Greek small letter lamda", "\\lambda"],
  "μ": ["Greek small letter mu", "\\mu"],
  "ν": ["Greek small letter nu", "\\nu"],
  "ξ": ["Greek small letter xi", "\\xi"],
  "ο": ["Greek small letter omicron", "\\omicron"],
  "π": ["Greek small letter pi", "\\pi"],
  "ρ": ["Greek small letter rho", "\\rho"],
  "σ": ["Greek small letter sigma", "\\sigma"],
  "τ": ["Greek small letter tau", "\\tau"],
  "υ": ["Greek small letter upsilon", "\\upsilon"],
  "φ": ["Greek small letter phi", "\\phi"],
  "χ": ["Greek small letter chi", "\\chi"],
  "ψ": ["Greek small letter psi", "\\psi"],
  "ω": ["Greek small letter omega", "\\omega"],
  "ϑ": ["Greek theta symbol", "\\vartheta"],
  "ϕ": ["Greek phi symbol", ""],
  "ϖ": ["Greek pi symbol", "\\varpi"],
  "ϱ": ["Greek rho symbol", "\\varrho"],
  "ϰ": ["Greek kappa symbol", "\\varkappa"],
  "ϵ": ["Greek lunate epsilon symbol", ""],
  "ς": ["Greek small letter final sigma", "\\varsigma"],
  "Α": ["Greek capital letter alpha", "\\Alpha"],
  "Β": ["Greek capital letter beta", "\\Beta"],
  "Γ": ["Greek capital letter gamma", "\\Gamma"],
  "Δ": ["Greek capital letter delta", "\\Delta"],
  "Ε": ["Greek capital letter epsilon", "\\Epsilon"],
  "Ζ": ["Greek capital letter zeta", "\\Zeta"],
  "Η": ["Greek capital letter eta", "\\Eta"],
  "Θ": ["Greek capital letter theta", "\\Theta"],
  "Ι": ["Greek capital letter iota", "\\Iota"],
  "Κ": ["Greek capital letter kappa", "\\Kappa"],
  "Λ": ["Greek capital letter lamda", "\\Lambda"],
  "Μ": ["Greek capital letter mu", "\\Mu"],
  "Ν": ["Greek capital letter nu", "\\Nu"],
  "Ξ": ["Greek capital letter xi", "\\Xi"],
  "Ο": ["Greek capital letter omicron", "\\Omicron"],
  "Π": ["Greek capital letter pi", "\\Pi"],
  "Ρ": ["Greek capital letter rho", "\\Rho"],
  "Σ": ["Greek capital letter sigma", "\\Sigma"],
  "Τ": ["Greek capital letter tau", "\\Tau"],
  "Υ": ["Greek capital letter upsilon", "\\Upsilon"],
  "Φ": ["Greek capital letter phi", "\\Phi"],
  "Χ": ["Greek capital letter chi", "\\Chi"],
  "Ψ": ["Greek capital letter psi", "\\Psi"],
  "Ω": ["Greek capital letter omega", "\\Omega"],
};

const symbol = (char, extra = {}) => ({ kind: 'symbol', char, ...extra });

const space = (id, name, width, char, latex, em = null) => ({
  id,
  kind: 'space',
  name,
  width,
  ...(em != null ? { em } : {}),
  char,
  latex,
  description: name,
});

const templateItem = (id, templateId, name, spec, previewLatex = '') => ({
  id,
  kind: 'template',
  templateId,
  name,
  spec,
  ...(previewLatex ? { previewLatex } : {}),
});

const accentSpec = kind => ({ template: 'accent', props: { kind }, slots: 1 });
const strikeSpec = kind => ({ template: 'strike', props: { kind }, slots: 1 });

export const SYMBOL_MENU_DEFS = [
  {
    id: 'relations',
    name: 'Relations',
    icon: '≤',
    buttonLabel: 'Relations symbols',
    items: [
      symbol('<'), symbol('>'), symbol('='), symbol('≤'), symbol('≥'), symbol('≠'), symbol('≈'),
      symbol('≡'), symbol('∼'), symbol('≅'), symbol('≃'), symbol('≄'), symbol('≇'),
      symbol('≉'), symbol('≊'), symbol('≋'), symbol('≌'), symbol('≍'), symbol('≎'),
      symbol('≏'), symbol('≐'), symbol('≑'), symbol('≒'), symbol('≓'), symbol('≔'),
      symbol('≕'), symbol('≖'), symbol('≗'), symbol('≘'), symbol('≙'), symbol('≚'),
      symbol('≛'), symbol('≜'), symbol('≝'), symbol('≞'), symbol('≟'), symbol('≪'),
      symbol('≫'), symbol('≬'), symbol('≭'), symbol('≮'), symbol('≯'), symbol('≰'),
      symbol('≱'), symbol('≲'), symbol('≳'), symbol('≴'), symbol('≵'), symbol('≶'),
      symbol('≷'), symbol('≸'), symbol('≹'), symbol('≺'), symbol('≻'), symbol('≼'),
      symbol('≽'), symbol('≾'), symbol('≿'), symbol('⊀'), symbol('⊁'), symbol('∝'),
      symbol('∣'), symbol('∤'), symbol('∥'), symbol('∦'), symbol('⊥'), symbol('⟂'),
    ],
  },
  {
    id: 'spaces',
    name: 'Spaces and Ellipses',
    icon: '…',
    buttonLabel: 'Spaces and ellipses',
    items: [
      space('space-negthin', 'Zero-width space', 'negthin', '\u200b', '\\!'),
      space('space-thin', 'Thin space', 'thin', '\u2009', '\\,'),
      space('space-medium', 'Medium space', 'medium', '\u2005', '\\:'),
      space('space-thick', 'Thick space', 'thick', '\u2004', '\\;'),
      space('space-en', 'En space', 'custom', '\u2002', '\\enspace', 0.5),
      space('space-quad', 'Quad space', 'quad', '\u2003', '\\quad'),
      symbol('…'), symbol('⋯'), symbol('⋮'), symbol('⋱'), symbol('⋰'),
    ],
  },
  {
    id: 'embellishments',
    name: 'Embellishments',
    icon: 'x̂',
    buttonLabel: 'Embellishments, accents, primes and dots',
    items: [
      templateItem('acc-hat', 'acc-hat', 'Hat', accentSpec('hat'), '\\hat{#1}'),
      templateItem('acc-widehat', 'acc-widehat', 'Wide hat', accentSpec('widehat'), '\\widehat{#1}'),
      templateItem('acc-tilde', 'acc-tilde', 'Tilde', accentSpec('tilde'), '\\tilde{#1}'),
      templateItem('acc-widetilde', 'acc-widetilde', 'Wide tilde', accentSpec('widetilde'), '\\widetilde{#1}'),
      templateItem('acc-bar', 'acc-bar', 'Bar', accentSpec('bar'), '\\bar{#1}'),
      templateItem('acc-vec', 'acc-vec', 'Vector arrow', accentSpec('vec'), '\\vec{#1}'),
      templateItem('acc-dot', 'acc-dot', 'Dot', accentSpec('dot'), '\\dot{#1}'),
      templateItem('acc-ddot', 'acc-ddot', 'Double dot', accentSpec('ddot'), '\\ddot{#1}'),
      templateItem('acc-dddot', 'acc-dddot', 'Triple dot', accentSpec('dddot'), '\\dddot{#1}'),
      templateItem('acc-check', 'acc-check', 'Check', accentSpec('check'), '\\check{#1}'),
      templateItem('acc-breve', 'acc-breve', 'Breve', accentSpec('breve'), '\\breve{#1}'),
      templateItem('acc-ring', 'acc-ring', 'Ring', accentSpec('ring'), '\\mathring{#1}'),
      templateItem('acc-prime', 'acc-prime', 'Prime accent', accentSpec('prime'), "{#1}'"),
      templateItem('acc-leftarrow', 'acc-leftarrow', 'Left arrow accent', accentSpec('overleftarrow'), '\\overleftarrow{#1}'),
      templateItem('acc-rightarrow', 'acc-rightarrow', 'Right arrow accent', accentSpec('overrightarrow'), '\\overrightarrow{#1}'),
      templateItem('acc-leftrightarrow', 'acc-leftrightarrow', 'Bidirectional arrow accent', accentSpec('overleftrightarrow'), '\\overleftrightarrow{#1}'),
      templateItem('acc-underdot', 'acc-underdot', 'Under dot', accentSpec('underdot'), '\\dotunder{#1}'),
      templateItem('acc-underbar', 'acc-underbar', 'Under bar', accentSpec('underbar'), '\\underline{#1}'),
      templateItem('acc-undertilde', 'acc-undertilde', 'Under tilde', accentSpec('undertilde'), '\\undertilde{#1}'),
      templateItem('acc-not', 'acc-not', 'Not / slash', accentSpec('not'), '\\not{#1}'),
      templateItem('acc-overstrike', 'acc-overstrike', 'Overstrike', strikeSpec('single'), '\\cancel{#1}'),
      templateItem('acc-doublestrike', 'acc-doublestrike', 'Double strike', strikeSpec('double'), '\\xcancel{#1}'),
      templateItem('acc-cross', 'acc-cross', 'Cross out', strikeSpec('cross'), '\\bcancel{#1}'),
      symbol('′'), symbol('″'), symbol('‴'), symbol('⁗'),
    ],
  },
  {
    id: 'operators',
    name: 'Operators',
    icon: '±',
    buttonLabel: 'Operators',
    items: [
      symbol('+'), symbol('−'), symbol('±'), symbol('∓'), symbol('×'), symbol('÷'),
      symbol('⋅'), symbol('•'), symbol('∙'), symbol('∘'), symbol('∗'), symbol('∔'), symbol('∸'),
      symbol('∖'), symbol('∕'), symbol('≀'), symbol('⋆'), symbol('⋄'), symbol('√'),
      symbol('∛'), symbol('∜'), symbol('⊕'), symbol('⊖'), symbol('⊗'), symbol('⊘'),
      symbol('⊙'), symbol('⊚'), symbol('⊛'), symbol('⊜'), symbol('⊝'), symbol('⊞'),
      symbol('⊟'), symbol('⊠'), symbol('⊡'), symbol('⨁'), symbol('⨂'), symbol('⨀'),
      symbol('⨄'), symbol('⨆'),
    ],
  },
  {
    id: 'arrows',
    name: 'Arrows',
    icon: '→',
    buttonLabel: 'Arrows',
    items: [
      symbol('→'), symbol('←'), symbol('↔'), symbol('⇒'), symbol('⇐'), symbol('⇔'),
      symbol('↑'), symbol('↓'), symbol('↕'), symbol('↗'), symbol('↘'), symbol('↖'),
      symbol('↙'), symbol('⇑'), symbol('⇓'), symbol('⇕'), symbol('⇗'), symbol('⇘'),
      symbol('⇙'), symbol('⇚'), symbol('⇛'), symbol('⇝'), symbol('⇠'), symbol('⇢'),
      symbol('⇡'), symbol('⇣'), symbol('↦'), symbol('↤'), symbol('↥'), symbol('↧'),
      symbol('⇌'), symbol('⇄'), symbol('⇋'), symbol('⇀'), symbol('⇁'), symbol('↼'),
      symbol('↽'), symbol('↿'), symbol('↾'), symbol('⇃'), symbol('⇈'), symbol('⇊'),
      symbol('⟶'), symbol('⟵'), symbol('⟷'), symbol('⟹'), symbol('⟸'), symbol('⟺'),
    ],
  },
  {
    id: 'logic',
    name: 'Logic',
    icon: '∴',
    buttonLabel: 'Logic symbols',
    items: [
      symbol('∴'), symbol('∵'), symbol('∀'), symbol('∃'), symbol('∄'), symbol('∧'),
      symbol('∨'), symbol('¬'), symbol('⊤'), symbol('⊥'), symbol('⊢'), symbol('⊣'),
      symbol('⊨'), symbol('⊩'), symbol('⊪'), symbol('⊫'), symbol('⊬'), symbol('⊭'),
      symbol('⊮'), symbol('⊯'), symbol('⟹'), symbol('⟸'), symbol('⟺'), symbol('⊕'),
      symbol('⋀'), symbol('⋁'),
    ],
  },
  {
    id: 'sets',
    name: 'Sets',
    icon: '∉',
    buttonLabel: 'Set symbols',
    items: [
      symbol('∈'), symbol('∉'), symbol('∊'), symbol('∋'), symbol('∌'), symbol('⊂'),
      symbol('⊃'), symbol('⊄'), symbol('⊅'), symbol('⊆'), symbol('⊇'), symbol('⊈'),
      symbol('⊉'), symbol('⊊'), symbol('⊋'), symbol('⊎'), symbol('∪'), symbol('∩'),
      symbol('∅'), symbol('∖'), symbol('⋐'), symbol('⋑'), symbol('⋒'), symbol('⋓'),
      symbol('⋃'), symbol('⋂'), symbol('℘'), symbol('∁'),
    ],
  },
  {
    id: 'miscellaneous',
    name: 'Miscellaneous',
    icon: '∂',
    buttonLabel: 'Miscellaneous symbols',
    items: [
      symbol('∂'), symbol('∞'), symbol('ℓ'), symbol('ℏ'), symbol('ℵ'), symbol('ℜ'),
      symbol('ℑ'), symbol('∆'), symbol('∇'), symbol('∠'), symbol('∟'), symbol('∡'),
      symbol('°'), symbol('ℝ'), symbol('ℕ'), symbol('ℤ'), symbol('ℚ'), symbol('ℂ'),
      symbol('♠'), symbol('♥'), symbol('♦'), symbol('♣'), symbol('⊾'), symbol('⊿'),
      symbol('∅'), symbol('⊤'), symbol('⊥'), symbol('∥'), symbol('∣'),
    ],
  },
  {
    id: 'greek-lower',
    name: 'Lowercase Greek',
    icon: 'λ',
    buttonLabel: 'Lowercase Greek letters',
    items: [
      symbol('α'), symbol('β'), symbol('γ'), symbol('δ'), symbol('ε'), symbol('ζ'),
      symbol('η'), symbol('θ'), symbol('ι'), symbol('κ'), symbol('λ'), symbol('μ'),
      symbol('ν'), symbol('ξ'), symbol('ο'), symbol('π'), symbol('ρ'), symbol('σ'),
      symbol('τ'), symbol('υ'), symbol('φ'), symbol('χ'), symbol('ψ'), symbol('ω'),
      symbol('ϑ'), symbol('ϕ'), symbol('ϖ'), symbol('ϱ'), symbol('ϰ'), symbol('ϵ'),
      symbol('ς'),
    ],
  },
  {
    id: 'greek-upper',
    name: 'Uppercase Greek',
    icon: 'Λ',
    buttonLabel: 'Uppercase Greek letters',
    items: [
      symbol('Α'), symbol('Β'), symbol('Γ'), symbol('Δ'), symbol('Ε'), symbol('Ζ'),
      symbol('Η'), symbol('Θ'), symbol('Ι'), symbol('Κ'), symbol('Λ'), symbol('Μ'),
      symbol('Ν'), symbol('Ξ'), symbol('Ο'), symbol('Π'), symbol('Ρ'), symbol('Σ'),
      symbol('Τ'), symbol('Υ'), symbol('Φ'), symbol('Χ'), symbol('Ψ'), symbol('Ω'),
    ],
  },
];

export function buildSymbolIndex(symbolsData) {
  const byChar = new Map();
  const byCodePoint = new Map();
  const list = Array.isArray(symbolsData?.symbols) ? symbolsData.symbols : (Array.isArray(symbolsData) ? symbolsData : []);
  for (const entry of list) {
    if (!entry || typeof entry.char !== 'string' || !entry.char) continue;
    byChar.set(entry.char, entry);
    if (entry.codePoint) byCodePoint.set(entry.codePoint, entry);
  }
  return { byChar, byCodePoint };
}

const codePointOf = char => `U+${char.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')}`;

function resolveSymbol(menuId, item, index) {
  const char = item.char;
  const meta = index.byChar.get(char) || FALLBACK_SYMBOLS[char] || null;
  const staticMeta = SYMBOL_LABELS[char];
  const name = item.name || meta?.name || staticMeta?.[0] || char;
  const description = item.description || meta?.description || (meta?.name ? meta.name.toLowerCase() : (staticMeta?.[0] || char));
  const codePoint = item.codePoint || meta?.codePoint || codePointOf(char);
  const rawLatex = item.latex || meta?.latex || (staticMeta?.[1] ? [staticMeta[1]] : []);
  const latex = Array.isArray(rawLatex) ? [...rawLatex] : [rawLatex];
  return {
    id: `${menuId}-${item.id || codePoint.toLowerCase().replace('u+', 'sym-')}`,
    kind: 'symbol',
    char,
    name,
    description,
    codePoint,
    latex,
    tags: Array.isArray(meta?.tags) ? [...meta.tags] : [],
    menu: menuId,
    title: `${char}  ${description}`,
    ...(meta || staticMeta ? {} : { missingData: true }),
  };
}

function resolveItem(menuId, item, index) {
  if (item.kind === 'space') {
    return {
      id: `${menuId}-${item.id}`,
      kind: 'space',
      width: item.width,
      ...(item.em != null ? { em: item.em } : {}),
      char: item.char,
      previewChar: '␣',
      name: item.name,
      description: item.description || item.name,
      latex: item.latex ? [item.latex] : [],
      menu: menuId,
      title: `${item.name}  ${item.latex || ''}`.trim(),
    };
  }
  if (item.kind === 'template') {
    return {
      id: `${menuId}-${item.id}`,
      kind: 'template',
      templateId: item.templateId,
      name: item.name,
      description: item.previewLatex || item.name,
      latex: item.previewLatex ? [item.previewLatex] : [],
      spec: A.clone(item.spec),
      menu: menuId,
      title: item.name,
    };
  }
  return resolveSymbol(menuId, item, index);
}

/** Attach symbol-table metadata and return a fresh menu tree. */
export function buildSymbolMenus(symbolsData = null) {
  const index = buildSymbolIndex(symbolsData);
  return SYMBOL_MENU_DEFS.map(menu => {
    const items = menu.items.map(item => resolveItem(menu.id, item, index));
    return {
      id: menu.id,
      name: menu.name,
      label: menu.name,
      icon: menu.icon,
      buttonLabel: menu.buttonLabel,
      items,
      symbols: items,
    };
  });
}

// Static menus with the symbol names and primary commands; insertion and
// previews work, and buildSymbolMenus(symbols) attaches the full table entries.
export const SYMBOL_MENUS = buildSymbolMenus();

export const SMALL_SYMBOL_CHARS = ['π', 'θ', '∞', '∈', '→', '∂', '≤', '≠', '±'];

export const SMALL_TEMPLATE_DEFS = [
  {
    id: 'sm-fence-paren',
    kind: 'template',
    name: 'Parentheses',
    title: 'Insert parentheses',
    spec: { template: 'fence', props: { left: '(', right: ')' }, slots: 1 },
  },
  {
    id: 'sm-fence-bracket',
    kind: 'template',
    name: 'Square brackets',
    title: 'Insert square brackets',
    spec: { template: 'fence', props: { left: '[', right: ']' }, slots: 1 },
  },
  {
    id: 'sm-fence-brace',
    kind: 'template',
    name: 'Braces',
    title: 'Insert braces',
    spec: { template: 'fence', props: { left: '{', right: '}' }, slots: 1 },
  },
  {
    id: 'sm-frac',
    kind: 'template',
    name: 'Fraction',
    title: 'Insert fraction',
    spec: { template: 'frac', props: {}, slots: 2 },
  },
  {
    id: 'sm-sum',
    kind: 'template',
    name: 'Sum',
    title: 'Insert sum without limits',
    spec: { template: 'nary', props: { op: '∑', limits: 'auto' }, slots: 4 },
  },
  {
    id: 'sm-sqrt',
    kind: 'template',
    name: 'Square root',
    title: 'Insert square root',
    spec: { template: 'root', props: {}, slots: 1 },
  },
  {
    id: 'sm-sup',
    kind: 'script',
    script: 'sup',
    name: 'Superscript',
    title: 'Insert superscript',
    previewSpec: { template: 'scripts', props: { hasSup: true }, slots: 3 },
  },
  {
    id: 'sm-sub',
    kind: 'script',
    script: 'sub',
    name: 'Subscript',
    title: 'Insert subscript',
    previewSpec: { template: 'scripts', props: { hasSub: true }, slots: 3 },
  },
  {
    id: 'sm-subsup',
    kind: 'script',
    script: 'both',
    name: 'Sub and superscript',
    title: 'Insert subscript and superscript',
    previewSpec: { template: 'scripts', props: { hasSub: true, hasSup: true }, slots: 3 },
  },
];

export function buildSmallBar(symbolsData = null) {
  const index = buildSymbolIndex(symbolsData);
  const symbols = SMALL_SYMBOL_CHARS.map(char => ({
    ...resolveSymbol('small-bar', { char }, index),
    id: `small-bar-${char.codePointAt(0).toString(16)}`,
  }));
  const templates = SMALL_TEMPLATE_DEFS.map(item => ({
    id: `small-bar-${item.id}`,
    kind: item.kind,
    ...(item.script ? { script: item.script } : {}),
    ...(item.spec ? { spec: A.clone(item.spec) } : {}),
    ...(item.previewSpec ? { previewSpec: A.clone(item.previewSpec), spec: A.clone(item.previewSpec) } : {}),
    name: item.name,
    title: item.title,
    menu: 'small-bar',
  }));
  return [...symbols, ...templates];
}

export const SMALL_BAR = buildSmallBar();

const ensureEditor = editor => {
  if (!editor || typeof editor.insertNodes !== 'function') {
    throw new Error('The equation editor is not available.');
  }
};

/** AST nodes for a symbol or space item; template items use the editor helper. */
export function symbolMenuItemNodes(item) {
  if (!item || typeof item !== 'object') throw new Error('No symbol item was chosen.');
  if (item.kind === 'space') {
    return [item.width === 'custom' ? A.space('custom', item.em ?? 0.25) : A.space(item.width)];
  }
  if (item.kind === 'template') {
    return [A.createTemplateFromSpec(item.spec)];
  }
  if (typeof item.char !== 'string' || !item.char) throw new Error('The chosen symbol is empty.');
  return [A.char(item.char)];
}

/** Renderer-ready document for a menu item picture. */
export function symbolMenuItemDoc(item) {
  if (!item || typeof item !== 'object') throw new Error('No symbol item was chosen.');
  if (item.kind === 'template') {
    return A.createMath([A.createTemplateFromSpec(item.spec, {}, true)]);
  }
  if (item.kind === 'script') {
    return A.createMath([A.createTemplateFromSpec(item.previewSpec, {}, true)]);
  }
  if (item.kind === 'space') {
    return A.createMath([A.char(item.previewChar || '␣', 'symbol')]);
  }
  return A.createMath([A.char(item.char)]);
}

/** Insert a chosen symbol-menu item at the editor caret. */
export function insertSymbolMenuItem(editor, item) {
  ensureEditor(editor);
  if (!item || typeof item !== 'object') throw new Error('No symbol item was chosen.');
  if (item.kind === 'template') {
    editor.insertTemplate(item.spec);
    return item;
  }
  editor.insertNodes(symbolMenuItemNodes(item));
  return item;
}

/** Insert a one-click small-bar item (symbol or small template). */
export function insertSmallBarItem(editor, item) {
  ensureEditor(editor);
  if (!item || typeof item !== 'object') throw new Error('No small-bar item was chosen.');
  if (item.kind === 'script') {
    if (typeof editor.startScript !== 'function') throw new Error('The equation editor cannot start a script here.');
    editor.startScript(item.script);
    return item;
  }
  if (item.kind === 'template') {
    editor.insertTemplate(item.spec);
    return item;
  }
  editor.insertNodes(symbolMenuItemNodes(item));
  return item;
}

export default {
  FALLBACK_SYMBOLS,
  SYMBOL_MENU_DEFS,
  SYMBOL_MENUS,
  SMALL_SYMBOL_CHARS,
  SMALL_TEMPLATE_DEFS,
  SMALL_BAR,
  buildSymbolIndex,
  buildSymbolMenus,
  buildSmallBar,
  symbolMenuItemNodes,
  symbolMenuItemDoc,
  insertSymbolMenuItem,
  insertSmallBarItem,
};
