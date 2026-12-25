/**
 * Chemistry calculator workspace panel.
 *
 * Mounts a complete, accessible chemistry calculator into an existing
 * workspace panel. The panel renders forms for reactions, molar mass,
 * stoichiometry, solutions, acids and bases, gas laws, oxidation states,
 * electrochemistry and molecular structures, and renders every result as
 * typeset maths/chemistry through Formularly's layout engine.
 *
 * The controller is deliberately independent of the app shell: pass an editor
 * object exposing getLatex(), insertNodes() and focus() to enable the
 * editor round trip. Copy and notify callbacks are optional.
 */
import * as A from '../core/ast.js';
import { parseLatex } from '../core/latex.js';
import { renderMathSvg } from '../core/render.js';
import {
  parseChemFormula, parseElectronConfig, lewisStructure, smilesSummary,
  isSmilesReaction, parseSmilesReaction, parseSmiles, splitResonanceSmiles,
} from '../core/chemistry.js';
import {
  percentComposition, empiricalFormula, predictProducts, balanceReaction, balanceReactionOrPredict,
  classifyReaction, netIonicEquation, stoichiometry, dilution, ph, gasLaw,
  oxidationStates, electrochemistry, splitReactionInput, splitSpeciesSide, parseSpecies,
  reactionDisplayText, speciesBaseFormula, speciesDisplayFormula,
} from '../core/chem-calculator.js';
import { nameForFormula } from '../core/reaction-names.js';

const esc = s => String(s ?? '')
  .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;').replace(/'/g, '&#39;');

let instanceSeq = 0;

const TABS = [
  { id: 'reaction', label: 'Reaction' },
  { id: 'molar-mass', label: 'Molar mass' },
  { id: 'stoichiometry', label: 'Stoichiometry' },
  { id: 'solutions', label: 'Solutions' },
  { id: 'acids', label: 'Acids & bases' },
  { id: 'gases', label: 'Gas laws' },
  { id: 'oxidation', label: 'Oxidation' },
  { id: 'electrochemistry', label: 'Electrochemistry' },
  { id: 'structure', label: 'Structure' },
];

const EXAMPLES = {
  reaction: [
    { label: 'CH₄ combustion', action: 'predict', fields: { reaction: 'CH4 + O2' } },
    { label: 'Neutralisation', action: 'predict', fields: { reaction: 'HCl + NaOH' } },
    { label: 'Zn + CuSO₄', action: 'predict', fields: { reaction: 'Zn + CuSO4' } },
    { label: 'AgNO₃ + NaCl', action: 'predict', fields: { reaction: 'AgNO3 + NaCl' } },
    { label: 'Na + water', action: 'predict', fields: { reaction: 'Na + H2O' } },
    { label: 'CaCO₃ (heat)', action: 'predict', fields: { reaction: 'CaCO3' } },
    { label: 'Cu + HCl', action: 'predict', fields: { reaction: 'Cu + HCl' } },
    { label: 'Permanganate redox', action: 'predict', fields: { reaction: 'MnO4^- + Fe2+ + H+ ->' } },
  ],
  'molar-mass': [
    { label: 'H₂O', action: 'molar-mass', fields: { 'mm-formula': 'H2O' } },
    { label: 'NaCl', action: 'molar-mass', fields: { 'mm-formula': 'NaCl' } },
    { label: 'CaCO₃', action: 'molar-mass', fields: { 'mm-formula': 'CaCO3' } },
    { label: 'CuSO₄·5H₂O', action: 'molar-mass', fields: { 'mm-formula': 'CuSO4·5H2O' } },
    { label: 'Fe₂(SO₄)₃', action: 'molar-mass', fields: { 'mm-formula': 'Fe2(SO4)3' } },
    { label: 'Empirical CH₂O', action: 'empirical-formula', fields: { 'empirical-input': 'C:40.0, H:6.7, O:53.3' } },
  ],
  stoichiometry: [
    { label: '4.0 g H₂ → H₂O', action: 'stoichiometry', fields: { 'stoich-equation': '2H2 + O2 -> 2H2O', 'stoich-species-1': 'H2', 'stoich-amount-1': '4.0', 'stoich-unit-1': 'g', 'stoich-target': 'H2O' } },
    { label: '10.0 g H₂ + 32.0 g O₂', action: 'stoichiometry', fields: { 'stoich-equation': '2H2 + O2 -> 2H2O', 'stoich-species-1': 'H2', 'stoich-amount-1': '10.0', 'stoich-unit-1': 'g', 'stoich-species-2': 'O2', 'stoich-amount-2': '32.0', 'stoich-unit-2': 'g', 'stoich-target': 'H2O' } },
  ],
  solutions: [
    { label: '50 mL of 2.0 M → 0.50 M', action: 'dilution', fields: { 'sol-c1': '2.0', 'sol-v1': '50', 'sol-c2': '0.50', 'sol-v2': '' } },
    { label: 'Dilute 25 mL of 0.80 M to 100 mL', action: 'dilution', fields: { 'sol-c1': '0.80', 'sol-v1': '25', 'sol-c2': '', 'sol-v2': '100' } },
  ],
  acids: [
    { label: '0.010 M HCl', action: 'ph', fields: { 'ph-type': 'strong-acid', 'ph-conc': '0.010', 'ph-ka': '', 'ph-kb': '', 'ph-pka': '', 'ph-acid': '', 'ph-base': '' } },
    { label: '0.10 M acetic acid', action: 'ph', fields: { 'ph-type': 'weak-acid', 'ph-conc': '0.10', 'ph-ka': '1.8e-5', 'ph-kb': '', 'ph-pka': '', 'ph-acid': '', 'ph-base': '' } },
    { label: 'Equimolar buffer, pKa 4.76', action: 'ph', fields: { 'ph-type': 'buffer', 'ph-conc': '', 'ph-ka': '', 'ph-kb': '', 'ph-pka': '4.76', 'ph-acid': '0.10', 'ph-base': '0.10' } },
  ],
  gases: [
    { label: '1.00 mol at 273.15 K, 1 atm', action: 'gas', fields: { 'gas-unknown': 'V', 'gas-p': '1.0', 'gas-v': '', 'gas-n': '1.00', 'gas-t': '273.15' } },
    { label: '2.00 mol at 298.15 K, 1 atm', action: 'gas', fields: { 'gas-unknown': 'V', 'gas-p': '1.0', 'gas-v': '', 'gas-n': '2.00', 'gas-t': '298.15' } },
  ],
  oxidation: [
    { label: 'Mn in KMnO₄', action: 'oxidation', fields: { 'ox-formula': 'KMnO4', 'ox-target': 'Mn' } },
    { label: 'Cr in K₂Cr₂O₇', action: 'oxidation', fields: { 'ox-formula': 'K2Cr2O7', 'ox-target': 'Cr' } },
    { label: 'O in H₂O₂', action: 'oxidation', fields: { 'ox-formula': 'H2O2', 'ox-target': 'O' } },
    { label: 'N in NH₄⁺', action: 'oxidation', fields: { 'ox-formula': 'NH4+', 'ox-target': 'N' } },
  ],
  electrochemistry: [
    { label: 'Zn | Zn²⁺ ‖ Cu²⁺ | Cu', action: 'electrochemistry', fields: { 'cell-notation': 'Zn | Zn2+ || Cu2+ | Cu', 'cell-q': '', 'cell-n': '' } },
    { label: 'Cu | Cu²⁺ ‖ Ag⁺ | Ag', action: 'electrochemistry', fields: { 'cell-notation': 'Cu | Cu2+ || Ag+ | Ag', 'cell-q': '', 'cell-n': '' } },
  ],
  structure: [
    { label: 'Orbital diagram (P)', action: 'orbital', fields: { 'structure-input': '1s2 2s2 2p3' } },
    { label: 'Lewis structure (O)', action: 'lewis', fields: { 'structure-input': 'O' } },
    { label: 'Benzene SMILES', action: 'structure-smiles', fields: { 'structure-input': 'C1=CC=CC=C1' } },
    { label: 'Chiral centre (SMILES)', action: 'structure-smiles', fields: { 'structure-input': '[C@H](F)(Cl)Br' } },
    { label: 'Reaction scheme (SMILES)', action: 'structure-smiles', fields: { 'structure-input': 'CCO>>CC=O' } },
    { label: 'Polymer repeat unit', action: 'structure-smiles', fields: { 'structure-input': '(*CC*)n' } },
    { label: 'Parse formula (H₂SO₄)', action: 'parse', fields: { 'structure-input': 'H2SO4' } },
  ],
};

function renderExamples(tab) {
  const list = EXAMPLES[tab] || [];
  if (!list.length) return '';
  return `<div class="chem-calc-examples" aria-label="Examples">${list.map((ex, i) =>
    `<button type="button" class="chem-calc-chip-btn" data-chem-example="${i}">${esc(ex.label)}</button>`).join('')}</div>`;
}

function renderReactionPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-reaction" role="tabpanel" aria-labelledby="${id}-tab-reaction" data-chem-panel="reaction">
    <div class="chem-calc-panel-head">
      <h3>Reaction &amp; products</h3>
      <p>Enter reactants to predict and balance the products, or write a full equation with an arrow to balance it. Charges use mhchem notation such as <code>Fe^2+</code> and <code>MnO4^-</code>.</p>
    </div>
    <div class="chem-calc-field">
      <label for="${id}-reaction">Reaction or reactants</label>
      <textarea id="${id}-reaction" data-field="reaction" rows="2" spellcheck="false" autocomplete="off" autocapitalize="off" placeholder="e.g. CH4 + O2  or  H2 + O2 -&gt; H2O"></textarea>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="predict">Predict products</button>
      <button type="button" class="btn secondary" data-chem-calc-action="balance" title="Balances a full equation, or predicts and balances the products when only reactants are given">Balance equation</button>
      <button type="button" class="btn secondary" data-chem-calc-action="net-ionic">Net ionic equation</button>
    </div>
    ${renderExamples('reaction')}
  </section>`;
}

function renderMolarMassPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-molar-mass" role="tabpanel" aria-labelledby="${id}-tab-molar-mass" data-chem-panel="molar-mass" hidden>
    <div class="chem-calc-panel-head">
      <h3>Molar mass &amp; composition</h3>
      <p>Enter a formula, hydrate or ion. Standard atomic weights (CIAAW 2021) are used.</p>
    </div>
    <div class="chem-calc-field">
      <label for="${id}-mm-formula">Formula</label>
      <input id="${id}-mm-formula" type="text" data-field="mm-formula" spellcheck="false" autocomplete="off" placeholder="e.g. CuSO4·5H2O or Fe2(SO4)3">
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="molar-mass">Calculate molar mass</button>
      <button type="button" class="btn secondary" data-chem-calc-action="percent-composition">Percent composition</button>
    </div>
    <fieldset class="chem-calc-fieldset">
      <legend>Empirical formula from percent composition</legend>
      <div class="chem-calc-field">
        <label for="${id}-empirical-input">Element : percent (comma separated)</label>
        <input id="${id}-empirical-input" type="text" data-field="empirical-input" spellcheck="false" autocomplete="off" placeholder="C:40.0, H:6.7, O:53.3">
      </div>
      <div class="chem-calc-actions">
        <button type="button" class="btn secondary" data-chem-calc-action="empirical-formula">Find empirical formula</button>
      </div>
    </fieldset>
    ${renderExamples('molar-mass')}
  </section>`;
}

function renderStoichiometryPanel(id) {
  const unitOptions = ['g', 'mol', 'mmol', 'particles', 'L'].map(u => `<option value="${u}">${u === 'particles' ? 'particles' : u}</option>`).join('');
  return `
  <section class="chem-calc-panel" id="${id}-panel-stoichiometry" role="tabpanel" aria-labelledby="${id}-tab-stoichiometry" data-chem-panel="stoichiometry" hidden>
    <div class="chem-calc-panel-head">
      <h3>Stoichiometry</h3>
      <p>Convert between grams, moles, particles and gas volume. With two reactants the limiting reagent is identified.</p>
    </div>
    <div class="chem-calc-field">
      <label for="${id}-stoich-equation">Balanced equation or reaction</label>
      <input id="${id}-stoich-equation" type="text" data-field="stoich-equation" spellcheck="false" autocomplete="off" value="2H2 + O2 -&gt; 2H2O">
    </div>
    <fieldset class="chem-calc-fieldset">
      <legend>Known reactant amounts</legend>
      <div class="chem-calc-row">
        <div class="chem-calc-field"><label for="${id}-stoich-species-1">Species</label><input id="${id}-stoich-species-1" type="text" data-field="stoich-species-1" spellcheck="false" placeholder="H2"></div>
        <div class="chem-calc-field"><label for="${id}-stoich-amount-1">Amount</label><input id="${id}-stoich-amount-1" type="number" step="any" data-field="stoich-amount-1" placeholder="4.0"></div>
        <div class="chem-calc-field narrow"><label for="${id}-stoich-unit-1">Unit</label><select id="${id}-stoich-unit-1" data-field="stoich-unit-1">${unitOptions}</select></div>
      </div>
      <div class="chem-calc-row">
        <div class="chem-calc-field"><label for="${id}-stoich-species-2">Second species (optional)</label><input id="${id}-stoich-species-2" type="text" data-field="stoich-species-2" spellcheck="false" placeholder="O2"></div>
        <div class="chem-calc-field"><label for="${id}-stoich-amount-2">Amount</label><input id="${id}-stoich-amount-2" type="number" step="any" data-field="stoich-amount-2" placeholder="32.0"></div>
        <div class="chem-calc-field narrow"><label for="${id}-stoich-unit-2">Unit</label><select id="${id}-stoich-unit-2" data-field="stoich-unit-2">${unitOptions}</select></div>
      </div>
    </fieldset>
    <div class="chem-calc-row">
      <div class="chem-calc-field"><label for="${id}-stoich-target">Target product</label><input id="${id}-stoich-target" type="text" data-field="stoich-target" spellcheck="false" placeholder="H2O"></div>
      <div class="chem-calc-field"><label for="${id}-stoich-yield">Percent yield (optional)</label><input id="${id}-stoich-yield" type="number" step="any" data-field="stoich-yield" placeholder="e.g. 85"></div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="stoichiometry">Calculate stoichiometry</button>
    </div>
    ${renderExamples('stoichiometry')}
  </section>`;
}

function renderSolutionsPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-solutions" role="tabpanel" aria-labelledby="${id}-tab-solutions" data-chem-panel="solutions" hidden>
    <div class="chem-calc-panel-head">
      <h3>Dilution &amp; solutions</h3>
      <p>Use C₁V₁ = C₂V₂. Leave the unknown value blank and enter the other three.</p>
    </div>
    <div class="chem-calc-row two">
      <div class="chem-calc-field"><label for="${id}-sol-c1">C₁ (M)</label><input id="${id}-sol-c1" type="number" step="any" data-field="sol-c1" placeholder="2.0"></div>
      <div class="chem-calc-field"><label for="${id}-sol-v1">V₁ (mL)</label><input id="${id}-sol-v1" type="number" step="any" data-field="sol-v1" placeholder="50"></div>
      <div class="chem-calc-field"><label for="${id}-sol-c2">C₂ (M)</label><input id="${id}-sol-c2" type="number" step="any" data-field="sol-c2" placeholder="0.50"></div>
      <div class="chem-calc-field"><label for="${id}-sol-v2">V₂ (mL)</label><input id="${id}-sol-v2" type="number" step="any" data-field="sol-v2" placeholder="leave blank"></div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="dilution">Solve dilution</button>
    </div>
    ${renderExamples('solutions')}
  </section>`;
}

function renderAcidsPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-acids" role="tabpanel" aria-labelledby="${id}-tab-acids" data-chem-panel="acids" hidden>
    <div class="chem-calc-panel-head">
      <h3>Acids &amp; bases</h3>
      <p>Strong and weak acids/bases use the exact quadratic where needed; buffers use Henderson–Hasselbalch.</p>
    </div>
    <div class="chem-calc-row">
      <div class="chem-calc-field">
        <label for="${id}-ph-type">Type</label>
        <select id="${id}-ph-type" data-field="ph-type">
          <option value="strong-acid">Strong acid</option>
          <option value="strong-base">Strong base</option>
          <option value="weak-acid">Weak acid</option>
          <option value="weak-base">Weak base</option>
          <option value="buffer">Buffer</option>
        </select>
      </div>
      <div class="chem-calc-field" data-ph-field="strong-acid strong-base weak-acid weak-base">
        <label for="${id}-ph-conc">Concentration (M)</label>
        <input id="${id}-ph-conc" type="number" step="any" data-field="ph-conc" placeholder="0.10">
      </div>
      <div class="chem-calc-field" data-ph-field="weak-acid">
        <label for="${id}-ph-ka">Kₐ</label>
        <input id="${id}-ph-ka" type="text" data-field="ph-ka" spellcheck="false" placeholder="1.8e-5">
      </div>
      <div class="chem-calc-field" data-ph-field="weak-base">
        <label for="${id}-ph-kb">K_b</label>
        <input id="${id}-ph-kb" type="text" data-field="ph-kb" spellcheck="false" placeholder="1.8e-5">
      </div>
      <div class="chem-calc-field" data-ph-field="buffer">
        <label for="${id}-ph-pka">pKₐ</label>
        <input id="${id}-ph-pka" type="number" step="any" data-field="ph-pka" placeholder="4.76">
      </div>
      <div class="chem-calc-field" data-ph-field="buffer">
        <label for="${id}-ph-acid">[HA] (M)</label>
        <input id="${id}-ph-acid" type="number" step="any" data-field="ph-acid" placeholder="0.10">
      </div>
      <div class="chem-calc-field" data-ph-field="buffer">
        <label for="${id}-ph-base">[A⁻] (M)</label>
        <input id="${id}-ph-base" type="number" step="any" data-field="ph-base" placeholder="0.10">
      </div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="ph">Calculate pH</button>
    </div>
    ${renderExamples('acids')}
  </section>`;
}

function renderGasesPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-gases" role="tabpanel" aria-labelledby="${id}-tab-gases" data-chem-panel="gases" hidden>
    <div class="chem-calc-panel-head">
      <h3>Ideal gas law</h3>
      <p>PV = nRT with R = 0.082057 L·atm·mol⁻¹·K⁻¹. Choose the unknown or leave exactly one value blank.</p>
    </div>
    <div class="chem-calc-row">
      <div class="chem-calc-field narrow"><label for="${id}-gas-unknown">Unknown</label><select id="${id}-gas-unknown" data-field="gas-unknown"><option value="V">V</option><option value="P">P</option><option value="n">n</option><option value="T">T</option></select></div>
      <div class="chem-calc-field"><label for="${id}-gas-p">P (atm)</label><input id="${id}-gas-p" type="number" step="any" data-field="gas-p" placeholder="1.0"></div>
      <div class="chem-calc-field"><label for="${id}-gas-v">V (L)</label><input id="${id}-gas-v" type="number" step="any" data-field="gas-v" placeholder="leave blank"></div>
      <div class="chem-calc-field"><label for="${id}-gas-n">n (mol)</label><input id="${id}-gas-n" type="number" step="any" data-field="gas-n" placeholder="1.00"></div>
      <div class="chem-calc-field"><label for="${id}-gas-t">T (K)</label><input id="${id}-gas-t" type="number" step="any" data-field="gas-t" placeholder="273.15"></div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="gas">Calculate gas law</button>
    </div>
    ${renderExamples('gases')}
  </section>`;
}

function renderOxidationPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-oxidation" role="tabpanel" aria-labelledby="${id}-tab-oxidation" data-chem-panel="oxidation" hidden>
    <div class="chem-calc-panel-head">
      <h3>Oxidation states</h3>
      <p>Assign oxidation states from the formula and charge. Optionally name the element to highlight.</p>
    </div>
    <div class="chem-calc-row">
      <div class="chem-calc-field"><label for="${id}-ox-formula">Formula or ion</label><input id="${id}-ox-formula" type="text" data-field="ox-formula" spellcheck="false" autocomplete="off" placeholder="e.g. KMnO4 or MnO4^-"></div>
      <div class="chem-calc-field narrow"><label for="${id}-ox-target">Element (optional)</label><input id="${id}-ox-target" type="text" data-field="ox-target" spellcheck="false" autocomplete="off" placeholder="Mn"></div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="oxidation">Find oxidation states</button>
    </div>
    ${renderExamples('oxidation')}
  </section>`;
}

function renderElectrochemistryPanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-electrochemistry" role="tabpanel" aria-labelledby="${id}-tab-electrochemistry" data-chem-panel="electrochemistry" hidden>
    <div class="chem-calc-panel-head">
      <h3>Electrochemistry</h3>
      <p>Enter a cell in standard notation. Optionally add a reaction quotient Q for the Nernst equation.</p>
    </div>
    <div class="chem-calc-field">
      <label for="${id}-cell-notation">Cell notation</label>
      <input id="${id}-cell-notation" type="text" data-field="cell-notation" spellcheck="false" autocomplete="off" placeholder="Zn | Zn2+ || Cu2+ | Cu">
    </div>
    <div class="chem-calc-row">
      <div class="chem-calc-field"><label for="${id}-cell-q">Q (optional)</label><input id="${id}-cell-q" type="number" step="any" data-field="cell-q" placeholder="e.g. 1"></div>
      <div class="chem-calc-field"><label for="${id}-cell-n">Electrons n (optional)</label><input id="${id}-cell-n" type="number" step="1" data-field="cell-n" placeholder="auto"></div>
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="electrochemistry">Calculate E°cell</button>
    </div>
    ${renderExamples('electrochemistry')}
  </section>`;
}

function renderStructurePanel(id) {
  return `
  <section class="chem-calc-panel" id="${id}-panel-structure" role="tabpanel" aria-labelledby="${id}-tab-structure" data-chem-panel="structure" hidden>
    <div class="chem-calc-panel-head">
      <h3>Formula, orbital, Lewis &amp; SMILES</h3>
      <p>Typeset a formula or reaction, build an orbital diagram, draw a Lewis dot structure or a molecular structure from SMILES.</p>
    </div>
    <div class="chem-calc-field">
      <label for="${id}-structure-input">Formula, reaction, configuration or SMILES</label>
      <input id="${id}-structure-input" type="text" data-field="structure-input" spellcheck="false" autocomplete="off" placeholder="e.g. 1s2 2s2 2p3, O, C1=CC=CC=C1">
    </div>
    <div class="chem-calc-actions">
      <button type="button" class="btn primary" data-chem-calc-action="parse">Parse formula / reaction</button>
      <button type="button" class="btn secondary" data-chem-calc-action="orbital">Orbital diagram</button>
      <button type="button" class="btn secondary" data-chem-calc-action="lewis">Lewis structure</button>
      <button type="button" class="btn secondary" data-chem-calc-action="structure-smiles">SMILES structure</button>
    </div>
    ${renderExamples('structure')}
  </section>`;
}

function shellHtml(id) {
  return `
  <div class="chem-calc-header card-header compact">
    <div class="card-title">
      <svg aria-hidden="true"><use href="#i-flask"/></svg>
      Chemistry calculator
    </div>
    <div class="card-actions chem-calc-header-actions">
      <span class="badge teal" data-chem-calc-status role="status" aria-live="polite">Ready</span>
      <button type="button" class="small-btn" data-chem-calc-action="from-editor">Use editor equation</button>
    </div>
  </div>
  <div class="chem-calc-tabs" role="tablist" aria-label="Chemistry calculator sections">
    ${TABS.map((t, i) => `<button type="button" class="chem-calc-tab${i === 0 ? ' active' : ''}" role="tab" id="${id}-tab-${t.id}" aria-controls="${id}-panel-${t.id}" aria-selected="${i === 0 ? 'true' : 'false'}" tabindex="${i === 0 ? '0' : '-1'}" data-chem-tab="${t.id}">${esc(t.label)}</button>`).join('')}
  </div>
  <div class="chem-calc-body">
    ${renderReactionPanel(id)}
    ${renderMolarMassPanel(id)}
    ${renderStoichiometryPanel(id)}
    ${renderSolutionsPanel(id)}
    ${renderAcidsPanel(id)}
    ${renderGasesPanel(id)}
    ${renderOxidationPanel(id)}
    ${renderElectrochemistryPanel(id)}
    ${renderStructurePanel(id)}
    <div class="chem-calc-output" data-chem-output aria-live="polite" aria-atomic="true">
      <p class="chem-calc-hint">Choose a section, enter a formula or reaction, or load the current equation from the editor.</p>
    </div>
  </div>`;
}

function latexToAst(latex) {
  if (!latex) return null;
  try {
    const parsed = parseLatex(latex);
    return parsed.doc && parsed.doc.children && parsed.doc.children.length ? parsed.doc : null;
  } catch {
    return null;
  }
}

function payloadNodes(payload) {
  if (!payload || payload.noInsert) return [];
  if (payload.ast && Array.isArray(payload.ast.children) && payload.ast.children.length) return A.clone(payload.ast.children);
  if (payload.latex) {
    const ast = latexToAst(payload.latex);
    if (ast) return A.clone(ast.children);
  }
  if (payload.text) return [A.text(payload.text, 'text')];
  return [];
}

const ARROW_KINDS = {
  '→': 'rightarrow', '⟶': 'longrightarrow', '←': 'leftarrow', '⟵': 'leftarrow',
  '↔': 'leftrightarrow', '⇌': 'equilibrium', '⇒': 'Rightarrow', '⇐': 'Leftarrow',
  '⟹': 'Longrightarrow', '⟺': 'Leftrightarrow',
};

function arrowKind(symbol) {
  return ARROW_KINDS[symbol] || 'rightarrow';
}

const baseSpeciesFormula = (formula, charge) => speciesBaseFormula(formula, charge);

/**
 * Build chemistry nodes for a species, placing the ionic charge on the whole
 * species (MnO4^- becomes MnO4 with a superscript minus, never O4 with one).
 */
function speciesAstNodes(sp) {
  const formula = sp.formula || '';
  const charge = Number(sp.charge || 0);
  const base = baseSpeciesFormula(formula, charge);
  let baseNodes;
  try {
    const parsed = parseChemFormula(base);
    baseNodes = parsed.nodes && parsed.nodes.length ? parsed.nodes : [A.text(base || formula, 'chem')];
  } catch {
    baseNodes = [A.text(base || formula, 'chem')];
  }
  let nodes = baseNodes;
  if (charge) {
    const sign = charge > 0 ? '+' : '−';
    const mag = Math.abs(charge);
    const sup = mag === 1 ? [A.char(sign, 'chem')] : [...A.textToNodes(String(mag), 'number'), A.char(sign, 'chem')];
    nodes = [A.scripts(baseNodes, null, sup, { hasSub: false, hasSup: true })];
  }
  if (sp.state) nodes = [...nodes, A.text(`(${sp.state})`, 'chem-state')];
  return nodes;
}

function equationAstFromSides(left, right, arrow = '→', above = null, below = null, source = '') {
  const nodes = [];
  const pushSide = list => {
    list.forEach((item, idx) => {
      if (idx > 0) nodes.push(A.char('+', 'operator'));
      const coef = Number(item.coefficient ?? 1);
      if (coef !== 1) nodes.push(...A.textToNodes(String(coef), 'number'));
      nodes.push(...speciesAstNodes(item.species || item));
    });
  };
  pushSide(left);
  nodes.push(A.arrow(arrowKind(arrow), above ? [A.text(String(above), 'text')] : [], below ? [A.text(String(below), 'text')] : []));
  pushSide(right);
  return A.createMath([A.template('chem-equation', [nodes], { source })]);
}

function reactionAst(result) {
  const left = result.reactants.map((sp, i) => ({ species: sp, coefficient: Number(result.coefficients[i]) }));
  const right = result.products.map((sp, i) => ({ species: sp, coefficient: Number(result.coefficients[result.reactants.length + i]) }));
  const above = result.above ?? result.condition ?? null;
  const below = result.below ?? null;
  return equationAstFromSides(left, right, result.arrow || '→', above, below, result.equation || '');
}

function netIonicAst(net) {
  const mapSide = list => (list || []).map(x => ({
    species: { formula: x.formula, charge: x.charge, state: x.state },
    coefficient: x.coefficient || 1,
  }));
  return equationAstFromSides(mapSide(net.left), mapSide(net.right), '→', null, null, net.equation || '');
}

function quantityAst(symbol, formula, value, unit) {
  const sp = parseSpecies(formula);
  return A.createMath([
    A.char(symbol, 'function'), A.char('(', 'open'),
    A.template('chem-formula', [speciesAstNodes(sp)], { source: sp.formula }),
    A.char(')', 'close'), A.char('=', 'relation'),
    ...A.textToNodes(String(value), 'number'), A.space('thin'), A.text(unit, 'text'),
  ]);
}

function previewHtml(payload) {
  if (!payload) return '';
  let ast = payload.ast ? A.clone(payload.ast) : latexToAst(payload.previewLatex || payload.latex);
  if (!ast) return '';
  try {
    const { svg } = renderMathSvg(ast, {
      fontSize: 28, editing: false, color: 'currentColor', className: 'chem-calc-svg',
      ariaLabel: payload.text || payload.title || 'Typeset chemistry result',
    });
    return `<div class="chem-calc-preview" data-chem-preview>${svg}</div>`;
  } catch {
    return payload.text ? `<div class="chem-calc-preview chem-calc-preview-fallback">${esc(payload.text)}</div>` : '';
  }
}

function titleCase(text) {
  const s = String(text || '');
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

function displaySpeciesLabel(formula, charge) {
  const raw = String(formula || '').trim();
  let q = Number(charge || 0);
  let base = raw;
  if (!q) {
    try {
      const parsed = parseSpecies(raw);
      if (parsed && parsed.formula) {
        base = parsed.formula;
        q = Number(parsed.charge || 0);
      }
    } catch { /* keep the raw formula */ }
  }
  return speciesDisplayFormula(base, q);
}

function nameEntry(formula, name, nameKnown, role = 'product', charge = 0) {
  const f = String(formula || '').trim();
  if (!f) return null;
  const resolved = name && String(name).trim() ? String(name).trim() : nameForFormula(f);
  const known = nameKnown != null ? !!nameKnown : !!(resolved && resolved !== f);
  return {
    formula: f,
    displayFormula: displaySpeciesLabel(f, charge),
    name: resolved || f,
    nameKnown: known,
    role,
  };
}

export function reactionNameEntries(result) {
  if (!result || !Array.isArray(result.products)) return [];
  const records = Array.isArray(result.product_records) ? result.product_records : [];
  const out = [];
  result.products.forEach((sp, i) => {
    const formula = typeof sp === 'string' ? sp : (sp && (sp.formula || sp.raw)) || '';
    const charge = sp && typeof sp === 'object' ? Number(sp.charge || 0) : 0;
    const rec = records[i];
    const name = rec && rec.name ? rec.name : (sp && typeof sp === 'object' ? sp.name : undefined);
    const known = rec && typeof rec.name_known === 'boolean' ? rec.name_known
      : (sp && typeof sp === 'object' && typeof sp.nameKnown === 'boolean' ? sp.nameKnown : undefined);
    const entry = nameEntry(formula, name, known, 'product', charge);
    if (entry && entry.nameKnown && entry.name !== entry.formula) out.push(entry);
  });
  return out;
}

export function netIonicNameEntries(net) {
  if (!net) return [];
  const out = [];
  const seen = new Set();
  const add = (item, role) => {
    if (!item) return;
    const formula = typeof item === 'string' ? item : item.formula || '';
    const name = typeof item === 'object' ? item.name : undefined;
    const known = typeof item === 'object' ? (item.nameKnown ?? item.name_known) : undefined;
    const charge = typeof item === 'object' ? Number(item.charge || 0) : 0;
    const entry = nameEntry(formula, name, known, role, charge);
    if (!entry || !entry.nameKnown || entry.name === entry.formula) return;
    const key = `${entry.formula}|${role}`;
    if (seen.has(key)) return;
    seen.add(key);
    out.push(entry);
  };
  (net.left || net.net_left || []).forEach(item => add(item, 'species'));
  (net.right || net.net_right || []).forEach(item => add(item, 'species'));
  (net.spectator_records || []).forEach(item => add(item, 'spectator'));
  (net.spectators || []).forEach(item => {
    if (typeof item === 'string' && !item.includes('|')) add(item, 'spectator');
  });
  return out;
}

function namesHtml(names) {
  const rows = (names || []).filter(n => n && n.name && n.nameKnown !== false && n.name !== n.formula);
  if (!rows.length) return '';
  return `<div class="chem-calc-names" data-chem-names aria-label="Chemical names">${rows.map(n => `<span class="chem-calc-name" data-name-role="${esc(n.role || 'product')}"><span class="chem-calc-name-formula">${esc(n.displayFormula || n.formula)}</span> <span class="chem-calc-name-text">${esc(n.name)}</span></span>`).join('')}</div>`;
}

export function reactionPayload(result) {
  if (!result) throw new Error('No reaction result was produced.');
  if (result.noReaction) {
    return {
      kind: 'chemistry',
      title: titleCase(result.reactionType || 'Reaction'),
      status: 'No reaction',
      value: 'No reaction',
      text: 'No reaction',
      latex: '',
      noInsert: true,
      chips: [titleCase(result.reactionType || 'No reaction'), result.confidence ? `${titleCase(result.confidence)} confidence` : ''].filter(Boolean),
      explanation: result.explanation || '',
      notes: result.notes || [],
      steps: result.steps || [],
      extras: [],
    };
  }
  const type = result.reactionType || 'reaction';
  const names = reactionNameEntries(result);
  const extras = [];
  try {
    const net = netIonicEquation(result);
    if (net && net.ok && /[⁺⁻]/.test(net.equation) && net.equation !== result.equation) {
      extras.push({
        label: 'Net ionic equation',
        ast: netIonicAst(net),
        latex: net.latex,
        text: net.text || net.equation,
        names: netIonicNameEntries(net),
        chips: ['Spectator ions cancelled'],
        steps: net.steps || [],
      });
    }
  } catch { /* net ionic is optional when the reaction is molecular */ }
  const chips = [
    titleCase(type),
    result.confidence ? `${titleCase(result.confidence)} confidence` : '',
    result.verified ? 'Atoms & charge balanced' : '',
    result.charged ? 'Charge conserved' : 'Neutral',
    result.condition ? `Condition: ${result.condition}` : '',
  ].filter(Boolean);
  return {
    kind: 'chemistry',
    title: titleCase(type),
    status: result.verified ? 'Balanced' : 'Result',
    ast: reactionAst(result),
    latex: result.latex,
    text: reactionDisplayText(result) || result.equation,
    names,
    chips,
    explanation: result.explanation || '',
    notes: result.notes || [],
    steps: result.steps || [],
    extras,
  };
}

function molarMassPayload(mm, percent = false) {
  const comp = mm.composition || [];
  const lines = comp.map(c => `${c.element}: ${(c.percent != null ? c.percent : 0).toFixed(2)} % (${c.count} × ${c.mass.toFixed(3)} g/mol)`);
  const sp = parseSpecies(mm.formula);
  return {
    kind: 'chemistry',
    title: percent ? 'Percent composition' : 'Molar mass',
    status: 'Calculated',
    value: percent ? comp.map(c => `${c.element} ${c.percent.toFixed(2)} %`).join(' · ') : mm.formatted,
    ast: percent
      ? A.createMath([A.template('chem-formula', [speciesAstNodes(sp)], { source: mm.formula })])
      : quantityAst('M', mm.formula, mm.value, 'g/mol'),
    latex: percent
      ? `\\ce{${mm.formula}}`
      : `M(\\ce{${mm.formula}}) = ${mm.value}\\ \\mathrm{g/mol}`,
    text: percent ? `${mm.formula}: ${comp.map(c => `${c.element} ${c.percent.toFixed(2)} %`).join(', ')}` : mm.text,
    chips: [`Formula: ${mm.displayFormula}`, `M = ${mm.formatted}`, mm.charge ? `Charge ${mm.charge > 0 ? '+' : ''}${mm.charge}` : ''].filter(Boolean),
    explanation: percent ? 'Percent composition by mass.' : `${mm.formula} has a molar mass of ${mm.formatted}.`,
    notes: lines,
    steps: [],
    extras: [],
  };
}

function stoichiometryPayload(result) {
  const excess = result.excess || [];
  const chips = [
    `Limiting reagent: ${result.limiting.species}`,
    result.theoreticalYield ? `Theoretical yield: ${result.theoreticalYield.formatted}` : '',
    ...excess.map(e => `Excess ${e.species}: ${e.excessFormatted}`),
  ].filter(Boolean);
  const extras = [];
  if (result.target) {
    extras.push({
      label: 'Calculated mass',
      ast: quantityAst('m', result.target.species, result.target.value, 'g'),
      latex: `m(\\ce{${result.target.species}}) = ${result.target.value}\\ \\mathrm{g}`,
      text: `${result.target.display}`,
      chips: ['Theoretical yield'],
    });
  }
  return {
    kind: 'chemistry',
    title: 'Stoichiometry',
    status: 'Calculated',
    value: result.target ? result.target.display : result.equation,
    ast: reactionAst(result.reaction),
    latex: result.latex,
    text: result.target ? `${result.target.display} · ${result.equation}` : result.equation,
    chips,
    explanation: `The balanced equation is ${result.equation}. ${result.limiting.species} is the limiting reagent.`,
    notes: [],
    steps: result.steps || [],
    extras,
  };
}

function dilutionPayload(r) {
  return {
    kind: 'chemistry',
    title: 'Dilution',
    status: 'Solved',
    value: r.formatted,
    latex: r.latex,
    text: r.text,
    chips: ['C₁V₁ = C₂V₂', `Unknown: ${r.unknown.toUpperCase()}`],
    explanation: `Using C₁V₁ = C₂V₂, the missing value is ${r.formatted}.`,
    notes: [],
    steps: r.steps || [],
    extras: [],
  };
}

function phPayload(r) {
  const chips = [titleCase(r.type.replace(/-/g, ' ')), `pH = ${r.value}`];
  if (r.type === 'weak-acid' && r.approximationPH != null) {
    chips.push(`√ approximation: pH ${r.approximationPH.toFixed(2)}`);
  }
  return {
    kind: 'chemistry',
    title: 'Acids & bases',
    status: 'Calculated',
    value: r.formatted,
    latex: r.latex,
    text: r.text,
    chips,
    explanation: r.type === 'weak-acid'
      ? 'The weak-acid equilibrium is solved with the exact quadratic; the square-root approximation is shown for comparison only.'
      : 'The acid/base equilibrium calculation is complete.',
    notes: r.percentIonization != null ? [`Percent ionisation: ${r.percentIonization.toFixed(2)} %`] : [],
    steps: r.steps || [],
    extras: [],
  };
}

function gasPayload(r) {
  return {
    kind: 'chemistry',
    title: 'Ideal gas law',
    status: 'Solved',
    value: r.formatted,
    latex: r.latex,
    text: r.text,
    chips: ['PV = nRT', `Solved for ${r.unknown}`],
    explanation: `Using PV = nRT with R = ${r.gasConstant} L·atm·mol⁻¹·K⁻¹.`,
    notes: [],
    steps: r.steps || [],
    extras: [],
  };
}

function oxidationPayload(r) {
  const chips = r.order.map(el => `${el}: ${r.formattedStates[el] ?? '?'}`);
  return {
    kind: 'chemistry',
    title: 'Oxidation states',
    status: r.balanced ? 'Balanced' : 'Check sum',
    value: r.formatted,
    latex: r.latex,
    text: r.target ? `${r.formula}: ${r.formatted}` : `${r.formula}: ${r.formatted}`,
    chips,
    explanation: r.target ? `Oxidation state of ${r.target} in ${r.displayFormula} is ${r.formatted}` : `Oxidation states in ${r.displayFormula}.`,
    notes: [],
    steps: r.steps || [],
    extras: [],
  };
}

function electrochemistryPayload(r) {
  const chips = [
    `Anode: ${r.anode.metal} (${r.anode.potential.toFixed(2)} V)`,
    `Cathode: ${r.cathode.metal} (${r.cathode.potential.toFixed(2)} V)`,
    `${r.electrons} e⁻ transferred`,
    r.spontaneous ? 'Spontaneous' : 'Non-spontaneous',
  ];
  const notes = [
    `Oxidation: ${r.halfReactions.oxidation}`,
    `Reduction: ${r.halfReactions.reduction}`,
    `Overall: ${r.overallReaction}`,
  ];
  if (r.nernst) notes.push(`Nernst: E = ${r.nernst.formatted} for Q = ${r.nernst.Q}`);
  return {
    kind: 'chemistry',
    title: 'Electrochemistry',
    status: 'Calculated',
    value: r.formatted,
    latex: r.latex,
    text: r.text,
    chips,
    explanation: r.steps?.[0] || 'Standard cell potential.',
    notes,
    steps: r.steps || [],
    extras: [],
  };
}

function structurePayload(kind, input) {
  if (kind === 'orbital') {
    const cfg = parseElectronConfig(input);
    const ast = A.createMath([A.orbital(input)]);
    return {
      kind: 'chemistry', title: 'Orbital diagram', status: `${cfg.totalElectrons} electrons`,
      ast, latex: `\\orbital{${input}}`, text: `Orbital diagram: ${cfg.config}`,
      value: cfg.config,
      chips: cfg.subshells.map(s => `${s.label}: ${s.electrons} e⁻`),
      explanation: `Orbital diagram for ${cfg.config}.`,
      notes: [], steps: [], extras: [],
    };
  }
  if (kind === 'lewis') {
    const info = lewisStructure(input.trim());
    const ast = A.createMath([A.lewis(info.element)]);
    return {
      kind: 'chemistry', title: 'Lewis structure', status: `${info.dots} valence electrons`,
      ast, latex: `\\ce{[${info.element}]}`, text: `Lewis structure of ${info.name} (${info.dots} valence electrons)`,
      value: `${info.name} · ${info.dots} valence electron${info.dots === 1 ? '' : 's'}`,
      chips: [`Z = ${info.atomicNumber}`, `${info.dots} valence e⁻`],
      explanation: `Lewis dot structure of ${info.name}.`,
      notes: [], steps: [], extras: [],
    };
  }
  if (kind === 'structure-smiles') {
    const source = input.trim();
    const summary = smilesSummary(source);
    const ast = A.createMath([A.chemStructure(source)]);
    const latex = `\\chemfig{${source}}`;
    if (summary.kind === 'reaction') {
      const graphs = [...summary.reaction.reactants, ...summary.reaction.reagents, ...summary.reaction.products];
      const elements = [...new Set(graphs.flatMap(g => g.atoms.map(a => a.element)))];
      const chips = [
        `Reactants: ${summary.reactants}`, `Products: ${summary.products}`,
        ...(summary.reagents ? [`Reagents: ${summary.reagents}`] : []),
        `Elements: ${elements.join(', ')}`, `SMILES: ${source}`,
      ];
      return {
        kind: 'chemistry', title: 'Reaction scheme', status: `${summary.reactants} → ${summary.products}`,
        ast, latex, text: `Reaction scheme from ${source}`,
        value: `${summary.atoms} atoms, ${summary.bonds} bonds across ${summary.components} components`,
        chips, explanation: 'Reaction scheme drawn from a reaction SMILES string (reactants>>products or reactants>reagents>products).',
        notes: [], steps: [], extras: [],
      };
    }
    if (summary.kind === 'resonance') {
      return {
        kind: 'chemistry', title: 'Resonance structures', status: `${summary.forms} forms`,
        ast, latex, text: `Resonance structures from ${source}`,
        value: `${summary.forms} resonance forms, ${summary.atoms} atoms, ${summary.bonds} bonds`,
        chips: [`Resonance forms: ${summary.forms}`, `SMILES: ${source}`],
        explanation: 'Resonance structures drawn from delocalised forms separated by <-> or ↔.',
        notes: [], steps: [], extras: [],
      };
    }
    const graph = summary.graph;
    const elements = [...new Set(graph.atoms.map(a => a.element))];
    const chips = [`Elements: ${elements.join(', ')}`, `SMILES: ${source}`];
    if (summary.stereocenters) chips.push(`Stereocentres: ${summary.stereocenters}`);
    if (summary.aromaticRings) chips.push(`Aromatic rings: ${summary.aromaticRings}`);
    if (summary.repeatUnits) chips.push(`Repeat units: ${summary.repeatUnits}`);
    return {
      kind: 'chemistry', title: 'Structural formula', status: `${summary.atoms} atoms`,
      ast, latex, text: `Structural formula from ${source}`,
      value: `${summary.atoms} atoms, ${summary.bonds} bonds`,
      chips, explanation: 'Molecular structure drawn from the SMILES string.',
      notes: [], steps: [], extras: [],
    };
  }
  // Parse formula or reaction.
  const src = input.trim();
  const hasArrow = /(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)/.test(src);
  if (hasArrow) {
    const split = splitReactionInput(src);
    const left = splitSpeciesSide(split.leftText).map(s => {
      const sp = parseSpecies(s);
      return { species: sp, coefficient: sp.coefficient ?? 1 };
    });
    const right = splitSpeciesSide(split.rightText).map(s => {
      const sp = parseSpecies(s);
      return { species: sp, coefficient: sp.coefficient ?? 1 };
    });
    const ast = equationAstFromSides(left, right, split.arrow, split.above ?? split.condition ?? null, split.below ?? null, src);
    const speciesCount = left.length + right.length;
    return {
      kind: 'chemistry', title: 'Reaction equation', status: 'Typeset',
      ast, latex: `\\ce{${src}}`, text: src, value: src,
      chips: ['Reaction equation', `${speciesCount} species`],
      explanation: 'Chemistry equation typeset with the shared layout engine.',
      notes: [], steps: [], extras: [],
    };
  }
  const sp = parseSpecies(src);
  const ast = A.createMath([A.template('chem-formula', [speciesAstNodes(sp)], { source: src })]);
  const elementSummary = sp.order.map(el => `${el}${sp.elements[el] > 1 ? sp.elements[el] : ''}`).join(', ');
  return {
    kind: 'chemistry', title: 'Chemical formula', status: 'Typeset',
    ast, latex: `\\ce{${src}}`, text: src, value: src,
    chips: [`Charge ${sp.charge >= 0 ? '+' : ''}${sp.charge}`, elementSummary],
    explanation: `Formula parsed as ${elementSummary || 'a chemical species'}.`,
    notes: [], steps: [], extras: [],
  };
}

export function renderResultHtml(payload) {
  const preview = previewHtml(payload);
  const chips = (payload.chips || []).filter(Boolean);
  const notes = (payload.notes || []).filter(Boolean);
  const steps = (payload.steps || []).filter(Boolean);
  const extras = (payload.extras || []).map((extra, idx) => {
    const extraPreview = previewHtml(extra);
    const extraInsertable = payloadNodes(extra).length > 0;
    return `
      <div class="chem-calc-extra" data-chem-extra="${idx}">
        <div class="chem-calc-extra-head"><span>${esc(extra.label || 'Additional result')}</span>
          <div class="chem-calc-mini-actions">
            ${extraInsertable ? `<button type="button" class="small-btn" data-chem-calc-action="insert-extra" data-extra-index="${idx}">Insert into editor</button>` : ''}
            ${extra.latex ? `<button type="button" class="small-btn" data-chem-calc-action="copy-extra-latex" data-extra-index="${idx}">Copy LaTeX</button>` : ''}
            ${extra.text ? `<button type="button" class="small-btn" data-chem-calc-action="copy-extra-text" data-extra-index="${idx}">Copy text</button>` : ''}
          </div>
        </div>
        ${extraPreview}
        ${extra.text ? `<div class="chem-calc-extra-text">${esc(extra.text)}</div>` : ''}
        ${namesHtml(extra.names)}
        ${(extra.chips || []).length ? `<div class="chem-calc-meta">${extra.chips.map(c => `<span class="chem-calc-chip">${esc(c)}</span>`).join('')}</div>` : ''}
      </div>`;
  }).join('');
  const insertable = payloadNodes(payload).length > 0;
  return `
    <article class="chem-calc-result" data-chem-result>
      <div class="chem-calc-result-head">
        <div>
          <div class="chem-calc-result-title">${esc(payload.title || 'Result')}</div>
          ${payload.explanation ? `<p class="chem-calc-explanation">${esc(payload.explanation)}</p>` : ''}
        </div>
        <span class="chem-calc-status-pill ${payload.status === 'No reaction' || payload.status === 'Error' ? 'warn' : ''}">${esc(payload.status || 'Result')}</span>
      </div>
      ${payload.value ? `<div class="chem-calc-value" data-chem-value>${esc(payload.value)}</div>` : ''}
      ${preview}
      ${payload.text && payload.text !== payload.value ? `<div class="chem-calc-raw">${esc(payload.text)}</div>` : ''}
      ${payload.latex ? `<details class="chem-calc-latex"><summary>LaTeX</summary><code>${esc(payload.latex)}</code></details>` : ''}
      ${namesHtml(payload.names)}
      ${chips.length ? `<div class="chem-calc-meta">${chips.map(c => `<span class="chem-calc-chip">${esc(c)}</span>`).join('')}</div>` : ''}
      ${notes.length ? `<ul class="chem-calc-notes">${notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul>` : ''}
      ${steps.length ? `<ol class="chem-calc-steps">${steps.map(s => `<li>${esc(s)}</li>`).join('')}</ol>` : ''}
      ${extras}
      <div class="chem-calc-result-actions">
        ${insertable ? `<button type="button" class="btn primary" data-chem-calc-action="insert">Insert into editor</button>` : ''}
        ${payload.latex ? `<button type="button" class="btn secondary" data-chem-calc-action="copy-latex">Copy LaTeX</button>` : ''}
        ${payload.text ? `<button type="button" class="btn secondary" data-chem-calc-action="copy-text">Copy text</button>` : ''}
      </div>
    </article>`;
}

/** Extract the first chemistry expression from the editor's LaTeX. */
export function extractEditorChemistry(editor) {
  if (!editor || typeof editor.getLatex !== 'function') {
    throw new Error('The editor is not available.');
  }
  const latex = String(editor.getLatex() || '').trim();
  if (!latex) throw new Error('The editor is empty. Write a formula or \\ce{...} reaction first.');
  const ce = latex.match(/\\ce\s*\{((?:[^{}]|\{[^{}]*\})*)\}/);
  if (ce) {
    const input = ce[1].trim();
    return { kind: detectChemKind(input), input, raw: ce[0], source: 'editor' };
  }
  const cf = latex.match(/\\chemfig\s*\{([^{}]*)\}/);
  if (cf) return { kind: 'smiles', input: cf[1].trim(), raw: cf[0], source: 'editor' };
  const orb = latex.match(/\\orbital\s*\{([^{}]*)\}/);
  if (orb) return { kind: 'orbital', input: orb[1].trim(), raw: orb[0], source: 'editor' };
  // Accept a bare formula or reaction when the editor contains no other commands.
  const stripped = latex.replace(/\\(left|right|,|;|!|quad|qquad| )/g, '').trim();
  if (stripped && !/\\[A-Za-z]+/.test(stripped)) {
    return { kind: detectChemKind(stripped), input: stripped, raw: stripped, source: 'editor' };
  }
  throw new Error('The editor does not contain a \\ce{...} chemistry expression. Wrap the chemistry in \\ce{...} or use the Structure section.');
}

export function detectChemKind(input) {
  const text = String(input ?? '').trim();
  if (!text) return 'formula';
  if (/\\chemfig\s*\{/.test(text)) return 'smiles';
  if (/\\orbital\s*\{/.test(text)) return 'orbital';
  if (isSmilesReaction(text)) {
    try { parseSmilesReaction(text); return 'smiles'; } catch { /* fall through to reaction parsing */ }
  }
  const resonance = splitResonanceSmiles(text);
  if (resonance.length > 1) {
    const allSmiles = resonance.every(part => { try { parseSmiles(part); return true; } catch { return false; } });
    if (allSmiles) return 'smiles';
  }
  if (/(<=>|<->|<--|-->|<=|=>|->|<-|⇌|⇄|→|←|↔|⇒|⇐|⟺|⟹)/.test(text)) return 'reaction';
  if (splitReactionInput(text).leftText && splitReactionInput(text).hasArrow) return 'reaction';
  // Two or more species separated by + indicates a reaction even without an arrow.
  const side = text.split(/[→←⇌⇄]|->|<-/)[0] || text;
  if (/\+\s*[A-Z0-9([]/.test(side) && /^[A-Z0-9([]/.test(side.trim())) return 'reaction';
  if (/^\d+[spdf]\d*(\s+\d+[spdf]\d*)+$/i.test(text)) return 'orbital';
  if (/^[A-Za-z0-9@=#()\[\]\\/+\-*.%:]+$/.test(text) && (/[=#@*]/.test(text) || /^[bcnops]\d/.test(text))) return 'smiles';
  return 'formula';
}

/**
 * Mount the chemistry calculator.
 * @param {Element|string} mount Element or selector for the panel root.
 * @param {{ editor?: object, copy?: Function, notify?: Function }} options
 */
export function mountChemistryCalculator(mount, options = {}) {
  const root = typeof mount === 'string' ? document.querySelector(mount) : mount;
  if (!root) throw new Error('Chemistry calculator mount element was not found.');
  const id = `chemCalc${++instanceSeq}`;
  root.innerHTML = shellHtml(id);
  root.classList.add('chem-calc');
  const abort = new AbortController();
  const signal = abort.signal;
  const state = { activeTab: 'reaction', lastPayload: null };

  const output = () => root.querySelector('[data-chem-output]');
  const fieldEl = name => root.querySelector(`[data-field="${name}"]`);
  const getField = name => {
    const el = fieldEl(name);
    return el ? String(el.value ?? '').trim() : '';
  };
  const setField = (name, value) => {
    const el = fieldEl(name);
    if (!el) return;
    el.value = value == null ? '' : String(value);
  };
  const setStatus = text => {
    const el = root.querySelector('[data-chem-calc-status]');
    if (el) el.textContent = text;
    if (typeof options.notify === 'function') options.notify(text, text === 'Error' ? 'error' : 'info');
  };

  function setTab(tabId) {
    if (!TABS.some(t => t.id === tabId)) return;
    state.activeTab = tabId;
    root.querySelectorAll('[data-chem-tab]').forEach(btn => {
      const on = btn.dataset.chemTab === tabId;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-selected', String(on));
      btn.tabIndex = on ? 0 : -1;
    });
    root.querySelectorAll('[data-chem-panel]').forEach(panel => {
      panel.hidden = panel.dataset.chemPanel !== tabId;
    });
    updatePhFields();
  }

  function updatePhFields() {
    const typeEl = fieldEl('ph-type');
    if (!typeEl) return;
    const type = typeEl.value;
    root.querySelectorAll('[data-ph-field]').forEach(el => {
      const allowed = (el.dataset.phField || '').split(/\s+/);
      el.hidden = !allowed.includes(type);
    });
  }

  function showResult(payload) {
    state.lastPayload = payload;
    const out = output();
    if (!out) return;
    out.innerHTML = renderResultHtml(payload);
    setStatus(payload.status || 'Result');
    root.dispatchEvent(new CustomEvent('formularly:chem-result', { detail: payload, bubbles: true }));
  }

  function showError(error) {
    state.lastPayload = null;
    const out = output();
    const message = error && error.message ? error.message : String(error);
    if (out) {
      out.innerHTML = `<div class="chem-calc-error" role="alert"><strong>Chemistry error:</strong> ${esc(message)}</div>`;
    }
    setStatus('Error');
    root.dispatchEvent(new CustomEvent('formularly:chem-error', { detail: { message }, bubbles: true }));
  }

  function copyValue(value, label = 'Copied') {
    if (value == null || String(value) === '') return Promise.reject(new Error('There is no value to copy.'));
    const text = String(value);
    const fallbackCopy = () => {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch { ok = false; }
      ta.remove();
      return ok;
    };
    const finish = ok => {
      if (!ok) throw new Error('Copy failed. Select the text and copy it manually.');
      setStatus(label);
      return true;
    };
    if (typeof options.copy === 'function') {
      return Promise.resolve(options.copy(text, label)).then(res => finish(res !== false)).catch(() => finish(fallbackCopy()));
    }
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(text).then(() => finish(true)).catch(() => finish(fallbackCopy()));
    }
    return Promise.resolve().then(() => finish(fallbackCopy()));
  }

  function insertPayload(payload) {
    if (!payload) throw new Error('Run a calculation first.');
    if (!options.editor || typeof options.editor.insertNodes !== 'function') {
      throw new Error('The editor is not available. Open the editor workspace and try again.');
    }
    const nodes = payloadNodes(payload);
    if (!nodes.length) throw new Error('This result cannot be inserted into the editor.');
    options.editor.insertNodes(nodes);
    if (typeof options.editor.focus === 'function') options.editor.focus();
    setStatus('Inserted into editor');
    root.dispatchEvent(new CustomEvent('formularly:chem-inserted', { detail: payload, bubbles: true }));
  }

  function loadInput(text, { mode = null, autorun = true } = {}) {
    const input = String(text ?? '').trim();
    if (!input) throw new Error('Enter a formula or reaction first.');
    const kind = mode || detectChemKind(input);
    if (kind === 'reaction') {
      setTab('reaction');
      setField('reaction', input);
      if (autorun) runAction('predict');
      return { kind, input };
    }
    if (kind === 'orbital' || kind === 'smiles' || kind === 'structure') {
      setTab('structure');
      setField('structure-input', input);
      if (autorun) runAction(kind === 'smiles' ? 'structure-smiles' : kind);
      return { kind, input };
    }
    // Formula: respect the active formula-focused section, otherwise use molar mass.
    if (state.activeTab === 'oxidation') {
      setField('ox-formula', input);
      if (autorun) runAction('oxidation');
    } else if (state.activeTab === 'electrochemistry') {
      setField('cell-notation', input);
      if (autorun) runAction('electrochemistry');
    } else {
      setTab('molar-mass');
      setField('mm-formula', input);
      if (autorun) runAction('molar-mass');
    }
    return { kind, input };
  }

  function loadFromEditor({ autorun = true } = {}) {
    try {
      const extracted = extractEditorChemistry(options.editor);
      loadInput(extracted.input, { mode: extracted.kind, autorun });
      setStatus(`Loaded from editor: ${extracted.kind}`);
      return extracted;
    } catch (err) {
      showError(err);
      return null;
    }
  }

  function runAction(action) {
    try {
      switch (action) {
        case 'from-editor':
          loadFromEditor();
          return;
        case 'predict': {
          const input = getField('reaction');
          if (!input) throw new Error('Enter a reaction or a set of reactants first.');
          showResult(reactionPayload(predictProducts(input)));
          return;
        }
        case 'balance': {
          const input = getField('reaction');
          if (!input) throw new Error('Enter a reaction or reactants first.');
          const balanced = balanceReactionOrPredict(input);
          if (balanced.noReaction) {
            showResult(reactionPayload(balanced));
            return;
          }
          const type = balanced.reactionType || classifyReaction(balanced.reactants, balanced.products);
          const explanation = balanced.predictedProducts
            ? `Products predicted from the reactants and the equation balanced (${type}). ${balanced.explanation || ''}`.trim()
            : (balanced.explanation || `The equation is balanced and verified (${type}).`);
          showResult(reactionPayload({
            ...balanced,
            reactionType: type,
            confidence: balanced.confidence || 'high',
            explanation,
            notes: Array.isArray(balanced.notes) && balanced.notes.length ? balanced.notes : ['Atom and charge totals are conserved.'],
          }));
          return;
        }
        case 'net-ionic': {
          const input = getField('reaction');
          if (!input) throw new Error('Enter a reaction first.');
          const split = splitReactionInput(input);
          let molecular;
          if (split.hasArrow && split.rightText.trim()) molecular = balanceReaction(input);
          else molecular = predictProducts(input);
          if (molecular.noReaction) {
            showResult(reactionPayload(molecular));
            return;
          }
          const net = netIonicEquation(molecular);
          if (!net.ok) {
            showResult({
              kind: 'chemistry', title: 'Net ionic equation', status: 'No net reaction', value: 'No net ionic reaction',
              text: net.message || 'No net ionic reaction', latex: '', noInsert: true, chips: ['All ions are spectators'], explanation: net.message || '',
              notes: [], steps: [], extras: [],
            });
            return;
          }
          const noIons = net.ionic === false;
          showResult({
            kind: 'chemistry',
            title: 'Net ionic equation',
            status: noIons ? 'No ions' : 'Ions cancelled',
            value: net.display || net.equation,
            ast: netIonicAst(net),
            latex: net.latex,
            text: net.text || net.equation,
            names: netIonicNameEntries(net),
            chips: noIons
              ? ['No soluble strong electrolyte', `Molecular: ${reactionDisplayText(molecular) || molecular.equation}`]
              : ['Spectator ions cancelled', `Molecular: ${reactionDisplayText(molecular) || molecular.equation}`],
            explanation: noIons
              ? 'No soluble strong electrolyte is present; solids, gases and water stay molecular, so the balanced molecular equation is already the net equation.'
              : (net.alreadyIonic
                ? 'The equation is already written as ions; identical spectator ions are cancelled.'
                : 'Soluble strong electrolytes are written as ions and spectator ions are cancelled.'),
            notes: [],
            steps: net.steps || [],
            extras: [{ label: 'Molecular equation', ast: reactionAst(molecular), latex: molecular.latex, text: reactionDisplayText(molecular) || molecular.equation, names: reactionNameEntries(molecular), chips: ['Molecular'] }],
          });
          return;
        }
        case 'molar-mass':
        case 'percent-composition': {
          const input = getField('mm-formula');
          if (!input) throw new Error('Enter a formula first.');
          const mm = percentComposition(input);
          showResult(molarMassPayload(mm, action === 'percent-composition'));
          return;
        }
        case 'empirical-formula': {
          const raw = getField('empirical-input');
          if (!raw) throw new Error('Enter element percentages, for example C:40.0, H:6.7, O:53.3.');
          const values = {};
          raw.split(/[,;\n]+/).forEach(part => {
            const m = part.trim().match(/^([A-Z][a-z]?)\s*(?::|=|\s)\s*([0-9]*\.?[0-9]+)/);
            if (m) values[m[1]] = Number(m[2]);
          });
          if (!Object.keys(values).length) throw new Error('Use element:percent pairs separated by commas.');
          const result = empiricalFormula(values);
          showResult({
            kind: 'chemistry',
            title: 'Empirical formula',
            status: 'Calculated',
            value: result.displayFormula,
            ast: A.createMath([A.template('chem-formula', [speciesAstNodes(parseSpecies(result.formula))], { source: result.formula })]),
            latex: `\\ce{${result.formula}}`,
            text: `Empirical formula: ${result.formula}`,
            chips: Object.entries(result.counts).map(([el, n]) => `${el}${n > 1 ? n : ''}`),
            explanation: `The simplest whole-number ratio is ${result.formula}.`,
            notes: result.steps || [],
            steps: [],
            extras: [],
          });
          return;
        }
        case 'stoichiometry': {
          const equation = getField('stoich-equation');
          if (!equation) throw new Error('Enter a balanced equation or reaction.');
          const amounts = [];
          for (const n of [1, 2]) {
            const species = getField(`stoich-species-${n}`);
            const amount = getField(`stoich-amount-${n}`);
            if (species && amount !== '') amounts.push({ species, amount, unit: getField(`stoich-unit-${n}`) || 'g' });
          }
          if (!amounts.length) throw new Error('Enter at least one reactant amount.');
          const target = getField('stoich-target');
          const yieldPercent = getField('stoich-yield');
          const result = stoichiometry({ equation, amounts, target: target || null, yieldPercent: yieldPercent === '' ? null : yieldPercent });
          showResult(stoichiometryPayload(result));
          return;
        }
        case 'dilution': {
          const c1 = getField('sol-c1');
          const v1 = getField('sol-v1');
          const c2 = getField('sol-c2');
          const v2 = getField('sol-v2');
          const result = dilution({
            c1: c1 === '' ? '' : Number(c1), v1: v1 === '' ? '' : Number(v1),
            c2: c2 === '' ? '' : Number(c2), v2: v2 === '' ? '' : Number(v2), units: 'mL',
          });
          showResult(dilutionPayload(result));
          return;
        }
        case 'ph': {
          const type = getField('ph-type') || 'strong-acid';
          const concentration = getField('ph-conc');
          const result = ph({
            type, concentration: concentration === '' ? undefined : Number(concentration),
            ka: getField('ph-ka') || null, kb: getField('ph-kb') || null,
            pKa: getField('ph-pka') || null, acid: getField('ph-acid') || null, base: getField('ph-base') || null,
          });
          showResult(phPayload(result));
          return;
        }
        case 'gas': {
          const result = gasLaw({
            unknown: getField('gas-unknown') || null,
            P: getField('gas-p') === '' ? null : Number(getField('gas-p')),
            V: getField('gas-v') === '' ? null : Number(getField('gas-v')),
            n: getField('gas-n') === '' ? null : Number(getField('gas-n')),
            T: getField('gas-t') === '' ? null : Number(getField('gas-t')),
          });
          showResult(gasPayload(result));
          return;
        }
        case 'oxidation': {
          const formula = getField('ox-formula');
          if (!formula) throw new Error('Enter a formula or ion first.');
          const target = getField('ox-target') || null;
          showResult(oxidationPayload(oxidationStates(formula, target)));
          return;
        }
        case 'electrochemistry': {
          const cell = getField('cell-notation');
          if (!cell) throw new Error('Enter a cell notation first.');
          const result = electrochemistry({
            cell, Q: getField('cell-q') || null, n: getField('cell-n') || null,
          });
          showResult(electrochemistryPayload(result));
          return;
        }
        case 'parse':
        case 'orbital':
        case 'lewis':
        case 'structure-smiles': {
          const input = getField('structure-input');
          if (!input) throw new Error('Enter a formula, configuration or SMILES string first.');
          showResult(structurePayload(action, input));
          return;
        }
        case 'insert': {
          const payload = state.lastPayload;
          if (!payload) throw new Error('Run a calculation first.');
          insertPayload(payload);
          return;
        }
        case 'copy-latex':
        case 'copy-text': {
          const payload = state.lastPayload;
          if (!payload) throw new Error('Run a calculation first.');
          const isLatex = action === 'copy-latex';
          copyValue(isLatex ? payload.latex : payload.text, isLatex ? 'LaTeX copied' : 'Text copied').catch(err => showError(err));
          return;
        }
        default:
          throw new Error(`Unknown chemistry action "${action}".`);
      }
    } catch (err) {
      showError(err);
    }
  }

  // Event wiring uses a single delegated listener for buttons and examples.
  root.addEventListener('click', event => {
    const tabBtn = event.target.closest('[data-chem-tab]');
    if (tabBtn && root.contains(tabBtn)) { setTab(tabBtn.dataset.chemTab); return; }
    const exampleBtn = event.target.closest('[data-chem-example]');
    if (exampleBtn && root.contains(exampleBtn)) {
      const panel = exampleBtn.closest('[data-chem-panel]');
      const tab = panel?.dataset.chemPanel || state.activeTab;
      const ex = (EXAMPLES[tab] || [])[Number(exampleBtn.dataset.chemExample)];
      if (!ex) return;
      setTab(tab);
      for (const [name, value] of Object.entries(ex.fields || {})) setField(name, value);
      runAction(ex.action);
      return;
    }
    const actionBtn = event.target.closest('[data-chem-calc-action]');
    if (actionBtn && root.contains(actionBtn)) {
      const action = actionBtn.dataset.chemCalcAction;
      if (action === 'insert-extra' || action === 'copy-extra-latex' || action === 'copy-extra-text') {
        const extraIndex = Number(actionBtn.dataset.extraIndex);
        // Pass the extra index through a small dispatch shim.
        runActionWithArg(action, extraIndex);
      } else {
        runAction(action);
      }
    }
  }, { signal });

  function runActionWithArg(action, extraIndex) {
    if (action === 'insert-extra') {
      try {
        const payload = state.lastPayload;
        if (!payload) throw new Error('Run a calculation first.');
        insertPayload(payload.extras?.[extraIndex]);
      } catch (err) { showError(err); }
    } else if (action === 'copy-extra-latex' || action === 'copy-extra-text') {
      try {
        const payload = state.lastPayload;
        if (!payload) throw new Error('Run a calculation first.');
        const target = payload.extras?.[extraIndex];
        if (!target) throw new Error('No result is available to copy.');
        const isLatex = action.includes('latex');
        copyValue(isLatex ? target.latex : target.text, isLatex ? 'LaTeX copied' : 'Text copied').catch(err => showError(err));
      } catch (err) { showError(err); }
    }
  }

  // Keyboard navigation for the tablist.
  root.addEventListener('keydown', event => {
    const tab = event.target.closest?.('[data-chem-tab]');
    if (!tab || !root.contains(tab)) return;
    const current = TABS.findIndex(t => t.id === tab.dataset.chemTab);
    if (current === -1) return;
    let next = current;
    if (event.key === 'ArrowRight') next = (current + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (current - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    else return;
    event.preventDefault();
    const target = TABS[next];
    setTab(target.id);
    const nextBtn = root.querySelector(`[data-chem-tab="${target.id}"]`);
    nextBtn?.focus();
  }, { signal });

  root.addEventListener('change', event => {
    if (event.target.matches?.('[data-field="ph-type"]')) updatePhFields();
  }, { signal });

  // Public controller API for the app shell and editor integration.
  const controller = {
    root,
    setTab,
    setInput(text, opts) { try { return loadInput(text, opts); } catch (err) { showError(err); return null; } },
    loadFromEditor,
    run(action) { runAction(action); },
    insert(payload = state.lastPayload) { try { insertPayload(payload); } catch (err) { showError(err); } },
    getLastResult() { return state.lastPayload; },
    getState() { return { ...state }; },
    setStatus,
    destroy() { abort.abort(); root.innerHTML = ''; delete root.chemCalculator; },
  };
  root.chemCalculator = controller;
  updatePhFields();
  return controller;
}

export const initChemistryCalculator = mountChemistryCalculator;
export default { mountChemistryCalculator, initChemistryCalculator, extractEditorChemistry, detectChemKind };
