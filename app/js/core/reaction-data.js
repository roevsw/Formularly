/**
 * Reaction rules data (generated from data/reaction_rules.json).
 * Do not edit by hand: change the JSON file and run scripts/build_data_modules.py.
 *
 * Sources: IUPAC/CIAAW periodic table (2021) for element names and symbols;
 * NIST Chemistry WebBook and CRC Handbook of Chemistry and Physics (97th ed.,
 * 2016-2017) for the activity series, standard potentials and solubility
 * trends. Data are redistributable under the project's MIT licence.
 */
export const REACTION_DATA = {
  "meta": {
    "name": "Formularly reaction rules data",
    "version": "1.0.0",
    "description": "Reference tables used by the reaction product predictor: element symbols and names, metal and halogen activity series, monatomic and polyatomic ion charges, common acids, solubility rules and ambient states of matter.",
    "sources": [
      {
        "title": "Periodic Table of the Elements (element names and symbols)",
        "publisher": "IUPAC / CIAAW",
        "year": 2021,
        "url": "https://ciaaw.org/periodic-table-of-the-elements.htm"
      },
      {
        "title": "Standard Electrode Potentials in Aqueous Solution",
        "publisher": "NIST Chemistry WebBook; CRC Handbook of Chemistry and Physics, 97th ed.",
        "year": 2016
      },
      {
        "title": "Solubility rules for common ionic compounds",
        "publisher": "CRC Handbook of Chemistry and Physics, 97th ed. (qualitative analysis tables)",
        "year": 2016
      }
    ],
    "licence": "MIT"
  },
  "elements": [
    "H",
    "He",
    "Li",
    "Be",
    "B",
    "C",
    "N",
    "O",
    "F",
    "Ne",
    "Na",
    "Mg",
    "Al",
    "Si",
    "P",
    "S",
    "Cl",
    "Ar",
    "K",
    "Ca",
    "Sc",
    "Ti",
    "V",
    "Cr",
    "Mn",
    "Fe",
    "Co",
    "Ni",
    "Cu",
    "Zn",
    "Ga",
    "Ge",
    "As",
    "Se",
    "Br",
    "Kr",
    "Rb",
    "Sr",
    "Y",
    "Zr",
    "Nb",
    "Mo",
    "Tc",
    "Ru",
    "Rh",
    "Pd",
    "Ag",
    "Cd",
    "In",
    "Sn",
    "Sb",
    "Te",
    "I",
    "Xe",
    "Cs",
    "Ba",
    "La",
    "Ce",
    "Pr",
    "Nd",
    "Pm",
    "Sm",
    "Eu",
    "Gd",
    "Tb",
    "Dy",
    "Ho",
    "Er",
    "Tm",
    "Yb",
    "Lu",
    "Hf",
    "Ta",
    "W",
    "Re",
    "Os",
    "Ir",
    "Pt",
    "Au",
    "Hg",
    "Tl",
    "Pb",
    "Bi",
    "Po",
    "At",
    "Rn",
    "Fr",
    "Ra",
    "Ac",
    "Th",
    "Pa",
    "U",
    "Np",
    "Pu",
    "Am",
    "Cm",
    "Bk",
    "Cf",
    "Es",
    "Fm",
    "Md",
    "No",
    "Lr",
    "Rf",
    "Db",
    "Sg",
    "Bh",
    "Hs",
    "Mt",
    "Ds",
    "Rg",
    "Cn",
    "Nh",
    "Fl",
    "Mc",
    "Lv",
    "Ts",
    "Og"
  ],
  "element_names": {
    "H": "Hydrogen",
    "He": "Helium",
    "Li": "Lithium",
    "Be": "Beryllium",
    "B": "Boron",
    "C": "Carbon",
    "N": "Nitrogen",
    "O": "Oxygen",
    "F": "Fluorine",
    "Ne": "Neon",
    "Na": "Sodium",
    "Mg": "Magnesium",
    "Al": "Aluminum",
    "Si": "Silicon",
    "P": "Phosphorus",
    "S": "Sulfur",
    "Cl": "Chlorine",
    "Ar": "Argon",
    "K": "Potassium",
    "Ca": "Calcium",
    "Sc": "Scandium",
    "Ti": "Titanium",
    "V": "Vanadium",
    "Cr": "Chromium",
    "Mn": "Manganese",
    "Fe": "Iron",
    "Co": "Cobalt",
    "Ni": "Nickel",
    "Cu": "Copper",
    "Zn": "Zinc",
    "Ga": "Gallium",
    "Ge": "Germanium",
    "As": "Arsenic",
    "Se": "Selenium",
    "Br": "Bromine",
    "Kr": "Krypton",
    "Rb": "Rubidium",
    "Sr": "Strontium",
    "Y": "Yttrium",
    "Zr": "Zirconium",
    "Nb": "Niobium",
    "Mo": "Molybdenum",
    "Tc": "Technetium",
    "Ru": "Ruthenium",
    "Rh": "Rhodium",
    "Pd": "Palladium",
    "Ag": "Silver",
    "Cd": "Cadmium",
    "In": "Indium",
    "Sn": "Tin",
    "Sb": "Antimony",
    "Te": "Tellurium",
    "I": "Iodine",
    "Xe": "Xenon",
    "Cs": "Cesium",
    "Ba": "Barium",
    "La": "Lanthanum",
    "Ce": "Cerium",
    "Pr": "Praseodymium",
    "Nd": "Neodymium",
    "Pm": "Promethium",
    "Sm": "Samarium",
    "Eu": "Europium",
    "Gd": "Gadolinium",
    "Tb": "Terbium",
    "Dy": "Dysprosium",
    "Ho": "Holmium",
    "Er": "Erbium",
    "Tm": "Thulium",
    "Yb": "Ytterbium",
    "Lu": "Lutetium",
    "Hf": "Hafnium",
    "Ta": "Tantalum",
    "W": "Tungsten",
    "Re": "Rhenium",
    "Os": "Osmium",
    "Ir": "Iridium",
    "Pt": "Platinum",
    "Au": "Gold",
    "Hg": "Mercury",
    "Tl": "Thallium",
    "Pb": "Lead",
    "Bi": "Bismuth",
    "Po": "Polonium",
    "At": "Astatine",
    "Rn": "Radon",
    "Fr": "Francium",
    "Ra": "Radium",
    "Ac": "Actinium",
    "Th": "Thorium",
    "Pa": "Protactinium",
    "U": "Uranium",
    "Np": "Neptunium",
    "Pu": "Plutonium",
    "Am": "Americium",
    "Cm": "Curium",
    "Bk": "Berkelium",
    "Cf": "Californium",
    "Es": "Einsteinium",
    "Fm": "Fermium",
    "Md": "Mendelevium",
    "No": "Nobelium",
    "Lr": "Lawrencium",
    "Rf": "Rutherfordium",
    "Db": "Dubnium",
    "Sg": "Seaborgium",
    "Bh": "Bohrium",
    "Hs": "Hassium",
    "Mt": "Meitnerium",
    "Ds": "Darmstadtium",
    "Rg": "Roentgenium",
    "Cn": "Copernicium",
    "Nh": "Nihonium",
    "Fl": "Flerovium",
    "Mc": "Moscovium",
    "Lv": "Livermorium",
    "Ts": "Tennessine",
    "Og": "Oganesson"
  },
  "activity_series": {
    "metals": [
      "Li",
      "K",
      "Ba",
      "Sr",
      "Ca",
      "Na",
      "Mg",
      "Al",
      "Mn",
      "Zn",
      "Cr",
      "Fe",
      "Cd",
      "Co",
      "Ni",
      "Sn",
      "Pb",
      "H",
      "Sb",
      "Bi",
      "Cu",
      "Hg",
      "Ag",
      "Pt",
      "Au"
    ],
    "halogens": [
      "F2",
      "Cl2",
      "Br2",
      "I2"
    ]
  },
  "monatomic_cations": {
    "H": [
      1
    ],
    "Li": [
      1
    ],
    "Na": [
      1
    ],
    "K": [
      1
    ],
    "Rb": [
      1
    ],
    "Cs": [
      1
    ],
    "Fr": [
      1
    ],
    "Be": [
      2
    ],
    "Mg": [
      2
    ],
    "Ca": [
      2
    ],
    "Sr": [
      2
    ],
    "Ba": [
      2
    ],
    "Ra": [
      2
    ],
    "Al": [
      3
    ],
    "Ga": [
      3
    ],
    "In": [
      3
    ],
    "Tl": [
      1,
      3
    ],
    "Sc": [
      3
    ],
    "Y": [
      3
    ],
    "La": [
      3
    ],
    "Ce": [
      3,
      4
    ],
    "Ti": [
      3,
      4
    ],
    "Zr": [
      4
    ],
    "Hf": [
      4
    ],
    "V": [
      2,
      3,
      4,
      5
    ],
    "Nb": [
      5
    ],
    "Ta": [
      5
    ],
    "Cr": [
      2,
      3
    ],
    "Mo": [
      6
    ],
    "W": [
      6
    ],
    "Mn": [
      2,
      3,
      4
    ],
    "Tc": [
      7
    ],
    "Re": [
      7
    ],
    "Fe": [
      2,
      3
    ],
    "Ru": [
      3,
      4
    ],
    "Os": [
      4,
      8
    ],
    "Co": [
      2,
      3
    ],
    "Rh": [
      3
    ],
    "Ir": [
      3,
      4
    ],
    "Ni": [
      2,
      3
    ],
    "Pd": [
      2,
      4
    ],
    "Pt": [
      2,
      4
    ],
    "Cu": [
      1,
      2
    ],
    "Ag": [
      1
    ],
    "Au": [
      1,
      3
    ],
    "Zn": [
      2
    ],
    "Cd": [
      2
    ],
    "Hg": [
      1,
      2
    ],
    "Sn": [
      2,
      4
    ],
    "Pb": [
      2,
      4
    ],
    "Bi": [
      3
    ],
    "Sb": [
      3
    ],
    "Si": [
      4
    ],
    "B": [
      3
    ]
  },
  "preferred_cation_charge": {
    "H": 1,
    "Li": 1,
    "Na": 1,
    "K": 1,
    "Rb": 1,
    "Cs": 1,
    "Fr": 1,
    "Be": 2,
    "Mg": 2,
    "Ca": 2,
    "Sr": 2,
    "Ba": 2,
    "Ra": 2,
    "Al": 3,
    "Ga": 3,
    "In": 3,
    "Tl": 1,
    "Sc": 3,
    "Y": 3,
    "La": 3,
    "Ti": 3,
    "Zr": 4,
    "Hf": 4,
    "V": 4,
    "Nb": 5,
    "Ta": 5,
    "Cr": 2,
    "Mo": 6,
    "W": 6,
    "Mn": 2,
    "Fe": 2,
    "Co": 2,
    "Ni": 2,
    "Cu": 2,
    "Ag": 1,
    "Au": 3,
    "Zn": 2,
    "Cd": 2,
    "Hg": 2,
    "Sn": 2,
    "Pb": 2,
    "Bi": 3,
    "Sb": 3,
    "Si": 4,
    "B": 3
  },
  "monatomic_anions": {
    "F": 1,
    "Cl": 1,
    "Br": 1,
    "I": 1,
    "At": 1,
    "O": 2,
    "S": 2,
    "Se": 2,
    "Te": 2,
    "N": 3,
    "P": 3,
    "As": 3,
    "Sb": 3,
    "C": 4,
    "Si": 4,
    "H": 1
  },
  "polyatomic_ions": [
    {
      "formula": "NH4",
      "charge": 1,
      "name": "ammonium",
      "kind": "cation"
    },
    {
      "formula": "H3O",
      "charge": 1,
      "name": "hydronium",
      "kind": "cation"
    },
    {
      "formula": "Hg2",
      "charge": 2,
      "name": "mercury(I)",
      "kind": "cation"
    },
    {
      "formula": "OH",
      "charge": -1,
      "name": "hydroxide",
      "kind": "anion"
    },
    {
      "formula": "NO3",
      "charge": -1,
      "name": "nitrate",
      "kind": "anion"
    },
    {
      "formula": "NO2",
      "charge": -1,
      "name": "nitrite",
      "kind": "anion"
    },
    {
      "formula": "CN",
      "charge": -1,
      "name": "cyanide",
      "kind": "anion"
    },
    {
      "formula": "SCN",
      "charge": -1,
      "name": "thiocyanate",
      "kind": "anion"
    },
    {
      "formula": "ClO",
      "charge": -1,
      "name": "hypochlorite",
      "kind": "anion"
    },
    {
      "formula": "ClO2",
      "charge": -1,
      "name": "chlorite",
      "kind": "anion"
    },
    {
      "formula": "ClO3",
      "charge": -1,
      "name": "chlorate",
      "kind": "anion"
    },
    {
      "formula": "ClO4",
      "charge": -1,
      "name": "perchlorate",
      "kind": "anion"
    },
    {
      "formula": "BrO3",
      "charge": -1,
      "name": "bromate",
      "kind": "anion"
    },
    {
      "formula": "IO3",
      "charge": -1,
      "name": "iodate",
      "kind": "anion"
    },
    {
      "formula": "C2H3O2",
      "charge": -1,
      "name": "acetate",
      "kind": "anion"
    },
    {
      "formula": "CHO2",
      "charge": -1,
      "name": "formate",
      "kind": "anion"
    },
    {
      "formula": "HCO3",
      "charge": -1,
      "name": "hydrogen carbonate (bicarbonate)",
      "kind": "anion"
    },
    {
      "formula": "HSO4",
      "charge": -1,
      "name": "hydrogen sulfate (bisulfate)",
      "kind": "anion"
    },
    {
      "formula": "HSO3",
      "charge": -1,
      "name": "hydrogen sulfite (bisulfite)",
      "kind": "anion"
    },
    {
      "formula": "HS",
      "charge": -1,
      "name": "hydrogen sulfide",
      "kind": "anion"
    },
    {
      "formula": "CO3",
      "charge": -2,
      "name": "carbonate",
      "kind": "anion"
    },
    {
      "formula": "SO4",
      "charge": -2,
      "name": "sulfate",
      "kind": "anion"
    },
    {
      "formula": "SO3",
      "charge": -2,
      "name": "sulfite",
      "kind": "anion"
    },
    {
      "formula": "S2O3",
      "charge": -2,
      "name": "thiosulfate",
      "kind": "anion"
    },
    {
      "formula": "C2O4",
      "charge": -2,
      "name": "oxalate",
      "kind": "anion"
    },
    {
      "formula": "CrO4",
      "charge": -2,
      "name": "chromate",
      "kind": "anion"
    },
    {
      "formula": "Cr2O7",
      "charge": -2,
      "name": "dichromate",
      "kind": "anion"
    },
    {
      "formula": "SiO3",
      "charge": -2,
      "name": "silicate",
      "kind": "anion"
    },
    {
      "formula": "O2",
      "charge": -2,
      "name": "peroxide",
      "kind": "anion"
    },
    {
      "formula": "MnO4",
      "charge": -1,
      "name": "permanganate",
      "kind": "anion"
    },
    {
      "formula": "MnO4",
      "charge": -2,
      "name": "manganate",
      "kind": "anion"
    },
    {
      "formula": "PO4",
      "charge": -3,
      "name": "phosphate",
      "kind": "anion",
      "alias_key": "PO4:3"
    },
    {
      "formula": "HPO4",
      "charge": -2,
      "name": "hydrogen phosphate",
      "kind": "anion"
    },
    {
      "formula": "H2PO4",
      "charge": -1,
      "name": "dihydrogen phosphate",
      "kind": "anion"
    },
    {
      "formula": "AlO2",
      "charge": -1,
      "name": "aluminate",
      "kind": "anion"
    },
    {
      "formula": "BO3",
      "charge": -3,
      "name": "borate",
      "kind": "anion"
    }
  ],
  "acids": [
    {
      "formula": "HCl",
      "name": "hydrochloric acid",
      "h_count": 1,
      "anion": "Cl",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "HBr",
      "name": "hydrobromic acid",
      "h_count": 1,
      "anion": "Br",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "HI",
      "name": "hydroiodic acid",
      "h_count": 1,
      "anion": "I",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "HF",
      "name": "hydrofluoric acid",
      "h_count": 1,
      "anion": "F",
      "anion_charge": -1,
      "strong": false
    },
    {
      "formula": "HNO3",
      "name": "nitric acid",
      "h_count": 1,
      "anion": "NO3",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "HNO2",
      "name": "nitrous acid",
      "h_count": 1,
      "anion": "NO2",
      "anion_charge": -1,
      "strong": false
    },
    {
      "formula": "H2SO4",
      "name": "sulfuric acid",
      "h_count": 2,
      "anion": "SO4",
      "anion_charge": -2,
      "strong": true
    },
    {
      "formula": "H2SO3",
      "name": "sulfurous acid",
      "h_count": 2,
      "anion": "SO3",
      "anion_charge": -2,
      "strong": false,
      "unstable": "SO2"
    },
    {
      "formula": "H3PO4",
      "name": "phosphoric acid",
      "h_count": 3,
      "anion": "PO4",
      "anion_charge": -3,
      "strong": false
    },
    {
      "formula": "H2CO3",
      "name": "carbonic acid",
      "h_count": 2,
      "anion": "CO3",
      "anion_charge": -2,
      "strong": false,
      "unstable": "CO2"
    },
    {
      "formula": "CH3COOH",
      "name": "acetic acid",
      "h_count": 1,
      "anion": "C2H3O2",
      "anion_charge": -1,
      "strong": false,
      "aliases": [
        "C2H4O2",
        "HC2H3O2"
      ]
    },
    {
      "formula": "HCOOH",
      "name": "formic acid",
      "h_count": 1,
      "anion": "CHO2",
      "anion_charge": -1,
      "strong": false,
      "aliases": [
        "CH2O2"
      ]
    },
    {
      "formula": "H2C2O4",
      "name": "oxalic acid",
      "h_count": 2,
      "anion": "C2O4",
      "anion_charge": -2,
      "strong": false
    },
    {
      "formula": "HCN",
      "name": "hydrocyanic acid",
      "h_count": 1,
      "anion": "CN",
      "anion_charge": -1,
      "strong": false
    },
    {
      "formula": "HClO",
      "name": "hypochlorous acid",
      "h_count": 1,
      "anion": "ClO",
      "anion_charge": -1,
      "strong": false
    },
    {
      "formula": "HClO3",
      "name": "chloric acid",
      "h_count": 1,
      "anion": "ClO3",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "HClO4",
      "name": "perchloric acid",
      "h_count": 1,
      "anion": "ClO4",
      "anion_charge": -1,
      "strong": true
    },
    {
      "formula": "H2S",
      "name": "hydrosulfuric acid",
      "h_count": 2,
      "anion": "S",
      "anion_charge": -2,
      "strong": false
    }
  ],
  "solubility": {
    "always_soluble_cations": [
      "Li",
      "Na",
      "K",
      "Rb",
      "Cs",
      "Fr",
      "NH4"
    ],
    "always_soluble_anions": [
      "NO3",
      "C2H3O2",
      "ClO3",
      "ClO4"
    ],
    "halide_insoluble_cations": [
      "Ag",
      "Pb",
      "Hg2",
      "Tl",
      "Hg"
    ],
    "sulfate_insoluble_cations": [
      "Ba",
      "Sr",
      "Pb",
      "Ag",
      "Hg2"
    ],
    "insoluble_anions": [
      "CO3",
      "PO4",
      "S",
      "SO3",
      "SiO3",
      "CrO4",
      "C2O4",
      "CN",
      "BO3"
    ],
    "insoluble_exception_cations": [
      "Li",
      "Na",
      "K",
      "Rb",
      "Cs",
      "Fr",
      "NH4"
    ],
    "hydroxide_soluble_cations": [
      "Li",
      "Na",
      "K",
      "Rb",
      "Cs",
      "Fr",
      "NH4",
      "Ba",
      "Sr"
    ],
    "hydroxide_slightly_soluble_cations": [
      "Ca"
    ],
    "overrides": [
      {
        "formula": "AgCl",
        "category": "insoluble"
      },
      {
        "formula": "AgBr",
        "category": "insoluble"
      },
      {
        "formula": "AgI",
        "category": "insoluble"
      },
      {
        "formula": "Ag2S",
        "category": "insoluble"
      },
      {
        "formula": "Ag2CO3",
        "category": "insoluble"
      },
      {
        "formula": "Ag2CrO4",
        "category": "insoluble"
      },
      {
        "formula": "Ag3PO4",
        "category": "insoluble"
      },
      {
        "formula": "Ag2SO3",
        "category": "insoluble"
      },
      {
        "formula": "AgCN",
        "category": "insoluble"
      },
      {
        "formula": "AgSCN",
        "category": "insoluble"
      },
      {
        "formula": "AgF",
        "category": "soluble"
      },
      {
        "formula": "Ag2SO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "AgOH",
        "category": "decomposes",
        "note": "decomposes to Ag2O and H2O"
      },
      {
        "formula": "PbCl2",
        "category": "slightly_soluble"
      },
      {
        "formula": "PbBr2",
        "category": "insoluble"
      },
      {
        "formula": "PbI2",
        "category": "insoluble"
      },
      {
        "formula": "PbSO4",
        "category": "insoluble"
      },
      {
        "formula": "PbS",
        "category": "insoluble"
      },
      {
        "formula": "PbCO3",
        "category": "insoluble"
      },
      {
        "formula": "PbCrO4",
        "category": "insoluble"
      },
      {
        "formula": "Pb(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "Pb3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "PbF2",
        "category": "slightly_soluble"
      },
      {
        "formula": "Hg2Cl2",
        "category": "insoluble"
      },
      {
        "formula": "Hg2Br2",
        "category": "insoluble"
      },
      {
        "formula": "Hg2I2",
        "category": "insoluble"
      },
      {
        "formula": "Hg2SO4",
        "category": "insoluble"
      },
      {
        "formula": "HgS",
        "category": "insoluble"
      },
      {
        "formula": "HgI2",
        "category": "insoluble"
      },
      {
        "formula": "HgBr2",
        "category": "slightly_soluble"
      },
      {
        "formula": "HgCl2",
        "category": "soluble"
      },
      {
        "formula": "HgO",
        "category": "insoluble"
      },
      {
        "formula": "BaSO4",
        "category": "insoluble"
      },
      {
        "formula": "BaCO3",
        "category": "insoluble"
      },
      {
        "formula": "BaSO3",
        "category": "insoluble"
      },
      {
        "formula": "BaCrO4",
        "category": "insoluble"
      },
      {
        "formula": "Ba3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "BaF2",
        "category": "slightly_soluble"
      },
      {
        "formula": "CaSO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "Ca(OH)2",
        "category": "slightly_soluble"
      },
      {
        "formula": "CaCO3",
        "category": "insoluble"
      },
      {
        "formula": "Ca3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "CaSO3",
        "category": "insoluble"
      },
      {
        "formula": "CaF2",
        "category": "insoluble"
      },
      {
        "formula": "CaCrO4",
        "category": "soluble"
      },
      {
        "formula": "SrSO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "SrCO3",
        "category": "insoluble"
      },
      {
        "formula": "Sr3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "SrCrO4",
        "category": "insoluble"
      },
      {
        "formula": "MgCO3",
        "category": "slightly_soluble"
      },
      {
        "formula": "Mg(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "Mg3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "MgF2",
        "category": "insoluble"
      },
      {
        "formula": "Al(OH)3",
        "category": "insoluble"
      },
      {
        "formula": "AlPO4",
        "category": "insoluble"
      },
      {
        "formula": "AlF3",
        "category": "slightly_soluble"
      },
      {
        "formula": "Fe(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "Fe(OH)3",
        "category": "insoluble"
      },
      {
        "formula": "FeCO3",
        "category": "insoluble"
      },
      {
        "formula": "FeS",
        "category": "insoluble"
      },
      {
        "formula": "FePO4",
        "category": "insoluble"
      },
      {
        "formula": "FeF3",
        "category": "soluble"
      },
      {
        "formula": "Cu(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "CuCO3",
        "category": "insoluble"
      },
      {
        "formula": "CuS",
        "category": "insoluble"
      },
      {
        "formula": "CuI",
        "category": "insoluble"
      },
      {
        "formula": "CuBr",
        "category": "insoluble"
      },
      {
        "formula": "CuCl",
        "category": "insoluble"
      },
      {
        "formula": "Cu2S",
        "category": "insoluble"
      },
      {
        "formula": "Zn(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "ZnCO3",
        "category": "insoluble"
      },
      {
        "formula": "ZnS",
        "category": "insoluble"
      },
      {
        "formula": "Zn3(PO4)2",
        "category": "insoluble"
      },
      {
        "formula": "Mn(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "MnCO3",
        "category": "insoluble"
      },
      {
        "formula": "MnS",
        "category": "insoluble"
      },
      {
        "formula": "Co(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "CoCO3",
        "category": "insoluble"
      },
      {
        "formula": "CoS",
        "category": "insoluble"
      },
      {
        "formula": "Ni(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "NiCO3",
        "category": "insoluble"
      },
      {
        "formula": "NiS",
        "category": "insoluble"
      },
      {
        "formula": "CdS",
        "category": "insoluble"
      },
      {
        "formula": "CdCO3",
        "category": "insoluble"
      },
      {
        "formula": "Cd(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "Sn(OH)2",
        "category": "insoluble"
      },
      {
        "formula": "SnS",
        "category": "insoluble"
      },
      {
        "formula": "SnS2",
        "category": "insoluble"
      },
      {
        "formula": "Sn(OH)4",
        "category": "insoluble"
      },
      {
        "formula": "Sb2S3",
        "category": "insoluble"
      },
      {
        "formula": "Sb2O3",
        "category": "insoluble"
      },
      {
        "formula": "Bi2S3",
        "category": "insoluble"
      },
      {
        "formula": "Cr(OH)3",
        "category": "insoluble"
      },
      {
        "formula": "Cr2(CO3)3",
        "category": "insoluble"
      },
      {
        "formula": "CrPO4",
        "category": "insoluble"
      },
      {
        "formula": "Li2CO3",
        "category": "slightly_soluble"
      },
      {
        "formula": "Li3PO4",
        "category": "insoluble"
      },
      {
        "formula": "LiF",
        "category": "slightly_soluble"
      },
      {
        "formula": "KClO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "RbClO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "CsClO4",
        "category": "slightly_soluble"
      },
      {
        "formula": "CaS",
        "category": "soluble",
        "note": "hydrolyses in water"
      },
      {
        "formula": "SrS",
        "category": "soluble",
        "note": "hydrolyses in water"
      },
      {
        "formula": "BaS",
        "category": "soluble",
        "note": "hydrolyses in water"
      },
      {
        "formula": "Ba(OH)2",
        "category": "soluble"
      },
      {
        "formula": "Sr(OH)2",
        "category": "soluble"
      },
      {
        "formula": "AgOH",
        "category": "decomposes"
      }
    ]
  },
  "states": [
    {
      "formula": "H2O",
      "state": "l"
    },
    {
      "formula": "H2O2",
      "state": "l"
    },
    {
      "formula": "CO2",
      "state": "g"
    },
    {
      "formula": "CO",
      "state": "g"
    },
    {
      "formula": "O2",
      "state": "g"
    },
    {
      "formula": "O3",
      "state": "g"
    },
    {
      "formula": "H2",
      "state": "g"
    },
    {
      "formula": "N2",
      "state": "g"
    },
    {
      "formula": "F2",
      "state": "g"
    },
    {
      "formula": "Cl2",
      "state": "g"
    },
    {
      "formula": "Br2",
      "state": "l"
    },
    {
      "formula": "I2",
      "state": "s"
    },
    {
      "formula": "NH3",
      "state": "g"
    },
    {
      "formula": "CH4",
      "state": "g"
    },
    {
      "formula": "SO2",
      "state": "g"
    },
    {
      "formula": "SO3",
      "state": "g"
    },
    {
      "formula": "NO",
      "state": "g"
    },
    {
      "formula": "NO2",
      "state": "g"
    },
    {
      "formula": "N2O",
      "state": "g"
    },
    {
      "formula": "N2O4",
      "state": "g"
    },
    {
      "formula": "H2S",
      "state": "g"
    },
    {
      "formula": "HCl",
      "state": "g"
    },
    {
      "formula": "HBr",
      "state": "g"
    },
    {
      "formula": "HI",
      "state": "g"
    },
    {
      "formula": "HF",
      "state": "g"
    },
    {
      "formula": "C2H2",
      "state": "g"
    },
    {
      "formula": "C2H4",
      "state": "g"
    },
    {
      "formula": "C2H6",
      "state": "g"
    },
    {
      "formula": "C3H8",
      "state": "g"
    },
    {
      "formula": "C4H10",
      "state": "g"
    },
    {
      "formula": "CH3Cl",
      "state": "g"
    },
    {
      "formula": "CH3OH",
      "state": "l"
    },
    {
      "formula": "C2H5OH",
      "state": "l"
    },
    {
      "formula": "C6H6",
      "state": "l"
    },
    {
      "formula": "CH3COOH",
      "state": "l"
    },
    {
      "formula": "HCOOH",
      "state": "l"
    },
    {
      "formula": "C6H12O6",
      "state": "s"
    },
    {
      "formula": "C12H22O11",
      "state": "s"
    },
    {
      "formula": "C2H2",
      "state": "g"
    },
    {
      "formula": "H2SO4",
      "state": "l"
    },
    {
      "formula": "HNO3",
      "state": "l"
    },
    {
      "formula": "H3PO4",
      "state": "l"
    },
    {
      "formula": "Br2",
      "state": "l"
    },
    {
      "formula": "NaCl",
      "state": "s"
    },
    {
      "formula": "KCl",
      "state": "s"
    },
    {
      "formula": "NaOH",
      "state": "s"
    },
    {
      "formula": "KOH",
      "state": "s"
    },
    {
      "formula": "CaCO3",
      "state": "s"
    },
    {
      "formula": "CaO",
      "state": "s"
    },
    {
      "formula": "Ca(OH)2",
      "state": "s"
    },
    {
      "formula": "CuO",
      "state": "s"
    },
    {
      "formula": "CuSO4",
      "state": "s"
    },
    {
      "formula": "Fe3O4",
      "state": "s"
    },
    {
      "formula": "Fe2O3",
      "state": "s"
    },
    {
      "formula": "Al2O3",
      "state": "s"
    },
    {
      "formula": "MgO",
      "state": "s"
    },
    {
      "formula": "ZnO",
      "state": "s"
    },
    {
      "formula": "AgCl",
      "state": "s"
    },
    {
      "formula": "AgNO3",
      "state": "s"
    },
    {
      "formula": "MnO2",
      "state": "s"
    },
    {
      "formula": "S",
      "state": "s"
    },
    {
      "formula": "C",
      "state": "s"
    },
    {
      "formula": "Fe",
      "state": "s"
    },
    {
      "formula": "Cu",
      "state": "s"
    },
    {
      "formula": "Zn",
      "state": "s"
    },
    {
      "formula": "Ag",
      "state": "s"
    },
    {
      "formula": "Au",
      "state": "s"
    },
    {
      "formula": "Pt",
      "state": "s"
    },
    {
      "formula": "Na",
      "state": "s"
    },
    {
      "formula": "K",
      "state": "s"
    },
    {
      "formula": "Mg",
      "state": "s"
    },
    {
      "formula": "Al",
      "state": "s"
    },
    {
      "formula": "Ca",
      "state": "s"
    },
    {
      "formula": "NaHCO3",
      "state": "s"
    },
    {
      "formula": "Na2CO3",
      "state": "s"
    },
    {
      "formula": "KClO3",
      "state": "s"
    },
    {
      "formula": "KMnO4",
      "state": "s"
    },
    {
      "formula": "NH4Cl",
      "state": "s"
    },
    {
      "formula": "NH4NO3",
      "state": "s"
    }
  ],
  "hydrates": [
    {
      "anhydrous": "CuSO4",
      "hydrate": "CuSO4·5H2O",
      "waters": 5
    },
    {
      "anhydrous": "MgSO4",
      "hydrate": "MgSO4·7H2O",
      "waters": 7
    },
    {
      "anhydrous": "FeSO4",
      "hydrate": "FeSO4·7H2O",
      "waters": 7
    },
    {
      "anhydrous": "Na2CO3",
      "hydrate": "Na2CO3·10H2O",
      "waters": 10
    },
    {
      "anhydrous": "CaCl2",
      "hydrate": "CaCl2·2H2O",
      "waters": 2
    },
    {
      "anhydrous": "BaCl2",
      "hydrate": "BaCl2·2H2O",
      "waters": 2
    },
    {
      "anhydrous": "CoCl2",
      "hydrate": "CoCl2·6H2O",
      "waters": 6
    },
    {
      "anhydrous": "ZnSO4",
      "hydrate": "ZnSO4·7H2O",
      "waters": 7
    },
    {
      "anhydrous": "Na2SO4",
      "hydrate": "Na2SO4·10H2O",
      "waters": 10
    }
  ]
};

export default REACTION_DATA;
