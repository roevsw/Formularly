// Generated from data/thermo.json by scripts/build_data_modules.py.
// Standard thermodynamic and electrochemical data for Formularly.
// Sources: NIST-JANAF Thermochemical Tables (4th ed., 1998) via the NIST
// Chemistry WebBook (SRD 69) and the CRC Handbook of Chemistry and Physics
// (97th ed., 2016-2017).  See data/thermo.json meta.sources for citations.
const THERMO_DATA = {
  "meta": {
    "version": "1.0.0",
    "title": "Formularly standard thermodynamic and electrochemical data",
    "conditions": "298.15 K and 1 bar standard state; aqueous species at unit activity (1 mol/L ideal standard state, H+(aq) defined as zero)",
    "units": {
      "dHf": "kJ/mol",
      "dGf": "kJ/mol",
      "S": "J/(mol*K)",
      "E0_V": "V",
      "cp_J_per_g_K": "J/(g*K)"
    },
    "sources": [
      {
        "id": "nist-janaf",
        "citation": "Chase, M.W., Jr., NIST-JANAF Thermochemical Tables, Fourth Edition, J. Phys. Chem. Ref. Data, Monograph 9, 1998, 1-1951; values distributed through the NIST Chemistry WebBook, NIST Standard Reference Database Number 69 (doi:10.18434/T4D303).",
        "licence": "U.S. Government work; public domain in the United States, redistribution permitted."
      },
      {
        "id": "crc",
        "citation": "CRC Handbook of Chemistry and Physics, 97th ed., W.M. Haynes (ed.), CRC Press, 2016-2017: standard thermodynamic properties of substances and aqueous ions, standard reduction potentials, specific heat capacities.",
        "licence": "Compilation of numerical facts from the primary literature; values may be redistributed under the MIT licence."
      }
    ],
    "notes": [
      "Values are rounded to the precision of the cited tables; sources differ in the last digit, so calculated reaction quantities are reported to 0.1 kJ/mol and 0.1 J/(mol*K).",
      "Aqueous ion enthalpies, Gibbs energies and entropies use the conventional scale Delta_f H°(H+, aq) = Delta_f G°(H+, aq) = S°(H+, aq) = 0.",
      "Every entry satisfies Delta_f G° = Delta_f H° - T Delta_f S° at 298.15 K within rounding (checked by scripts/validate_thermo_data.py)."
    ]
  },
  "constants": {
    "R_J_per_mol_K": 8.314462618,
    "R_L_atm_per_mol_K": 0.08205736608096,
    "R_L_bar_per_mol_K": 0.0831446261815324,
    "F_C_per_mol": 96485.33212,
    "T_standard_K": 298.15,
    "P_standard_atm": 1.0,
    "P_standard_bar": 1.0,
    "standard_molar_volume_273K_1atm_L": 22.41396954,
    "standard_molar_volume_273K_1bar_L": 22.71095464,
    "water_autoionisation_Kw_298K": 1e-14
  },
  "species": [
    {
      "formula": "H2",
      "state": "g",
      "name": "hydrogen",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 130.68,
      "standard": true
    },
    {
      "formula": "O2",
      "state": "g",
      "name": "oxygen",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 205.15,
      "standard": true
    },
    {
      "formula": "N2",
      "state": "g",
      "name": "nitrogen",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 191.61,
      "standard": true
    },
    {
      "formula": "F2",
      "state": "g",
      "name": "fluorine",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 202.79,
      "standard": true
    },
    {
      "formula": "Cl2",
      "state": "g",
      "name": "chlorine",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 223.08,
      "standard": true
    },
    {
      "formula": "Br2",
      "state": "l",
      "name": "bromine",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 152.23,
      "standard": true
    },
    {
      "formula": "Br2",
      "state": "g",
      "name": "bromine vapour",
      "dHf": 30.91,
      "dGf": 3.11,
      "S": 245.47,
      "standard": false
    },
    {
      "formula": "I2",
      "state": "s",
      "name": "iodine",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 116.14,
      "standard": true
    },
    {
      "formula": "I2",
      "state": "g",
      "name": "iodine vapour",
      "dHf": 62.42,
      "dGf": 19.33,
      "S": 260.69,
      "standard": false
    },
    {
      "formula": "S",
      "state": "s",
      "name": "sulfur",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 31.8,
      "standard": true
    },
    {
      "formula": "C",
      "state": "s",
      "name": "graphite",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 5.74,
      "standard": true
    },
    {
      "formula": "Na",
      "state": "s",
      "name": "sodium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 51.3,
      "standard": true
    },
    {
      "formula": "Mg",
      "state": "s",
      "name": "magnesium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 32.68,
      "standard": true
    },
    {
      "formula": "Al",
      "state": "s",
      "name": "aluminium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 28.3,
      "standard": true
    },
    {
      "formula": "Fe",
      "state": "s",
      "name": "iron",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 27.28,
      "standard": true
    },
    {
      "formula": "Cu",
      "state": "s",
      "name": "copper",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 33.15,
      "standard": true
    },
    {
      "formula": "Zn",
      "state": "s",
      "name": "zinc",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 41.63,
      "standard": true
    },
    {
      "formula": "Ag",
      "state": "s",
      "name": "silver",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 42.55,
      "standard": true
    },
    {
      "formula": "Ca",
      "state": "s",
      "name": "calcium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 41.59,
      "standard": true
    },
    {
      "formula": "K",
      "state": "s",
      "name": "potassium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 64.68,
      "standard": true
    },
    {
      "formula": "Li",
      "state": "s",
      "name": "lithium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 29.12,
      "standard": true
    },
    {
      "formula": "Ba",
      "state": "s",
      "name": "barium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 62.5,
      "standard": true
    },
    {
      "formula": "Mn",
      "state": "s",
      "name": "manganese",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 32.01,
      "standard": true
    },
    {
      "formula": "Cr",
      "state": "s",
      "name": "chromium",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 23.77,
      "standard": true
    },
    {
      "formula": "Ni",
      "state": "s",
      "name": "nickel",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 29.87,
      "standard": true
    },
    {
      "formula": "Pb",
      "state": "s",
      "name": "lead",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 64.8,
      "standard": true
    },
    {
      "formula": "Sn",
      "state": "s",
      "name": "tin",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 51.55,
      "standard": true
    },
    {
      "formula": "Hg",
      "state": "l",
      "name": "mercury",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 76.02,
      "standard": true
    },
    {
      "formula": "Au",
      "state": "s",
      "name": "gold",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 47.4,
      "standard": true
    },
    {
      "formula": "Pt",
      "state": "s",
      "name": "platinum",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 41.63,
      "standard": true
    },
    {
      "formula": "Si",
      "state": "s",
      "name": "silicon",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 18.83,
      "standard": true
    },
    {
      "formula": "P",
      "state": "s",
      "name": "white phosphorus",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 41.09,
      "standard": true
    },
    {
      "formula": "H2O",
      "state": "l",
      "name": "water",
      "dHf": -285.83,
      "dGf": -237.13,
      "S": 69.91,
      "standard": true
    },
    {
      "formula": "H2O",
      "state": "g",
      "name": "steam",
      "dHf": -241.82,
      "dGf": -228.57,
      "S": 188.83,
      "standard": false
    },
    {
      "formula": "H2O2",
      "state": "l",
      "name": "hydrogen peroxide",
      "dHf": -187.78,
      "dGf": -120.35,
      "S": 109.6,
      "standard": true
    },
    {
      "formula": "H2O2",
      "state": "aq",
      "name": "hydrogen peroxide (aq)",
      "dHf": -191.17,
      "dGf": -134.03,
      "S": 143.9,
      "standard": false
    },
    {
      "formula": "CO2",
      "state": "g",
      "name": "carbon dioxide",
      "dHf": -393.51,
      "dGf": -394.36,
      "S": 213.74,
      "standard": true
    },
    {
      "formula": "CO",
      "state": "g",
      "name": "carbon monoxide",
      "dHf": -110.53,
      "dGf": -137.16,
      "S": 197.66,
      "standard": true
    },
    {
      "formula": "CH4",
      "state": "g",
      "name": "methane",
      "dHf": -74.81,
      "dGf": -50.72,
      "S": 186.26,
      "standard": true
    },
    {
      "formula": "C2H6",
      "state": "g",
      "name": "ethane",
      "dHf": -84.68,
      "dGf": -32.82,
      "S": 229.5,
      "standard": true
    },
    {
      "formula": "C2H4",
      "state": "g",
      "name": "ethene",
      "dHf": 52.47,
      "dGf": 68.15,
      "S": 219.56,
      "standard": true
    },
    {
      "formula": "C2H2",
      "state": "g",
      "name": "ethyne",
      "dHf": 226.73,
      "dGf": 209.2,
      "S": 200.94,
      "standard": true
    },
    {
      "formula": "C3H8",
      "state": "g",
      "name": "propane",
      "dHf": -103.85,
      "dGf": -23.49,
      "S": 269.9,
      "standard": true
    },
    {
      "formula": "C4H10",
      "state": "g",
      "name": "butane",
      "dHf": -125.6,
      "dGf": -15.9,
      "S": 309.9,
      "standard": true
    },
    {
      "formula": "C6H6",
      "state": "l",
      "name": "benzene",
      "dHf": 49.0,
      "dGf": 124.5,
      "S": 173.3,
      "standard": true
    },
    {
      "formula": "CH3OH",
      "state": "l",
      "name": "methanol",
      "dHf": -238.4,
      "dGf": -166.2,
      "S": 126.8,
      "standard": true
    },
    {
      "formula": "CH3OH",
      "state": "g",
      "name": "methanol vapour",
      "dHf": -201.0,
      "dGf": -162.3,
      "S": 239.9,
      "standard": false
    },
    {
      "formula": "C2H5OH",
      "state": "l",
      "name": "ethanol",
      "dHf": -277.69,
      "dGf": -174.78,
      "S": 160.7,
      "standard": true
    },
    {
      "formula": "C2H5OH",
      "state": "g",
      "name": "ethanol vapour",
      "dHf": -235.1,
      "dGf": -168.6,
      "S": 282.7,
      "standard": false
    },
    {
      "formula": "CH3COOH",
      "state": "l",
      "name": "acetic acid",
      "dHf": -484.5,
      "dGf": -389.9,
      "S": 159.8,
      "standard": true
    },
    {
      "formula": "CH3COOH",
      "state": "aq",
      "name": "acetic acid (aq)",
      "dHf": -486.01,
      "dGf": -396.46,
      "S": 178.7,
      "standard": false
    },
    {
      "formula": "HCOOH",
      "state": "l",
      "name": "formic acid",
      "dHf": -424.72,
      "dGf": -361.35,
      "S": 129.0,
      "standard": true
    },
    {
      "formula": "C6H12O6",
      "state": "s",
      "name": "glucose",
      "dHf": -1274.5,
      "dGf": -910.4,
      "S": 212.1,
      "standard": true
    },
    {
      "formula": "C12H22O11",
      "state": "s",
      "name": "sucrose",
      "dHf": -2221.2,
      "dGf": -1543.8,
      "S": 360.2,
      "standard": true
    },
    {
      "formula": "NH3",
      "state": "g",
      "name": "ammonia",
      "dHf": -45.94,
      "dGf": -16.45,
      "S": 192.45,
      "standard": true
    },
    {
      "formula": "NH3",
      "state": "aq",
      "name": "ammonia (aq)",
      "dHf": -80.29,
      "dGf": -26.57,
      "S": 111.3,
      "standard": false
    },
    {
      "formula": "NO",
      "state": "g",
      "name": "nitric oxide",
      "dHf": 90.25,
      "dGf": 86.55,
      "S": 210.76,
      "standard": true
    },
    {
      "formula": "NO2",
      "state": "g",
      "name": "nitrogen dioxide",
      "dHf": 33.18,
      "dGf": 51.31,
      "S": 240.06,
      "standard": true
    },
    {
      "formula": "N2O",
      "state": "g",
      "name": "nitrous oxide",
      "dHf": 82.05,
      "dGf": 104.2,
      "S": 219.96,
      "standard": true
    },
    {
      "formula": "N2O4",
      "state": "g",
      "name": "dinitrogen tetroxide",
      "dHf": 9.16,
      "dGf": 97.89,
      "S": 304.29,
      "standard": true
    },
    {
      "formula": "HNO3",
      "state": "l",
      "name": "nitric acid",
      "dHf": -174.1,
      "dGf": -80.7,
      "S": 155.6,
      "standard": true
    },
    {
      "formula": "NH4Cl",
      "state": "s",
      "name": "ammonium chloride",
      "dHf": -314.43,
      "dGf": -202.87,
      "S": 94.6,
      "standard": true
    },
    {
      "formula": "NH4NO3",
      "state": "s",
      "name": "ammonium nitrate",
      "dHf": -365.56,
      "dGf": -183.87,
      "S": 151.08,
      "standard": true
    },
    {
      "formula": "H2SO4",
      "state": "l",
      "name": "sulfuric acid",
      "dHf": -814.0,
      "dGf": -690.0,
      "S": 156.9,
      "standard": true
    },
    {
      "formula": "SO2",
      "state": "g",
      "name": "sulfur dioxide",
      "dHf": -296.83,
      "dGf": -300.19,
      "S": 248.22,
      "standard": true
    },
    {
      "formula": "SO3",
      "state": "g",
      "name": "sulfur trioxide",
      "dHf": -395.72,
      "dGf": -371.06,
      "S": 256.76,
      "standard": true
    },
    {
      "formula": "H2S",
      "state": "g",
      "name": "hydrogen sulfide",
      "dHf": -20.63,
      "dGf": -33.56,
      "S": 205.79,
      "standard": true
    },
    {
      "formula": "FeS2",
      "state": "s",
      "name": "pyrite",
      "dHf": -178.2,
      "dGf": -166.9,
      "S": 52.93,
      "standard": true
    },
    {
      "formula": "HCl",
      "state": "g",
      "name": "hydrogen chloride",
      "dHf": -92.31,
      "dGf": -95.3,
      "S": 186.9,
      "standard": true
    },
    {
      "formula": "HBr",
      "state": "g",
      "name": "hydrogen bromide",
      "dHf": -36.29,
      "dGf": -53.45,
      "S": 198.7,
      "standard": true
    },
    {
      "formula": "HI",
      "state": "g",
      "name": "hydrogen iodide",
      "dHf": 26.48,
      "dGf": 1.7,
      "S": 206.59,
      "standard": true
    },
    {
      "formula": "HF",
      "state": "g",
      "name": "hydrogen fluoride",
      "dHf": -273.3,
      "dGf": -275.4,
      "S": 173.78,
      "standard": true
    },
    {
      "formula": "O3",
      "state": "g",
      "name": "ozone",
      "dHf": 142.7,
      "dGf": 163.2,
      "S": 238.93,
      "standard": true
    },
    {
      "formula": "CaCO3",
      "state": "s",
      "name": "calcium carbonate (calcite)",
      "dHf": -1206.92,
      "dGf": -1128.79,
      "S": 92.9,
      "standard": true
    },
    {
      "formula": "CaO",
      "state": "s",
      "name": "calcium oxide",
      "dHf": -635.09,
      "dGf": -604.03,
      "S": 39.75,
      "standard": true
    },
    {
      "formula": "Ca(OH)2",
      "state": "s",
      "name": "calcium hydroxide",
      "dHf": -986.09,
      "dGf": -898.49,
      "S": 83.4,
      "standard": true
    },
    {
      "formula": "CaCl2",
      "state": "s",
      "name": "calcium chloride",
      "dHf": -795.8,
      "dGf": -748.1,
      "S": 104.62,
      "standard": true
    },
    {
      "formula": "CaSO4",
      "state": "s",
      "name": "calcium sulfate",
      "dHf": -1434.1,
      "dGf": -1322.0,
      "S": 106.7,
      "standard": true
    },
    {
      "formula": "CaSO4·2H2O",
      "state": "s",
      "name": "gypsum",
      "dHf": -2022.6,
      "dGf": -1797.2,
      "S": 194.1,
      "standard": true
    },
    {
      "formula": "MgO",
      "state": "s",
      "name": "magnesium oxide",
      "dHf": -601.24,
      "dGf": -569.3,
      "S": 26.85,
      "standard": true
    },
    {
      "formula": "MgCO3",
      "state": "s",
      "name": "magnesium carbonate",
      "dHf": -1095.8,
      "dGf": -1012.1,
      "S": 65.7,
      "standard": true
    },
    {
      "formula": "MgCl2",
      "state": "s",
      "name": "magnesium chloride",
      "dHf": -641.32,
      "dGf": -591.79,
      "S": 89.62,
      "standard": true
    },
    {
      "formula": "MgSO4",
      "state": "s",
      "name": "magnesium sulfate",
      "dHf": -1285.0,
      "dGf": -1170.75,
      "S": 91.6,
      "standard": true
    },
    {
      "formula": "Al2O3",
      "state": "s",
      "name": "aluminium oxide",
      "dHf": -1675.7,
      "dGf": -1582.3,
      "S": 50.92,
      "standard": true
    },
    {
      "formula": "Fe2O3",
      "state": "s",
      "name": "iron(III) oxide",
      "dHf": -824.2,
      "dGf": -742.2,
      "S": 87.4,
      "standard": true
    },
    {
      "formula": "Fe3O4",
      "state": "s",
      "name": "iron(II,III) oxide",
      "dHf": -1118.4,
      "dGf": -1015.4,
      "S": 146.4,
      "standard": true
    },
    {
      "formula": "FeO",
      "state": "s",
      "name": "iron(II) oxide",
      "dHf": -272.04,
      "dGf": -251.42,
      "S": 60.75,
      "standard": true
    },
    {
      "formula": "FeSO4",
      "state": "s",
      "name": "iron(II) sulfate",
      "dHf": -928.4,
      "dGf": -820.8,
      "S": 107.5,
      "standard": true
    },
    {
      "formula": "CuO",
      "state": "s",
      "name": "copper(II) oxide",
      "dHf": -157.3,
      "dGf": -129.7,
      "S": 42.63,
      "standard": true
    },
    {
      "formula": "Cu2O",
      "state": "s",
      "name": "copper(I) oxide",
      "dHf": -168.6,
      "dGf": -146.0,
      "S": 93.14,
      "standard": true
    },
    {
      "formula": "ZnO",
      "state": "s",
      "name": "zinc oxide",
      "dHf": -350.5,
      "dGf": -320.5,
      "S": 43.65,
      "standard": true
    },
    {
      "formula": "ZnS",
      "state": "s",
      "name": "zinc sulfide",
      "dHf": -206.0,
      "dGf": -201.3,
      "S": 57.7,
      "standard": true
    },
    {
      "formula": "ZnSO4",
      "state": "s",
      "name": "zinc sulfate",
      "dHf": -982.8,
      "dGf": -871.5,
      "S": 110.5,
      "standard": true
    },
    {
      "formula": "AgCl",
      "state": "s",
      "name": "silver chloride",
      "dHf": -127.07,
      "dGf": -109.79,
      "S": 96.2,
      "standard": true
    },
    {
      "formula": "AgBr",
      "state": "s",
      "name": "silver bromide",
      "dHf": -100.37,
      "dGf": -96.9,
      "S": 107.1,
      "standard": true
    },
    {
      "formula": "AgI",
      "state": "s",
      "name": "silver iodide",
      "dHf": -61.84,
      "dGf": -66.19,
      "S": 115.5,
      "standard": true
    },
    {
      "formula": "AgNO3",
      "state": "s",
      "name": "silver nitrate",
      "dHf": -124.39,
      "dGf": -33.47,
      "S": 140.92,
      "standard": true
    },
    {
      "formula": "Ag2O",
      "state": "s",
      "name": "silver oxide",
      "dHf": -31.05,
      "dGf": -11.2,
      "S": 121.3,
      "standard": true
    },
    {
      "formula": "BaSO4",
      "state": "s",
      "name": "barium sulfate",
      "dHf": -1473.2,
      "dGf": -1362.2,
      "S": 132.2,
      "standard": true
    },
    {
      "formula": "BaCl2",
      "state": "s",
      "name": "barium chloride",
      "dHf": -855.0,
      "dGf": -806.7,
      "S": 123.68,
      "standard": true
    },
    {
      "formula": "PbSO4",
      "state": "s",
      "name": "lead(II) sulfate",
      "dHf": -919.94,
      "dGf": -813.0,
      "S": 148.6,
      "standard": true
    },
    {
      "formula": "CuSO4",
      "state": "s",
      "name": "copper(II) sulfate",
      "dHf": -771.36,
      "dGf": -662.2,
      "S": 109.05,
      "standard": true
    },
    {
      "formula": "CuSO4·5H2O",
      "state": "s",
      "name": "copper(II) sulfate pentahydrate",
      "dHf": -2279.7,
      "dGf": -1880.1,
      "S": 300.4,
      "standard": true
    },
    {
      "formula": "KMnO4",
      "state": "s",
      "name": "potassium permanganate",
      "dHf": -837.2,
      "dGf": -737.2,
      "S": 171.7,
      "standard": true
    },
    {
      "formula": "K2Cr2O7",
      "state": "s",
      "name": "potassium dichromate",
      "dHf": -2033.0,
      "dGf": -1853.0,
      "S": 291.2,
      "standard": true
    },
    {
      "formula": "MnO2",
      "state": "s",
      "name": "manganese dioxide",
      "dHf": -520.03,
      "dGf": -465.14,
      "S": 53.05,
      "standard": true
    },
    {
      "formula": "Na2CO3",
      "state": "s",
      "name": "sodium carbonate",
      "dHf": -1130.77,
      "dGf": -1048.1,
      "S": 138.79,
      "standard": true
    },
    {
      "formula": "NaHCO3",
      "state": "s",
      "name": "sodium bicarbonate",
      "dHf": -950.81,
      "dGf": -853.0,
      "S": 102.1,
      "standard": true
    },
    {
      "formula": "NaOH",
      "state": "s",
      "name": "sodium hydroxide",
      "dHf": -425.61,
      "dGf": -379.49,
      "S": 64.46,
      "standard": true
    },
    {
      "formula": "KOH",
      "state": "s",
      "name": "potassium hydroxide",
      "dHf": -424.68,
      "dGf": -378.98,
      "S": 79.3,
      "standard": true
    },
    {
      "formula": "NaCl",
      "state": "s",
      "name": "sodium chloride",
      "dHf": -411.12,
      "dGf": -384.14,
      "S": 72.11,
      "standard": true
    },
    {
      "formula": "KCl",
      "state": "s",
      "name": "potassium chloride",
      "dHf": -436.68,
      "dGf": -408.5,
      "S": 82.6,
      "standard": true
    },
    {
      "formula": "NaNO3",
      "state": "s",
      "name": "sodium nitrate",
      "dHf": -467.85,
      "dGf": -367.0,
      "S": 116.52,
      "standard": true
    },
    {
      "formula": "KNO3",
      "state": "s",
      "name": "potassium nitrate",
      "dHf": -494.63,
      "dGf": -394.9,
      "S": 133.1,
      "standard": true
    },
    {
      "formula": "KClO3",
      "state": "s",
      "name": "potassium chlorate",
      "dHf": -397.7,
      "dGf": -296.3,
      "S": 143.1,
      "standard": true
    },
    {
      "formula": "Na2SO4",
      "state": "s",
      "name": "sodium sulfate",
      "dHf": -1387.08,
      "dGf": -1270.16,
      "S": 149.6,
      "standard": true
    },
    {
      "formula": "K2SO4",
      "state": "s",
      "name": "potassium sulfate",
      "dHf": -1437.79,
      "dGf": -1321.4,
      "S": 175.6,
      "standard": true
    },
    {
      "formula": "Na2O2",
      "state": "s",
      "name": "sodium peroxide",
      "dHf": -510.9,
      "dGf": -447.4,
      "S": 94.85,
      "standard": true
    },
    {
      "formula": "SiO2",
      "state": "s",
      "name": "silicon dioxide (quartz)",
      "dHf": -910.94,
      "dGf": -856.3,
      "S": 41.84,
      "standard": true
    },
    {
      "formula": "H+",
      "state": "aq",
      "name": "proton",
      "dHf": 0.0,
      "dGf": 0.0,
      "S": 0.0,
      "standard": true
    },
    {
      "formula": "OH-",
      "state": "aq",
      "name": "hydroxide",
      "dHf": -230.015,
      "dGf": -157.244,
      "S": -10.75,
      "standard": true
    },
    {
      "formula": "Na+",
      "state": "aq",
      "name": "sodium ion",
      "dHf": -240.12,
      "dGf": -261.905,
      "S": 59.0,
      "standard": true
    },
    {
      "formula": "K+",
      "state": "aq",
      "name": "potassium ion",
      "dHf": -252.38,
      "dGf": -282.5,
      "S": 102.5,
      "standard": true
    },
    {
      "formula": "Li+",
      "state": "aq",
      "name": "lithium ion",
      "dHf": -278.5,
      "dGf": -293.3,
      "S": 13.4,
      "standard": true
    },
    {
      "formula": "Ca2+",
      "state": "aq",
      "name": "calcium ion",
      "dHf": -542.83,
      "dGf": -553.58,
      "S": -53.1,
      "standard": true
    },
    {
      "formula": "Mg2+",
      "state": "aq",
      "name": "magnesium ion",
      "dHf": -466.85,
      "dGf": -454.8,
      "S": -138.1,
      "standard": true
    },
    {
      "formula": "Al3+",
      "state": "aq",
      "name": "aluminium ion",
      "dHf": -531.0,
      "dGf": -485.0,
      "S": -321.7,
      "standard": true
    },
    {
      "formula": "Zn2+",
      "state": "aq",
      "name": "zinc ion",
      "dHf": -153.89,
      "dGf": -147.06,
      "S": -112.1,
      "standard": true
    },
    {
      "formula": "Cu2+",
      "state": "aq",
      "name": "copper(II) ion",
      "dHf": 64.77,
      "dGf": 65.49,
      "S": -99.6,
      "standard": true
    },
    {
      "formula": "Fe2+",
      "state": "aq",
      "name": "iron(II) ion",
      "dHf": -89.1,
      "dGf": -78.9,
      "S": -137.7,
      "standard": true
    },
    {
      "formula": "Fe3+",
      "state": "aq",
      "name": "iron(III) ion",
      "dHf": -48.5,
      "dGf": -4.7,
      "S": -315.9,
      "standard": true
    },
    {
      "formula": "Pb2+",
      "state": "aq",
      "name": "lead(II) ion",
      "dHf": -1.7,
      "dGf": -24.4,
      "S": 10.5,
      "standard": true
    },
    {
      "formula": "Sn2+",
      "state": "aq",
      "name": "tin(II) ion",
      "dHf": -8.79,
      "dGf": -27.31,
      "S": -17.0,
      "standard": true
    },
    {
      "formula": "Ag+",
      "state": "aq",
      "name": "silver ion",
      "dHf": 105.58,
      "dGf": 77.107,
      "S": 72.68,
      "standard": true
    },
    {
      "formula": "Ba2+",
      "state": "aq",
      "name": "barium ion",
      "dHf": -537.64,
      "dGf": -560.77,
      "S": 9.6,
      "standard": true
    },
    {
      "formula": "Cl-",
      "state": "aq",
      "name": "chloride",
      "dHf": -167.159,
      "dGf": -131.228,
      "S": 56.5,
      "standard": true
    },
    {
      "formula": "Br-",
      "state": "aq",
      "name": "bromide",
      "dHf": -121.55,
      "dGf": -103.96,
      "S": 82.4,
      "standard": true
    },
    {
      "formula": "I-",
      "state": "aq",
      "name": "iodide",
      "dHf": -55.19,
      "dGf": -51.57,
      "S": 111.3,
      "standard": true
    },
    {
      "formula": "F-",
      "state": "aq",
      "name": "fluoride",
      "dHf": -332.63,
      "dGf": -278.79,
      "S": -13.8,
      "standard": true
    },
    {
      "formula": "NO3-",
      "state": "aq",
      "name": "nitrate",
      "dHf": -207.36,
      "dGf": -111.25,
      "S": 146.4,
      "standard": true
    },
    {
      "formula": "SO4^2-",
      "state": "aq",
      "name": "sulfate",
      "dHf": -909.27,
      "dGf": -744.53,
      "S": 20.1,
      "standard": true
    },
    {
      "formula": "CO3^2-",
      "state": "aq",
      "name": "carbonate",
      "dHf": -677.14,
      "dGf": -527.81,
      "S": -56.9,
      "standard": true
    },
    {
      "formula": "HCO3-",
      "state": "aq",
      "name": "bicarbonate",
      "dHf": -691.99,
      "dGf": -586.85,
      "S": 91.2,
      "standard": true
    },
    {
      "formula": "CH3COO-",
      "state": "aq",
      "name": "acetate",
      "dHf": -486.01,
      "dGf": -369.31,
      "S": 86.6,
      "standard": true
    },
    {
      "formula": "NH4+",
      "state": "aq",
      "name": "ammonium",
      "dHf": -132.51,
      "dGf": -79.31,
      "S": 113.4,
      "standard": true
    },
    {
      "formula": "Mn2+",
      "state": "aq",
      "name": "manganese(II) ion",
      "dHf": -220.75,
      "dGf": -228.1,
      "S": -73.6,
      "standard": true
    },
    {
      "formula": "MnO4-",
      "state": "aq",
      "name": "permanganate",
      "dHf": -541.4,
      "dGf": -447.2,
      "S": 191.2,
      "standard": true
    },
    {
      "formula": "Cr2O7^2-",
      "state": "aq",
      "name": "dichromate",
      "dHf": -1490.3,
      "dGf": -1301.1,
      "S": 261.9,
      "standard": true
    },
    {
      "formula": "Cr3+",
      "state": "aq",
      "name": "chromium(III) ion",
      "dHf": -252.1,
      "dGf": -215.5,
      "S": -295.0,
      "standard": true
    },
    {
      "formula": "HCl",
      "state": "aq",
      "name": "hydrochloric acid (aq)",
      "dHf": -167.159,
      "dGf": -131.228,
      "S": 56.5,
      "standard": false
    },
    {
      "formula": "HNO3",
      "state": "aq",
      "name": "nitric acid (aq)",
      "dHf": -207.36,
      "dGf": -111.25,
      "S": 146.4,
      "standard": false
    },
    {
      "formula": "H2SO4",
      "state": "aq",
      "name": "sulfuric acid (aq)",
      "dHf": -909.27,
      "dGf": -744.53,
      "S": 20.1,
      "standard": false
    },
    {
      "formula": "NaOH",
      "state": "aq",
      "name": "sodium hydroxide (aq)",
      "dHf": -470.135,
      "dGf": -419.149,
      "S": 48.25,
      "standard": false
    },
    {
      "formula": "NaCl",
      "state": "aq",
      "name": "sodium chloride (aq)",
      "dHf": -407.28,
      "dGf": -393.13,
      "S": 115.5,
      "standard": false
    },
    {
      "formula": "KCl",
      "state": "aq",
      "name": "potassium chloride (aq)",
      "dHf": -419.54,
      "dGf": -413.73,
      "S": 159.0,
      "standard": false
    },
    {
      "formula": "AgNO3",
      "state": "aq",
      "name": "silver nitrate (aq)",
      "dHf": -101.78,
      "dGf": -34.14,
      "S": 219.08,
      "standard": false
    },
    {
      "formula": "CuSO4",
      "state": "aq",
      "name": "copper(II) sulfate (aq)",
      "dHf": -844.5,
      "dGf": -679.04,
      "S": -79.5,
      "standard": false
    },
    {
      "formula": "ZnSO4",
      "state": "aq",
      "name": "zinc sulfate (aq)",
      "dHf": -1063.16,
      "dGf": -891.59,
      "S": -92.0,
      "standard": false
    },
    {
      "formula": "MgSO4",
      "state": "aq",
      "name": "magnesium sulfate (aq)",
      "dHf": -1376.12,
      "dGf": -1199.33,
      "S": -118.0,
      "standard": false
    },
    {
      "formula": "CaCl2",
      "state": "aq",
      "name": "calcium chloride (aq)",
      "dHf": -877.15,
      "dGf": -816.04,
      "S": 59.9,
      "standard": false
    },
    {
      "formula": "KOH",
      "state": "aq",
      "name": "potassium hydroxide (aq)",
      "dHf": -482.4,
      "dGf": -439.74,
      "S": 91.75,
      "standard": false
    }
  ],
  "reductionPotentials": [
    {
      "id": "F2/F-",
      "half_reaction": "F2(g) + 2e- -> 2F-",
      "E0_V": 2.866,
      "n": 2,
      "oxidized": "F2",
      "reduced": "F-",
      "medium": "acidic"
    },
    {
      "id": "H2O2/H2O",
      "half_reaction": "H2O2(aq) + 2H+ + 2e- -> 2H2O(l)",
      "E0_V": 1.776,
      "n": 2,
      "oxidized": "H2O2",
      "reduced": "H2O",
      "medium": "acidic"
    },
    {
      "id": "MnO4-/Mn2+",
      "half_reaction": "MnO4- + 8H+ + 5e- -> Mn2+ + 4H2O(l)",
      "E0_V": 1.507,
      "n": 5,
      "oxidized": "MnO4-",
      "reduced": "Mn2+",
      "medium": "acidic"
    },
    {
      "id": "Cl2/Cl-",
      "half_reaction": "Cl2(g) + 2e- -> 2Cl-",
      "E0_V": 1.35827,
      "n": 2,
      "oxidized": "Cl2",
      "reduced": "Cl-",
      "medium": "acidic"
    },
    {
      "id": "Cr2O7^2-/Cr3+",
      "half_reaction": "Cr2O7^2- + 14H+ + 6e- -> 2Cr3+ + 7H2O(l)",
      "E0_V": 1.33,
      "n": 6,
      "oxidized": "Cr2O7^2-",
      "reduced": "Cr3+",
      "medium": "acidic"
    },
    {
      "id": "O2/H2O",
      "half_reaction": "O2(g) + 4H+ + 4e- -> 2H2O(l)",
      "E0_V": 1.229,
      "n": 4,
      "oxidized": "O2",
      "reduced": "H2O",
      "medium": "acidic"
    },
    {
      "id": "Br2/Br-",
      "half_reaction": "Br2(l) + 2e- -> 2Br-",
      "E0_V": 1.066,
      "n": 2,
      "oxidized": "Br2",
      "reduced": "Br-",
      "medium": "acidic"
    },
    {
      "id": "NO3-/NO",
      "half_reaction": "NO3- + 4H+ + 3e- -> NO(g) + 2H2O(l)",
      "E0_V": 0.957,
      "n": 3,
      "oxidized": "NO3-",
      "reduced": "NO",
      "medium": "acidic"
    },
    {
      "id": "Ag+/Ag",
      "half_reaction": "Ag+ + e- -> Ag(s)",
      "E0_V": 0.7996,
      "n": 1,
      "oxidized": "Ag+",
      "reduced": "Ag",
      "medium": "acidic"
    },
    {
      "id": "Fe3+/Fe2+",
      "half_reaction": "Fe3+ + e- -> Fe2+",
      "E0_V": 0.771,
      "n": 1,
      "oxidized": "Fe3+",
      "reduced": "Fe2+",
      "medium": "acidic"
    },
    {
      "id": "I2/I-",
      "half_reaction": "I2(s) + 2e- -> 2I-",
      "E0_V": 0.5355,
      "n": 2,
      "oxidized": "I2",
      "reduced": "I-",
      "medium": "acidic"
    },
    {
      "id": "O2/OH-",
      "half_reaction": "O2(g) + 2H2O(l) + 4e- -> 4OH-",
      "E0_V": 0.401,
      "n": 4,
      "oxidized": "O2",
      "reduced": "OH-",
      "medium": "basic"
    },
    {
      "id": "Cu2+/Cu",
      "half_reaction": "Cu2+ + 2e- -> Cu(s)",
      "E0_V": 0.3419,
      "n": 2,
      "oxidized": "Cu2+",
      "reduced": "Cu",
      "medium": "acidic"
    },
    {
      "id": "Hg2Cl2/Hg",
      "half_reaction": "Hg2Cl2(s) + 2e- -> 2Hg(l) + 2Cl-",
      "E0_V": 0.26808,
      "n": 2,
      "oxidized": "Hg2Cl2",
      "reduced": "Hg",
      "medium": "acidic"
    },
    {
      "id": "AgCl/Ag",
      "half_reaction": "AgCl(s) + e- -> Ag(s) + Cl-",
      "E0_V": 0.22233,
      "n": 1,
      "oxidized": "AgCl",
      "reduced": "Ag",
      "medium": "acidic"
    },
    {
      "id": "SO4^2-/SO2",
      "half_reaction": "SO4^2- + 4H+ + 2e- -> SO2(g) + 2H2O(l)",
      "E0_V": 0.17,
      "n": 2,
      "oxidized": "SO4^2-",
      "reduced": "SO2",
      "medium": "acidic"
    },
    {
      "id": "Sn4+/Sn2+",
      "half_reaction": "Sn4+ + 2e- -> Sn2+",
      "E0_V": 0.154,
      "n": 2,
      "oxidized": "Sn4+",
      "reduced": "Sn2+",
      "medium": "acidic"
    },
    {
      "id": "Cu2+/Cu+",
      "half_reaction": "Cu2+ + e- -> Cu+",
      "E0_V": 0.153,
      "n": 1,
      "oxidized": "Cu2+",
      "reduced": "Cu+",
      "medium": "acidic"
    },
    {
      "id": "H+/H2",
      "half_reaction": "2H+ + 2e- -> H2(g)",
      "E0_V": 0.0,
      "n": 2,
      "oxidized": "H+",
      "reduced": "H2",
      "medium": "acidic"
    },
    {
      "id": "Pb2+/Pb",
      "half_reaction": "Pb2+ + 2e- -> Pb(s)",
      "E0_V": -0.1262,
      "n": 2,
      "oxidized": "Pb2+",
      "reduced": "Pb",
      "medium": "acidic"
    },
    {
      "id": "Sn2+/Sn",
      "half_reaction": "Sn2+ + 2e- -> Sn(s)",
      "E0_V": -0.1375,
      "n": 2,
      "oxidized": "Sn2+",
      "reduced": "Sn",
      "medium": "acidic"
    },
    {
      "id": "Ni2+/Ni",
      "half_reaction": "Ni2+ + 2e- -> Ni(s)",
      "E0_V": -0.257,
      "n": 2,
      "oxidized": "Ni2+",
      "reduced": "Ni",
      "medium": "acidic"
    },
    {
      "id": "Co2+/Co",
      "half_reaction": "Co2+ + 2e- -> Co(s)",
      "E0_V": -0.28,
      "n": 2,
      "oxidized": "Co2+",
      "reduced": "Co",
      "medium": "acidic"
    },
    {
      "id": "Cd2+/Cd",
      "half_reaction": "Cd2+ + 2e- -> Cd(s)",
      "E0_V": -0.403,
      "n": 2,
      "oxidized": "Cd2+",
      "reduced": "Cd",
      "medium": "acidic"
    },
    {
      "id": "Fe2+/Fe",
      "half_reaction": "Fe2+ + 2e- -> Fe(s)",
      "E0_V": -0.447,
      "n": 2,
      "oxidized": "Fe2+",
      "reduced": "Fe",
      "medium": "acidic"
    },
    {
      "id": "Cr3+/Cr",
      "half_reaction": "Cr3+ + 3e- -> Cr(s)",
      "E0_V": -0.744,
      "n": 3,
      "oxidized": "Cr3+",
      "reduced": "Cr",
      "medium": "acidic"
    },
    {
      "id": "Zn2+/Zn",
      "half_reaction": "Zn2+ + 2e- -> Zn(s)",
      "E0_V": -0.7618,
      "n": 2,
      "oxidized": "Zn2+",
      "reduced": "Zn",
      "medium": "acidic"
    },
    {
      "id": "H2O/H2",
      "half_reaction": "2H2O(l) + 2e- -> H2(g) + 2OH-",
      "E0_V": -0.8277,
      "n": 2,
      "oxidized": "H2O",
      "reduced": "H2",
      "medium": "basic"
    },
    {
      "id": "Mn2+/Mn",
      "half_reaction": "Mn2+ + 2e- -> Mn(s)",
      "E0_V": -1.185,
      "n": 2,
      "oxidized": "Mn2+",
      "reduced": "Mn",
      "medium": "acidic"
    },
    {
      "id": "Al3+/Al",
      "half_reaction": "Al3+ + 3e- -> Al(s)",
      "E0_V": -1.662,
      "n": 3,
      "oxidized": "Al3+",
      "reduced": "Al",
      "medium": "acidic"
    },
    {
      "id": "Mg2+/Mg",
      "half_reaction": "Mg2+ + 2e- -> Mg(s)",
      "E0_V": -2.372,
      "n": 2,
      "oxidized": "Mg2+",
      "reduced": "Mg",
      "medium": "acidic"
    },
    {
      "id": "Na+/Na",
      "half_reaction": "Na+ + e- -> Na(s)",
      "E0_V": -2.71,
      "n": 1,
      "oxidized": "Na+",
      "reduced": "Na",
      "medium": "acidic"
    },
    {
      "id": "Ca2+/Ca",
      "half_reaction": "Ca2+ + 2e- -> Ca(s)",
      "E0_V": -2.868,
      "n": 2,
      "oxidized": "Ca2+",
      "reduced": "Ca",
      "medium": "acidic"
    },
    {
      "id": "K+/K",
      "half_reaction": "K+ + e- -> K(s)",
      "E0_V": -2.931,
      "n": 1,
      "oxidized": "K+",
      "reduced": "K",
      "medium": "acidic"
    },
    {
      "id": "Li+/Li",
      "half_reaction": "Li+ + e- -> Li(s)",
      "E0_V": -3.04,
      "n": 1,
      "oxidized": "Li+",
      "reduced": "Li",
      "medium": "acidic"
    },
    {
      "id": "Au3+/Au",
      "half_reaction": "Au3+ + 3e- -> Au(s)",
      "E0_V": 1.498,
      "n": 3,
      "oxidized": "Au3+",
      "reduced": "Au",
      "medium": "acidic"
    },
    {
      "id": "MnO2/Mn2+",
      "half_reaction": "MnO2(s) + 4H+ + 2e- -> Mn2+ + 2H2O(l)",
      "E0_V": 1.224,
      "n": 2,
      "oxidized": "MnO2",
      "reduced": "Mn2+",
      "medium": "acidic"
    }
  ],
  "specificHeats": [
    {
      "substance": "water",
      "formula": "H2O",
      "state": "l",
      "cp_J_per_g_K": 4.184,
      "note": "liquid water at 25 C"
    },
    {
      "substance": "ice",
      "formula": "H2O",
      "state": "s",
      "cp_J_per_g_K": 2.09,
      "note": "ice near 0 C"
    },
    {
      "substance": "steam",
      "formula": "H2O",
      "state": "g",
      "cp_J_per_g_K": 2.01,
      "note": "water vapour near 100 C"
    },
    {
      "substance": "ethanol",
      "formula": "C2H5OH",
      "state": "l",
      "cp_J_per_g_K": 2.44,
      "note": "liquid ethanol"
    },
    {
      "substance": "benzene",
      "formula": "C6H6",
      "state": "l",
      "cp_J_per_g_K": 1.74,
      "note": "liquid benzene"
    },
    {
      "substance": "aluminium",
      "formula": "Al",
      "state": "s",
      "cp_J_per_g_K": 0.897,
      "note": "solid aluminium"
    },
    {
      "substance": "iron",
      "formula": "Fe",
      "state": "s",
      "cp_J_per_g_K": 0.449,
      "note": "solid iron"
    },
    {
      "substance": "copper",
      "formula": "Cu",
      "state": "s",
      "cp_J_per_g_K": 0.385,
      "note": "solid copper"
    },
    {
      "substance": "silver",
      "formula": "Ag",
      "state": "s",
      "cp_J_per_g_K": 0.235,
      "note": "solid silver"
    },
    {
      "substance": "lead",
      "formula": "Pb",
      "state": "s",
      "cp_J_per_g_K": 0.129,
      "note": "solid lead"
    },
    {
      "substance": "glass",
      "formula": null,
      "state": "s",
      "cp_J_per_g_K": 0.84,
      "note": "typical soda-lime glass"
    },
    {
      "substance": "sand",
      "formula": "SiO2",
      "state": "s",
      "cp_J_per_g_K": 0.835,
      "note": "quartz sand"
    },
    {
      "substance": "air",
      "formula": null,
      "state": "g",
      "cp_J_per_g_K": 1.005,
      "note": "dry air at constant pressure"
    },
    {
      "substance": "oxygen",
      "formula": "O2",
      "state": "g",
      "cp_J_per_g_K": 0.918,
      "note": "oxygen gas at constant pressure"
    },
    {
      "substance": "nitrogen",
      "formula": "N2",
      "state": "g",
      "cp_J_per_g_K": 1.04,
      "note": "nitrogen gas at constant pressure"
    },
    {
      "substance": "carbon dioxide",
      "formula": "CO2",
      "state": "g",
      "cp_J_per_g_K": 0.844,
      "note": "carbon dioxide gas at constant pressure"
    },
    {
      "substance": "hydrogen",
      "formula": "H2",
      "state": "g",
      "cp_J_per_g_K": 14.304,
      "note": "hydrogen gas at constant pressure"
    }
  ]
};

export default THERMO_DATA;
