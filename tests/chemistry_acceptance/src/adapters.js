/**
 * Production module adapters for the JavaScript conformance cases.
 *
 * The adapters look for the application modules under the repository root and
 * normalise their return values into the shapes documented in README.md. A
 * capability that is not exported yet is reported as "pending" (never as a
 * pass). Edit the candidate names below if the integrated engine uses other
 * export names.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { finalizeCase } from './harness.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));

export function findRepoRoot(start = HERE) {
  if (process.env.FORMULARLY_ROOT) return path.resolve(process.env.FORMULARLY_ROOT);
  let dir = start;
  for (let i = 0; i < 10; i++) {
    if (fs.existsSync(path.join(dir, 'app', 'js', 'core', 'chemistry.js'))) return dir;
    const parent = path.dirname(dir);
    if (parent === dir) break;
    dir = parent;
  }
  return null;
}

const ENGINE_CANDIDATES = [
  'app/js/core/chemistry-engine.js',
  'app/js/core/chemistry_calc.js',
  'app/js/core/chemistry-calc.js',
  'app/js/core/chem-engine.js',
  'app/js/core/chemcalc.js',
  'app/js/core/chemistry-calc-core.js',
  'app/js/core/chem_molar_mass.js',
  'app/js/core/chem_solutions.js',
  'app/js/core/gaslaws.js',
];

let cachePromise = null;

async function loadAll() {
  const root = findRepoRoot();
  const modules = new Map();
  const errors = [];
  if (!root) return { root: null, modules, errors };
  const corePaths = [
    'app/js/core/chemistry.js',
    'app/js/core/latex.js',
    'app/js/core/ast.js',
    'app/js/core/omml.js',
    'app/js/core/layout.js',
    'app/js/core/metrics.js',
  ];
  const envList = (process.env.FORMULARLY_CHEM_JS || '').split(',').map(s => s.trim()).filter(Boolean);
  for (const rel of [...envList, ...corePaths, ...ENGINE_CANDIDATES]) {
    const abs = path.isAbsolute(rel) ? rel : path.join(root, rel);
    if (modules.has(abs)) continue;
    if (!fs.existsSync(abs)) continue;
    try {
      const ns = await import(pathToFileURL(abs).href);
      modules.set(abs, ns);
    } catch (err) {
      errors.push(`${rel}: ${err && err.message ? err.message : String(err)}`);
      modules.set(abs, { __importError: err.message, __path: abs });
    }
  }
  return { root, modules, errors };
}

function loadAllCached() {
  if (!cachePromise) cachePromise = loadAll();
  return cachePromise;
}

function collectExportObjects(ns) {
  const objs = [];
  if (!ns || typeof ns !== 'object') return objs;
  objs.push(ns);
  if (ns.default && typeof ns.default === 'object') objs.push(ns.default);
  for (const key of ['chemistry', 'Chemistry', 'engine', 'Engine', 'calc', 'calculator']) {
    if (ns[key] && typeof ns[key] === 'object') objs.push(ns[key]);
  }
  return objs;
}

function resolveExport(loaded, names) {
  for (const [modPath, ns] of loaded.modules.entries()) {
    for (const obj of collectExportObjects(ns)) {
      for (const name of names) {
        if (typeof obj[name] === 'function') return { fn: obj[name], name, obj, path: modPath };
      }
    }
  }
  return null;
}

function resolveFromModule(loaded, suffix, names) {
  for (const [modPath, ns] of loaded.modules.entries()) {
    if (!modPath.endsWith(suffix)) continue;
    for (const obj of collectExportObjects(ns)) {
      for (const name of names) {
        if (typeof obj[name] === 'function') return { fn: obj[name], name, obj, path: modPath };
      }
    }
  }
  return null;
}

function solverFailure(res) {
  if (res && typeof res === 'object' && res.ok === false) {
    const e = res.error;
    return { status: 'fail', reason: (e && (e.message || e.code)) || 'solver returned ok:false' };
  }
  return null;
}

function resolveModule(loaded, relPath) {
  const root = loaded.root;
  if (!root) return null;
  const abs = path.join(root, relPath);
  return loaded.modules.get(abs) || null;
}

const pending = reason => ({ status: 'pending', reason });

function ok(value) { return { status: 'ok', value }; }

function extractFormula(res) {
  if (typeof res === 'string') return res;
  if (res && typeof res === 'object') {
    for (const key of ['formula', 'empiricalFormula', 'molecularFormula', 'hydrateFormula', 'result']) {
      if (typeof res[key] === 'string') return res[key];
    }
  }
  return null;
}

function extractEquation(res) {
  if (typeof res === 'string') return res;
  if (res && typeof res === 'object') {
    for (const key of ['equation', 'balanced', 'balancedEquation', 'result']) {
      if (typeof res[key] === 'string') return res[key];
    }
  }
  return null;
}

async function callWithFallbacks(fn, positional, objectArg) {
  try {
    const r = fn(objectArg);
    if (r !== undefined && r !== null) return await r;
  } catch (err) {
    // Fall through to positional arguments.
    try {
      const r = fn(...positional);
      if (r !== undefined && r !== null) return await r;
    } catch (err2) {
      throw err2;
    }
  }
  return await fn(...positional);
}

const ADAPTERS = {
  async parseFormula(input, loaded) {
    const hit = resolveExport(loaded, ['parseFormula', 'parseChemFormula', 'parse_formula', 'parseChemFormulaClean']);
    if (!hit) return pending('parseFormula export not found');
    const res = await hit.fn(input.formula);
    if (!res || typeof res !== 'object') return { status: 'fail', reason: 'parser returned no object' };
    return ok({ elements: res.elements, charge: res.charge });
  },

  async balanceEquation(input, loaded) {
    const hit = resolveExport(loaded, ['balanceEquation', 'balanceChemicalEquation', 'balance_equation']);
    if (!hit) return pending('balanceEquation export not found');
    const res = await hit.fn(input.equation);
    const eq = extractEquation(res);
    if (!eq) return { status: 'fail', reason: 'balancer returned no equation' };
    return ok({ equation: eq });
  },

  async molarMass(input, loaded) {
    const hit = resolveExport(loaded, ['molarMass', 'molar_mass', 'calculateMolarMass']);
    if (!hit) return pending('molarMass export not found');
    const res = await callWithFallbacks(hit.fn, [input.formula], input.formula);
    if (typeof res === 'number') {
      const fmt = resolveExport(loaded, ['formatMolarMass', 'format_molar_mass', 'molarMassString']);
      if (fmt) {
        try {
          const text = await fmt.fn(input.formula);
          if (typeof text === 'string' && /g\s*\/\s*mol/i.test(text)) {
            return ok({ value: res, formatted: text });
          }
        } catch {
          // keep the numeric result
        }
      }
    }
    return ok(res);
  },

  async percentComposition(input, loaded) {
    const hit = resolveExport(loaded, ['percentComposition', 'percent_composition', 'composition']);
    if (!hit) return pending('percentComposition export not found');
    let res = await hit.fn(input.formula);
    const bad = solverFailure(res);
    if (bad) return bad;
    if (res && typeof res === 'object' && Array.isArray(res.composition)) res = res.composition;
    if (Array.isArray(res)) {
      const elements = {};
      for (const row of res) {
        if (row && row.element != null) elements[row.element] = row.percentValue ?? row.percent ?? row.value;
      }
      res = { elements };
    } else if (res && typeof res === 'object' && !res.elements) {
      res = { elements: res };
    }
    return ok(res);
  },

  async empiricalFormula(input, loaded) {
    const hit = resolveExport(loaded, ['empiricalFormula', 'empirical_formula', 'empirical']);
    if (!hit) return pending('empiricalFormula export not found');
    const res = await hit.fn(input);
    const formula = extractFormula(res);
    return formula ? ok({ formula }) : { status: 'fail', reason: 'no formula returned' };
  },

  async molecularFormula(input, loaded) {
    const hit = resolveExport(loaded, ['molecularFormula', 'molecular_formula']);
    if (!hit) return pending('molecularFormula export not found');
    const res = await callWithFallbacks(hit.fn, [input.empirical, input.molarMass], input);
    const formula = extractFormula(res);
    return formula ? ok({ formula }) : { status: 'fail', reason: 'no formula returned' };
  },

  async hydrateFormula(input, loaded) {
    const hit = resolveExport(loaded, ['hydrateFormula', 'hydrate_formula', 'hydrateFromMassLoss']);
    if (!hit) return pending('hydrateFormula export not found');
    const res = await hit.fn(input);
    const formula = extractFormula(res);
    return formula ? ok({ formula }) : { status: 'fail', reason: 'no formula returned' };
  },

  async predictProducts(input, loaded) {
    const hit = resolveExport(loaded, ['predictProducts', 'predict_products', 'predictReaction', 'predict']);
    if (!hit) return pending('predictProducts export not found');
    let res = await callWithFallbacks(hit.fn, [input.reactants, input], input);
    if (typeof res === 'string') res = { equation: res };
    if (!res || typeof res !== 'object') return { status: 'fail', reason: 'no prediction object' };
    return ok(res);
  },

  async netIonic(input, loaded) {
    const hit = resolveExport(loaded, ['netIonic', 'netIonicEquation', 'net_ionic_equation', 'net_ionic']);
    if (!hit) return pending('netIonic export not found');
    let res = await callWithFallbacks(hit.fn, [input.equation], input);
    if (typeof res === 'string') return ok({ equation: res });
    const eq = extractEquation(res);
    return eq ? ok({ equation: eq }) : { status: 'fail', reason: 'no net ionic equation returned' };
  },

  async oxidationStates(input, loaded) {
    const hit = resolveExport(loaded, ['oxidationStates', 'oxidation_states', 'assignOxidationStates', 'oxidationStateOf']);
    if (!hit) return pending('oxidationStates export not found');
    const res = await callWithFallbacks(hit.fn, [input.formula], input);
    if (Array.isArray(res)) return ok({ states: res });
    if (res && typeof res === 'object' && res.states) return ok({ states: res.states });
    if (res && typeof res === 'object') return ok({ states: res });
    return { status: 'fail', reason: 'unexpected oxidation state result' };
  },

  async stoichiometry(input, loaded) {
    const hit = resolveExport(loaded, ['stoichiometry', 'solveStoichiometry', 'stoichiometryFor']);
    if (!hit) return pending('stoichiometry export not found');
    const res = await callWithFallbacks(hit.fn, [input.equation, input.given], input);
    if (!res || typeof res !== 'object') return { status: 'fail', reason: 'no stoichiometry object' };
    return ok(res);
  },

  async percentYield(input, loaded) {
    const hit = resolveExport(loaded, ['percentYield', 'percent_yield']);
    if (!hit) return pending('percentYield export not found');
    const res = await callWithFallbacks(hit.fn, [input.actual, input.theoretical], input);
    return ok(res);
  },

  async gasLaw(input, loaded) {
    const kind = input.kind || 'ideal';
    const table = {
      ideal: ['idealGas', 'idealGasLaw', 'solveIdealGas', 'gasLaw', 'solveGasLaw'],
      molarVolume: ['molarVolume', 'molarVolumeAtSTP', 'molar_volume'],
      combined: ['combinedGasLaw', 'solveCombinedGasLaw', 'combined_gas_law'],
      density: ['gasDensity', 'gas_density'],
      molarMassFromDensity: ['molarMassFromDensity', 'molar_mass_from_density'],
      graham: ['graham', 'grahamsLaw', 'effusionRatio'],
      dalton: ['dalton', 'daltonLaw', 'daltonsLaw', 'partialPressures', 'daltonPartialPressures'],
      pressure: ['convertPressure', 'pressureToAtm', 'convertPressureToAtm'],
      volume: ['convertVolume', 'volumeToLitre', 'convertVolumeToLitre'],
      temperature: ['convertTemperature', 'temperatureToKelvin', 'convertTemperatureToKelvin'],
    };
    const hit = resolveFromModule(loaded, 'gaslaws.js', table[kind] || [])
      || resolveExport(loaded, table[kind] || []);
    if (!hit) return pending(`gasLaw ${kind} export not found`);
    const isGasLaws = typeof hit.path === 'string' && /gaslaws\.js$/.test(hit.path);
    if (isGasLaws) {
      if (kind === 'ideal') {
        const args = { units: { P: 'atm', V: 'L', n: 'mol', T: 'K' } };
        if (input.P != null) args.P = { value: input.P, unit: 'atm' };
        if (input.V != null) args.V = { value: input.V, unit: 'L' };
        if (input.n != null) args.n = input.n;
        if (input.T != null) args.T = input.T;
        const res = await hit.fn(args);
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ [res.quantity]: res.value });
      }
      if (kind === 'combined') {
        const args = { units: { P1: 'atm', V1: 'L', T1: 'K', P2: 'atm', V2: 'L', T2: 'K' } };
        for (const [key, unit] of [['P1', 'atm'], ['V1', 'L'], ['T1', 'K'], ['P2', 'atm'], ['V2', 'L'], ['T2', 'K']]) {
          const v = input[key];
          if (v != null) args[key] = unit === 'K' ? v : { value: v, unit };
        }
        const res = await hit.fn(args);
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ [res.quantity]: res.value });
      }
      if (kind === 'molarVolume') {
        const res = await hit.fn({ T: input.T, P: { value: input.P, unit: 'atm' }, units: { molarVolume: 'L/mol' } });
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ V: res.value });
      }
      if (kind === 'density') {
        const res = await hit.fn({
          molarMass: { value: input.molarMass, unit: 'g/mol' }, T: input.T,
          P: { value: input.P, unit: 'atm' }, units: { density: 'g/L' },
        });
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ value: res.value });
      }
      if (kind === 'molarMassFromDensity') {
        const res = await hit.fn({
          density: { value: input.density, unit: 'g/L' }, T: input.T,
          P: { value: input.P, unit: 'atm' }, units: { molarMass: 'g/mol' },
        });
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ value: res.value });
      }
      if (kind === 'graham') {
        const res = await hit.fn({ M1: input.M1, M2: input.M2, r2: 1, solveFor: 'r1' });
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ value: res.value });
      }
      if (kind === 'dalton') {
        const gases = Object.entries(input.moleFractions || {}).map(([name, x]) => ({ name, x }));
        const res = await hit.fn({ gases, Ptotal: { value: input.totalPressure, unit: 'atm' } });
        const bad = solverFailure(res);
        if (bad) return bad;
        const conv = resolveExport(loaded, ['convertPressure']);
        const partial = {};
        for (const g of res.gases || []) {
          if (conv) {
            const c = await conv.fn(g.partialPressure, 'Pa', 'atm');
            partial[g.name] = c && typeof c === 'object' ? c.value : c;
          } else {
            partial[g.name] = g.partialPressure / 101325;
          }
        }
        return ok({ partial, totalPressure: input.totalPressure });
      }
      if (kind === 'pressure' || kind === 'volume' || kind === 'temperature') {
        const target = kind === 'pressure' ? 'atm' : kind === 'volume' ? 'L' : 'K';
        const res = await hit.fn(input.value, input.unit, target);
        const bad = solverFailure(res);
        if (bad) return bad;
        return ok({ value: res.value });
      }
      return { status: 'fail', reason: `unknown gasLaw kind ${kind}` };
    }
    const positional = kind === 'ideal'
      ? [input.P, input.V, input.n, input.T]
      : kind === 'molarVolume'
        ? [input.T, input.P]
        : kind === 'combined'
          ? [input.P1, input.V1, input.T1, input.P2, input.V2, input.T2]
          : kind === 'density'
            ? [input.molarMass, input.T, input.P]
            : kind === 'molarMassFromDensity'
              ? [input.density, input.T, input.P]
              : kind === 'graham'
                ? [input.M1, input.M2]
                : kind === 'dalton'
                  ? [input.totalPressure, input.moleFractions]
                  : [input.value, input.unit];
    let res = await callWithFallbacks(hit.fn, positional, input);
    const bad = solverFailure(res);
    if (bad) return bad;
    if (typeof res === 'number') {
      if (kind === 'molarVolume') return ok({ V: res });
      return ok({ value: res });
    }
    return ok(res);
  },

  async solutions(input, loaded) {
    const kind = input.kind;
    const table = {
      dilution: ['dilution', 'dilute', 'solveDilution'],
      molarityFromMass: ['molarityFromMass', 'molarity', 'solveMolarity'],
      molarityFromMassPercent: ['molarityFromMassPercent', 'molarityFromMassPercentDensity'],
      mix: ['mixSolutions', 'mix', 'mix_solutions'],
      molality: ['molality', 'molalityFromMass'],
      massPercent: ['massPercent', 'mass_percent'],
      moleFraction: ['moleFraction', 'mole_fraction'],
      ppm: ['ppm', 'partsPerMillion'],
    };
    const hit = resolveExport(loaded, table[kind] || []);
    if (!hit) return pending(`solutions ${kind} export not found`);
    let arg = { ...input };
    if (kind === 'dilution') {
      arg = {
        C1: input.C1, V1: input.V1, C2: input.C2, V2: input.V2,
        c1: input.C1, v1: input.V1, c2: input.C2, v2: input.V2,
      };
    } else if (kind === 'mix') {
      const sols = (input.solutions || []).map(s => ({
        C: s.C, V: s.V, c: s.C, v: s.V, concentration: s.C, volume: s.V,
      }));
      arg = { ...input, solutions: sols };
    } else if (kind === 'molality') {
      arg = {
        ...input,
        moles: input.massSolute / input.molarMass,
        solventMassKg: input.massSolventKg,
      };
    } else if (kind === 'massPercent' || kind === 'ppm') {
      arg = {
        ...input,
        soluteMass: input.massSolute, solutionMass: input.massSolution,
        soluteMassG: input.massSolute, solutionMassG: input.massSolution,
      };
    } else if (kind === 'molarityFromMass') {
      arg = {
        ...input,
        mass: input.mass, massG: input.mass,
        molarMass: input.molarMass, volumeL: input.volumeL,
      };
    }
    const positional = {
      dilution: [input.C1, input.V1, input.C2, input.V2],
      molarityFromMass: [input.mass, input.molarMass, input.volumeL],
      molarityFromMassPercent: [input.massPercent, input.density, input.molarMass],
      mix: [arg.solutions],
      molality: [input.massSolute, input.molarMass, input.massSolventKg],
      massPercent: [input.massSolute, input.massSolution],
      moleFraction: [input.molesA, input.molesB],
      ppm: [input.massSolute, input.massSolution],
    }[kind] || [];
    let res;
    try {
      res = await hit.fn(arg);
    } catch (err) {
      res = await hit.fn(...positional);
    }
    const bad = solverFailure(res);
    if (bad) return bad;
    if (kind === 'dilution' && res && typeof res === 'object' && res.quantities) {
      const q = res.quantities;
      const get = key => (q[key] && typeof q[key] === 'object') ? q[key].value : q[key];
      return ok({
        C1: get('c1') ?? get('C1'), V1: get('v1') ?? get('V1'),
        C2: get('c2') ?? get('C2'), V2: get('v2') ?? get('V2'),
      });
    }
    if (typeof res === 'number') return ok({ value: res });
    return ok(res);
  },

  async pH(input, loaded) {
    const kind = input.kind;
    const table = {
      strongAcid: ['strongAcidPH', 'strongAcidpH', 'pHStrongAcid', 'phStrongAcid'],
      strongBase: ['strongBasePH', 'strongBasepH', 'pHStrongBase', 'phStrongBase'],
      weakAcid: ['weakAcidPH', 'weakAcidpH', 'pHWeakAcid', 'phWeakAcid'],
      weakBase: ['weakBasePH', 'weakBasepH', 'pHWeakBase', 'phWeakBase'],
      buffer: ['bufferPH', 'bufferpH', 'bufferPh', 'hendersonHasselbalch'],
      titrationStrong: ['titrationStrong', 'strongTitrationPH', 'titrationPH'],
    };
    const hit = resolveExport(loaded, table[kind] || []);
    if (!hit) return pending(`pH ${kind} export not found`);
    const positional = {
      strongAcid: [input.C], strongBase: [input.C],
      weakAcid: [input.C, input.Ka], weakBase: [input.C, input.Kb],
      buffer: [input.acid, input.base, input.pKa],
      titrationStrong: [input.Ca, input.Va, input.Cb, input.Vb],
    }[kind] || [];
    const res = await callWithFallbacks(hit.fn, positional, input);
    if (typeof res === 'number') return ok({ pH: res });
    return ok(res);
  },

  async electrochemistry(input, loaded) {
    const kind = input.kind;
    const table = {
      cell: ['eCell', 'cellPotential', 'standardCellPotential', 'eCellFromPotentials'],
      nernst: ['nernst', 'nernstEquation', 'nernstPotential'],
      faraday: ['faraday', 'faradayLaw', 'electrolysisMass'],
    };
    const hit = resolveExport(loaded, table[kind] || []);
    if (!hit) return pending(`electrochemistry ${kind} export not found`);
    const positional = {
      cell: [input.cathode, input.anode],
      nernst: [input.E0, input.n, input.Q, input.T ?? 298.15],
      faraday: [input.current, input.time, input.electrons, input.molarMass],
    }[kind] || [];
    const res = await callWithFallbacks(hit.fn, positional, input);
    return ok(res);
  },

  async thermochemistry(input, loaded) {
    const kind = input.kind;
    const table = {
      hess: ['hess', 'hessLaw', 'reactionEnthalpy'],
      q: ['qCalorimetry', 'calorimetry', 'heatGain'],
      gibbs: ['gibbs', 'gibbsFreeEnergy', 'deltaG'],
      equilibriumFromGibbs: ['equilibriumFromGibbs', 'kFromGibbs'],
      gibbsFromK: ['gibbsFromK', 'deltaGFromK'],
      cellFromGibbs: ['cellPotentialFromGibbs', 'eFromGibbs'],
    };
    const hit = resolveExport(loaded, table[kind] || []);
    if (!hit) return pending(`thermochemistry ${kind} export not found`);
    const positional = {
      hess: [input.products, input.reactants],
      q: [input.mass, input.c, input.deltaT],
      gibbs: [input.dH, input.dS, input.T],
      equilibriumFromGibbs: [input.dG, input.T],
      gibbsFromK: [input.K, input.T],
      cellFromGibbs: [input.dG, input.n],
    }[kind] || [];
    const res = await callWithFallbacks(hit.fn, positional, input);
    if (typeof res === 'number') return ok({ value: res });
    return ok(res);
  },

  async notation(input, loaded) {
    const kind = input.kind;
    const contractNames = {
      formulaCharge: ['formulaCharge', 'formula_charge'],
      formulaLatex: ['formulaLatex', 'formula_latex'],
      formulaScript: ['formulaScript', 'formula_script'],
      formulaOmml: ['formulaOmml', 'formula_omml'],
      formulaLayout: ['formulaLayout', 'formula_layout'],
    };
    const contractHit = resolveExport(loaded, contractNames[kind] || []);
    if (contractHit) {
      const res = await callWithFallbacks(contractHit.fn, [input.formula], input);
      return ok(res);
    }
    const chem = resolveModule(loaded, 'app/js/core/chemistry.js');
    if (!chem || typeof chem.parseChemFormula !== 'function') return pending('chemistry.js not found');
    if (kind === 'formulaCharge') {
      const parsed = chem.parseChemFormula(input.formula);
      return ok({ charge: parsed.charge });
    }
    const parsed = chem.parseChemFormula(input.formula);
    const row = { type: 'math', version: 1, style: 'inline', children: parsed.nodes };
    if (kind === 'formulaLatex') {
      const latex = resolveModule(loaded, 'app/js/core/latex.js');
      if (!latex || typeof latex.toLatex !== 'function') return pending('latex.js toLatex not found');
      return ok({ latex: latex.toLatex(row) });
    }
    if (kind === 'formulaScript') {
      const ast = resolveModule(loaded, 'app/js/core/ast.js');
      if (!ast || typeof ast.toPlainText !== 'function') return pending('ast.js toPlainText not found');
      const scripts = (parsed.nodes || []).filter(n => n.type === 'template' && n.template === 'scripts');
      const chargeScript = scripts.find(s => {
        const sup = ast.toPlainText({ type: 'row', children: (s.slots && s.slots[2]) || [] });
        return /[0-9]*[+−-]/.test(sup);
      });
      if (!chargeScript) return ok({ sup: null, sub: null });
      const sup = ast.toPlainText({ type: 'row', children: (chargeScript.slots && chargeScript.slots[2]) || [] }).replace(/−/g, '-');
      const sub = ast.toPlainText({ type: 'row', children: (chargeScript.slots && chargeScript.slots[1]) || [] });
      return ok({ sup, sub: sub || null });
    }
    if (kind === 'formulaOmml') {
      const omml = resolveModule(loaded, 'app/js/core/omml.js');
      if (!omml || typeof omml.toOmml !== 'function') return pending('omml.js toOmml not found');
      return ok({ omml: omml.toOmml(row) });
    }
    if (kind === 'formulaLayout') {
      const layout = resolveModule(loaded, 'app/js/core/layout.js');
      const metricsMod = resolveModule(loaded, 'app/js/core/metrics.js');
      if (!layout || typeof layout.layoutMath !== 'function') return pending('layout.js layoutMath not found');
      if (metricsMod && typeof metricsMod.setFontMetrics === 'function' && loaded.root) {
        const metricsPath = path.join(loaded.root, 'app', 'data', 'font-metrics.json');
        if (fs.existsSync(metricsPath)) {
          metricsMod.setFontMetrics(JSON.parse(fs.readFileSync(metricsPath, 'utf8')));
        }
      }
      const lay = layout.layoutMath(row, { size: 16, display: false });
      const ops = (lay.ops || [])
        .filter(o => o.t === 'text')
        .map(o => ({ text: String(o.text), y: Number(o.y) }));
      return ok({ ops });
    }
    return { status: 'fail', reason: `unknown notation kind ${kind}` };
  },
};

export async function runCase(def) {
  const loaded = await loadAllCached();
  if (!loaded.root) {
    return finalizeCase(def, { status: 'pending', reason: 'repository root with app/js/core/chemistry.js not found' }, 'js');
  }
  const adapter = ADAPTERS[def.capability];
  if (!adapter) return finalizeCase(def, { status: 'pending', reason: `no adapter for ${def.capability}` }, 'js');
  let outcome;
  try {
    outcome = await adapter(def.input || {}, loaded);
  } catch (err) {
    outcome = { status: 'fail', reason: err && err.message ? err.message : String(err) };
  }
  if (outcome.status === 'pending' && loaded.errors && loaded.errors.length) {
    outcome = { ...outcome, reason: `${outcome.reason} (module import errors: ${loaded.errors.join('; ')})` };
  }
  return finalizeCase(def, outcome, 'js');
}

export async function runCases(defs) {
  const out = [];
  for (const def of defs) out.push(await runCase(def));
  return out;
}

export function casesForLanguage(cases, lang) {
  return cases.filter(c => !c.languages || c.languages.includes(lang));
}
