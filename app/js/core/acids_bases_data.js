/**
 * Acid, base and indicator reference data.
 *
 * This module is generated from data/acids_bases.json by
 * scripts/build_data_modules.py so that the browser build has no JSON import
 * step and the Python package reads the same source of truth.
 * Values are at 25 C and 1 bar; see meta.sources in the JSON file.
 */
export const ACIDS_BASE_DATA = {
  "meta": {
    "title": "Acid-base dissociation constants, indicators and water ionization data",
    "version": "1.0.0",
    "temperatureK": 298.15,
    "temperatureC": 25.0,
    "standardState": "Ideal dilute aqueous solution at 25 C and 1 bar",
    "licence": "MIT (compilation and code); constants are public scientific reference values",
    "sources": [
      {
        "id": "crc97",
        "citation": "CRC Handbook of Chemistry and Physics, 97th ed. (CRC Press, 2016-2017), Section 5 (dissociation constants of organic acids and bases) and Section 8 (ionization constants of inorganic acids and bases).",
        "licence": "Scientific reference data; this compilation is redistributed under the MIT licence."
      },
      {
        "id": "harned-owen",
        "citation": "H. S. Harned and B. B. Owen, The Physical Chemistry of Electrolytic Solutions, 3rd ed. (Reinhold, 1958); pKw(T) correlation pKw = 4471/T + 0.01706*T - 6.0875 (T in K), cross-checked against the CRC water ionization table.",
        "licence": "Scientific reference data; this compilation is redistributed under the MIT licence."
      },
      {
        "id": "vogel",
        "citation": "G. H. Jeffery, J. Bassett, J. Mendham and R. C. Denney, Vogel's Textbook of Quantitative Chemical Analysis, 5th ed. (Longman, 1989), acid-base indicator transition ranges and colours.",
        "licence": "Scientific reference data; this compilation is redistributed under the MIT licence."
      },
      {
        "id": "iupac",
        "citation": "IUPAC Quantities, Units and Symbols in Physical Chemistry, 3rd ed. (RSC, 2007), definitions of pH and standard state conventions.",
        "licence": "Definitions and nomenclature; no copyrighted table reproduced."
      }
    ],
    "notes": "pKa and pKb values refer to 25 C unless stated. A null pKa or pKb denotes complete dissociation (strong acid or strong base). Indicator pKa is the midpoint of the transition range and is used to interpolate colour."
  },
  "constants": {
    "kw25": 1e-14,
    "pKw25": 14.0,
    "strongKa": 1000000000000.0,
    "pKwFit": {
      "a": 4471.0,
      "b": 0.01706,
      "c": -6.0875,
      "tempUnit": "K",
      "rangeCelsius": [
        0,
        100
      ]
    },
    "pKwTable": [
      {
        "celsius": 0,
        "pKw": 14.94
      },
      {
        "celsius": 5,
        "pKw": 14.73
      },
      {
        "celsius": 10,
        "pKw": 14.53
      },
      {
        "celsius": 15,
        "pKw": 14.35
      },
      {
        "celsius": 20,
        "pKw": 14.17
      },
      {
        "celsius": 25,
        "pKw": 14.0
      },
      {
        "celsius": 30,
        "pKw": 13.83
      },
      {
        "celsius": 35,
        "pKw": 13.68
      },
      {
        "celsius": 40,
        "pKw": 13.53
      },
      {
        "celsius": 45,
        "pKw": 13.39
      },
      {
        "celsius": 50,
        "pKw": 13.26
      },
      {
        "celsius": 55,
        "pKw": 13.14
      },
      {
        "celsius": 60,
        "pKw": 13.02
      },
      {
        "celsius": 70,
        "pKw": 12.81
      },
      {
        "celsius": 80,
        "pKw": 12.63
      },
      {
        "celsius": 90,
        "pKw": 12.42
      },
      {
        "celsius": 100,
        "pKw": 12.26
      }
    ]
  },
  "acids": [
    {
      "id": "hydrochloric-acid",
      "name": "Hydrochloric acid",
      "formula": "HCl",
      "aliases": [
        "hydrochloric acid",
        "HCl",
        "muriatic acid",
        "chloride"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "chloride ion",
      "source": "crc97",
      "note": "Completely dissociated in dilute aqueous solution."
    },
    {
      "id": "hydrobromic-acid",
      "name": "Hydrobromic acid",
      "formula": "HBr",
      "aliases": [
        "hydrobromic acid",
        "HBr",
        "bromide"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "bromide ion",
      "source": "crc97"
    },
    {
      "id": "hydroiodic-acid",
      "name": "Hydroiodic acid",
      "formula": "HI",
      "aliases": [
        "hydroiodic acid",
        "HI",
        "iodide"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "iodide ion",
      "source": "crc97"
    },
    {
      "id": "nitric-acid",
      "name": "Nitric acid",
      "formula": "HNO3",
      "aliases": [
        "nitric acid",
        "HNO3",
        "nitrate"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "nitrate ion",
      "source": "crc97"
    },
    {
      "id": "perchloric-acid",
      "name": "Perchloric acid",
      "formula": "HClO4",
      "aliases": [
        "perchloric acid",
        "HClO4",
        "perchlorate"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "perchlorate ion",
      "source": "crc97"
    },
    {
      "id": "chloric-acid",
      "name": "Chloric acid",
      "formula": "HClO3",
      "aliases": [
        "chloric acid",
        "HClO3",
        "chlorate"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "chlorate ion",
      "source": "crc97"
    },
    {
      "id": "triflic-acid",
      "name": "Trifluoromethanesulfonic acid",
      "formula": "CF3SO3H",
      "aliases": [
        "triflic acid",
        "CF3SO3H",
        "trifluoromethanesulfonic acid",
        "triflate"
      ],
      "class": "strong-monoprotic",
      "pKa": [
        null
      ],
      "protons": 1,
      "conjugateBase": "triflate ion",
      "source": "crc97"
    },
    {
      "id": "sulfuric-acid",
      "name": "Sulfuric acid",
      "formula": "H2SO4",
      "aliases": [
        "sulfuric acid",
        "H2SO4",
        "sulphuric acid",
        "oil of vitriol",
        "hydrogen sulfate"
      ],
      "class": "strong-weak-diprotic",
      "pKa": [
        null,
        1.92
      ],
      "protons": 2,
      "conjugateBase": "sulfate ion",
      "source": "crc97",
      "note": "First proton fully dissociated; second proton Ka2 = 1.2e-2 (pKa 1.92) at 25 C."
    },
    {
      "id": "acetic-acid",
      "name": "Acetic acid",
      "formula": "CH3COOH",
      "aliases": [
        "acetic acid",
        "CH3COOH",
        "ethanoic acid",
        "HC2H3O2",
        "AcOH",
        "acetate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.744727
      ],
      "protons": 1,
      "conjugateBase": "acetate ion",
      "source": "crc97"
    },
    {
      "id": "formic-acid",
      "name": "Formic acid",
      "formula": "HCOOH",
      "aliases": [
        "formic acid",
        "HCOOH",
        "methanoic acid",
        "HCHO2",
        "formate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        3.745
      ],
      "protons": 1,
      "conjugateBase": "formate ion",
      "source": "crc97"
    },
    {
      "id": "propionic-acid",
      "name": "Propionic acid",
      "formula": "C2H5COOH",
      "aliases": [
        "propionic acid",
        "C2H5COOH",
        "CH3CH2COOH",
        "propanoic acid",
        "propionate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.874
      ],
      "protons": 1,
      "conjugateBase": "propionate ion",
      "source": "crc97"
    },
    {
      "id": "butyric-acid",
      "name": "Butyric acid",
      "formula": "C3H7COOH",
      "aliases": [
        "butyric acid",
        "C3H7COOH",
        "CH3CH2CH2COOH",
        "butanoic acid",
        "butyrate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.82
      ],
      "protons": 1,
      "conjugateBase": "butyrate ion",
      "source": "crc97"
    },
    {
      "id": "benzoic-acid",
      "name": "Benzoic acid",
      "formula": "C6H5COOH",
      "aliases": [
        "benzoic acid",
        "C6H5COOH",
        "C6H5CO2H",
        "benzoate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.204
      ],
      "protons": 1,
      "conjugateBase": "benzoate ion",
      "source": "crc97"
    },
    {
      "id": "lactic-acid",
      "name": "Lactic acid",
      "formula": "CH3CH(OH)COOH",
      "aliases": [
        "lactic acid",
        "CH3CH(OH)COOH",
        "C3H6O3",
        "lactate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        3.86
      ],
      "protons": 1,
      "conjugateBase": "lactate ion",
      "source": "crc97"
    },
    {
      "id": "chloroacetic-acid",
      "name": "Chloroacetic acid",
      "formula": "ClCH2COOH",
      "aliases": [
        "chloroacetic acid",
        "ClCH2COOH",
        "CH2ClCOOH",
        "chloroacetate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        2.865
      ],
      "protons": 1,
      "conjugateBase": "chloroacetate ion",
      "source": "crc97"
    },
    {
      "id": "trifluoroacetic-acid",
      "name": "Trifluoroacetic acid",
      "formula": "CF3COOH",
      "aliases": [
        "trifluoroacetic acid",
        "CF3COOH",
        "TFA",
        "trifluoroacetate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        0.52
      ],
      "protons": 1,
      "conjugateBase": "trifluoroacetate ion",
      "source": "crc97"
    },
    {
      "id": "hydrofluoric-acid",
      "name": "Hydrofluoric acid",
      "formula": "HF",
      "aliases": [
        "hydrofluoric acid",
        "HF",
        "fluoride"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        3.17
      ],
      "protons": 1,
      "conjugateBase": "fluoride ion",
      "source": "crc97"
    },
    {
      "id": "nitrous-acid",
      "name": "Nitrous acid",
      "formula": "HNO2",
      "aliases": [
        "nitrous acid",
        "HNO2",
        "nitrite"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        3.35
      ],
      "protons": 1,
      "conjugateBase": "nitrite ion",
      "source": "crc97"
    },
    {
      "id": "hypochlorous-acid",
      "name": "Hypochlorous acid",
      "formula": "HClO",
      "aliases": [
        "hypochlorous acid",
        "HClO",
        "HOCl",
        "hypochlorite"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        7.52
      ],
      "protons": 1,
      "conjugateBase": "hypochlorite ion",
      "source": "crc97"
    },
    {
      "id": "hypobromous-acid",
      "name": "Hypobromous acid",
      "formula": "HBrO",
      "aliases": [
        "hypobromous acid",
        "HBrO",
        "HOBr",
        "hypobromite"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        8.7
      ],
      "protons": 1,
      "conjugateBase": "hypobromite ion",
      "source": "crc97"
    },
    {
      "id": "hydrocyanic-acid",
      "name": "Hydrocyanic acid",
      "formula": "HCN",
      "aliases": [
        "hydrocyanic acid",
        "HCN",
        "prussic acid",
        "cyanide"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        9.21
      ],
      "protons": 1,
      "conjugateBase": "cyanide ion",
      "source": "crc97"
    },
    {
      "id": "hydrazoic-acid",
      "name": "Hydrazoic acid",
      "formula": "HN3",
      "aliases": [
        "hydrazoic acid",
        "HN3",
        "azide"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.72
      ],
      "protons": 1,
      "conjugateBase": "azide ion",
      "source": "crc97"
    },
    {
      "id": "hydrogen-peroxide",
      "name": "Hydrogen peroxide",
      "formula": "H2O2",
      "aliases": [
        "hydrogen peroxide",
        "H2O2",
        "peroxide"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        11.62
      ],
      "protons": 1,
      "conjugateBase": "hydroperoxide ion",
      "source": "crc97",
      "note": "pKa of the first ionization; the second ionization is negligible in water."
    },
    {
      "id": "phenol",
      "name": "Phenol",
      "formula": "C6H5OH",
      "aliases": [
        "phenol",
        "C6H5OH",
        "carbolic acid",
        "phenoxide"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        10.0
      ],
      "protons": 1,
      "conjugateBase": "phenoxide ion",
      "source": "crc97"
    },
    {
      "id": "boric-acid",
      "name": "Boric acid",
      "formula": "H3BO3",
      "aliases": [
        "boric acid",
        "H3BO3",
        "B(OH)3",
        "borate"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        9.24
      ],
      "protons": 1,
      "conjugateBase": "tetrahydroxyborate ion",
      "source": "crc97",
      "note": "Acts as a monoprotic Lewis acid via B(OH)3 + H2O -> B(OH)4- + H+."
    },
    {
      "id": "ammonium",
      "name": "Ammonium ion",
      "formula": "NH4+",
      "aliases": [
        "ammonium",
        "NH4+",
        "NH4"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        9.25
      ],
      "protons": 1,
      "conjugateBase": "ammonia",
      "source": "crc97"
    },
    {
      "id": "methylammonium",
      "name": "Methylammonium ion",
      "formula": "CH3NH3+",
      "aliases": [
        "methylammonium",
        "CH3NH3+",
        "CH3NH3"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        10.64
      ],
      "protons": 1,
      "conjugateBase": "methylamine",
      "source": "crc97"
    },
    {
      "id": "ethylammonium",
      "name": "Ethylammonium ion",
      "formula": "C2H5NH3+",
      "aliases": [
        "ethylammonium",
        "C2H5NH3+",
        "C2H5NH3"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        10.75
      ],
      "protons": 1,
      "conjugateBase": "ethylamine",
      "source": "crc97"
    },
    {
      "id": "dimethylammonium",
      "name": "Dimethylammonium ion",
      "formula": "(CH3)2NH2+",
      "aliases": [
        "dimethylammonium",
        "(CH3)2NH2+",
        "(CH3)2NH2"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        10.73
      ],
      "protons": 1,
      "conjugateBase": "dimethylamine",
      "source": "crc97"
    },
    {
      "id": "trimethylammonium",
      "name": "Trimethylammonium ion",
      "formula": "(CH3)3NH+",
      "aliases": [
        "trimethylammonium",
        "(CH3)3NH+",
        "(CH3)3NH"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        9.81
      ],
      "protons": 1,
      "conjugateBase": "trimethylamine",
      "source": "crc97"
    },
    {
      "id": "pyridinium",
      "name": "Pyridinium ion",
      "formula": "C5H5NH+",
      "aliases": [
        "pyridinium",
        "C5H5NH+",
        "C5H6N+"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        5.23
      ],
      "protons": 1,
      "conjugateBase": "pyridine",
      "source": "crc97"
    },
    {
      "id": "anilinium",
      "name": "Anilinium ion",
      "formula": "C6H5NH3+",
      "aliases": [
        "anilinium",
        "C6H5NH3+",
        "C6H5NH3"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        4.6
      ],
      "protons": 1,
      "conjugateBase": "aniline",
      "source": "crc97"
    },
    {
      "id": "water",
      "name": "Water",
      "formula": "H2O",
      "aliases": [
        "water",
        "H2O",
        "hydronium"
      ],
      "class": "weak-monoprotic",
      "pKa": [
        14.0
      ],
      "protons": 1,
      "conjugateBase": "hydroxide ion",
      "source": "crc97",
      "note": "Conventional solvent-level pKa at 25 C; Kw = 1.0e-14."
    },
    {
      "id": "carbonic-acid",
      "name": "Carbonic acid",
      "formula": "H2CO3",
      "aliases": [
        "carbonic acid",
        "H2CO3",
        "carbonate",
        "carbon dioxide"
      ],
      "class": "weak-diprotic",
      "pKa": [
        6.35,
        10.33
      ],
      "protons": 2,
      "conjugateBase": "carbonate ion",
      "source": "crc97"
    },
    {
      "id": "phosphoric-acid",
      "name": "Phosphoric acid",
      "formula": "H3PO4",
      "aliases": [
        "phosphoric acid",
        "H3PO4",
        "orthophosphoric acid",
        "phosphate"
      ],
      "class": "weak-triprotic",
      "pKa": [
        2.15,
        7.2,
        12.35
      ],
      "protons": 3,
      "conjugateBase": "phosphate ion",
      "source": "crc97"
    },
    {
      "id": "sulfurous-acid",
      "name": "Sulfurous acid",
      "formula": "H2SO3",
      "aliases": [
        "sulfurous acid",
        "H2SO3",
        "sulphurous acid",
        "sulfite"
      ],
      "class": "weak-diprotic",
      "pKa": [
        1.81,
        7.2
      ],
      "protons": 2,
      "conjugateBase": "sulfite ion",
      "source": "crc97"
    },
    {
      "id": "oxalic-acid",
      "name": "Oxalic acid",
      "formula": "H2C2O4",
      "aliases": [
        "oxalic acid",
        "H2C2O4",
        "(COOH)2",
        "ethanedioic acid",
        "oxalate"
      ],
      "class": "weak-diprotic",
      "pKa": [
        1.23,
        4.19
      ],
      "protons": 2,
      "conjugateBase": "oxalate ion",
      "source": "crc97"
    },
    {
      "id": "citric-acid",
      "name": "Citric acid",
      "formula": "C6H8O7",
      "aliases": [
        "citric acid",
        "C6H8O7",
        "C3H5O(COOH)3",
        "citrate"
      ],
      "class": "weak-triprotic",
      "pKa": [
        3.13,
        4.76,
        6.4
      ],
      "protons": 3,
      "conjugateBase": "citrate ion",
      "source": "crc97"
    },
    {
      "id": "tartaric-acid",
      "name": "Tartaric acid",
      "formula": "H2C4H4O6",
      "aliases": [
        "tartaric acid",
        "H2C4H4O6",
        "C4H6O6",
        "tartrate"
      ],
      "class": "weak-diprotic",
      "pKa": [
        2.98,
        4.34
      ],
      "protons": 2,
      "conjugateBase": "tartrate ion",
      "source": "crc97"
    },
    {
      "id": "malic-acid",
      "name": "Malic acid",
      "formula": "C4H6O5",
      "aliases": [
        "malic acid",
        "C4H6O5",
        "HOOCCH2CHOHCOOH",
        "malate"
      ],
      "class": "weak-diprotic",
      "pKa": [
        3.4,
        5.11
      ],
      "protons": 2,
      "conjugateBase": "malate ion",
      "source": "crc97"
    },
    {
      "id": "ascorbic-acid",
      "name": "Ascorbic acid",
      "formula": "H2C6H6O6",
      "aliases": [
        "ascorbic acid",
        "H2C6H6O6",
        "C6H8O6",
        "vitamin C",
        "ascorbate"
      ],
      "class": "weak-diprotic",
      "pKa": [
        4.1,
        11.79
      ],
      "protons": 2,
      "conjugateBase": "ascorbate ion",
      "source": "crc97"
    },
    {
      "id": "hydrosulfuric-acid",
      "name": "Hydrosulfuric acid",
      "formula": "H2S",
      "aliases": [
        "hydrosulfuric acid",
        "H2S",
        "hydrogen sulfide",
        "sulfide"
      ],
      "class": "weak-diprotic",
      "pKa": [
        7.04,
        12.92
      ],
      "protons": 2,
      "conjugateBase": "sulfide ion",
      "source": "crc97",
      "note": "Second ionization constant is taken from CRC tabulated pKa2 = 12.92; literature values vary."
    }
  ],
  "bases": [
    {
      "id": "hydroxide",
      "name": "Hydroxide ion",
      "formula": "OH-",
      "aliases": [
        "hydroxide",
        "OH-",
        "OH"
      ],
      "class": "strong-monoprotic",
      "pKb": [
        null
      ],
      "basicSites": 1,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Completely dissociated strong base in dilute aqueous solution."
    },
    {
      "id": "sodium-hydroxide",
      "name": "Sodium hydroxide",
      "formula": "NaOH",
      "aliases": [
        "sodium hydroxide",
        "NaOH",
        "lye",
        "caustic soda"
      ],
      "class": "strong-monoprotic",
      "pKb": [
        null
      ],
      "basicSites": 1,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base; completely dissociated in dilute aqueous solution."
    },
    {
      "id": "potassium-hydroxide",
      "name": "Potassium hydroxide",
      "formula": "KOH",
      "aliases": [
        "potassium hydroxide",
        "KOH",
        "caustic potash"
      ],
      "class": "strong-monoprotic",
      "pKb": [
        null
      ],
      "basicSites": 1,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base; completely dissociated in dilute aqueous solution."
    },
    {
      "id": "lithium-hydroxide",
      "name": "Lithium hydroxide",
      "formula": "LiOH",
      "aliases": [
        "lithium hydroxide",
        "LiOH"
      ],
      "class": "strong-monoprotic",
      "pKb": [
        null
      ],
      "basicSites": 1,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base; completely dissociated in dilute aqueous solution."
    },
    {
      "id": "calcium-hydroxide",
      "name": "Calcium hydroxide",
      "formula": "Ca(OH)2",
      "aliases": [
        "calcium hydroxide",
        "Ca(OH)2",
        "slaked lime",
        "hydrated lime"
      ],
      "class": "strong-diprotic-base",
      "pKb": [
        null
      ],
      "basicSites": 2,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base giving two moles of hydroxide per mole; solubility limited to about 0.02 M at 25 C."
    },
    {
      "id": "barium-hydroxide",
      "name": "Barium hydroxide",
      "formula": "Ba(OH)2",
      "aliases": [
        "barium hydroxide",
        "Ba(OH)2",
        "baryta"
      ],
      "class": "strong-diprotic-base",
      "pKb": [
        null
      ],
      "basicSites": 2,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base giving two moles of hydroxide per mole."
    },
    {
      "id": "strontium-hydroxide",
      "name": "Strontium hydroxide",
      "formula": "Sr(OH)2",
      "aliases": [
        "strontium hydroxide",
        "Sr(OH)2"
      ],
      "class": "strong-diprotic-base",
      "pKb": [
        null
      ],
      "basicSites": 2,
      "conjugateAcid": "water",
      "source": "crc97",
      "note": "Strong base giving two moles of hydroxide per mole."
    },
    {
      "id": "ammonia",
      "name": "Ammonia",
      "formula": "NH3",
      "aliases": [
        "ammonia",
        "NH3",
        "ammonium hydroxide",
        "NH4OH"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        4.75
      ],
      "basicSites": 1,
      "conjugateAcid": "ammonium ion",
      "source": "crc97"
    },
    {
      "id": "methylamine",
      "name": "Methylamine",
      "formula": "CH3NH2",
      "aliases": [
        "methylamine",
        "CH3NH2",
        "CH3NH3"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        3.36
      ],
      "basicSites": 1,
      "conjugateAcid": "methylammonium ion",
      "source": "crc97"
    },
    {
      "id": "ethylamine",
      "name": "Ethylamine",
      "formula": "C2H5NH2",
      "aliases": [
        "ethylamine",
        "C2H5NH2",
        "C2H5NH3"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        3.25
      ],
      "basicSites": 1,
      "conjugateAcid": "ethylammonium ion",
      "source": "crc97"
    },
    {
      "id": "dimethylamine",
      "name": "Dimethylamine",
      "formula": "(CH3)2NH",
      "aliases": [
        "dimethylamine",
        "(CH3)2NH"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        3.27
      ],
      "basicSites": 1,
      "conjugateAcid": "dimethylammonium ion",
      "source": "crc97"
    },
    {
      "id": "trimethylamine",
      "name": "Trimethylamine",
      "formula": "(CH3)3N",
      "aliases": [
        "trimethylamine",
        "(CH3)3N"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        4.19
      ],
      "basicSites": 1,
      "conjugateAcid": "trimethylammonium ion",
      "source": "crc97"
    },
    {
      "id": "pyridine",
      "name": "Pyridine",
      "formula": "C5H5N",
      "aliases": [
        "pyridine",
        "C5H5N",
        "C5H6N"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        8.77
      ],
      "basicSites": 1,
      "conjugateAcid": "pyridinium ion",
      "source": "crc97"
    },
    {
      "id": "aniline",
      "name": "Aniline",
      "formula": "C6H5NH2",
      "aliases": [
        "aniline",
        "C6H5NH2",
        "phenylamine",
        "C6H5NH3"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        9.4
      ],
      "basicSites": 1,
      "conjugateAcid": "anilinium ion",
      "source": "crc97"
    },
    {
      "id": "urea",
      "name": "Urea",
      "formula": "(NH2)2CO",
      "aliases": [
        "urea",
        "(NH2)2CO",
        "CO(NH2)2",
        "carbamide"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        13.89
      ],
      "basicSites": 1,
      "conjugateAcid": "uronium ion",
      "source": "crc97"
    },
    {
      "id": "carbonate",
      "name": "Carbonate ion",
      "formula": "CO3^2-",
      "aliases": [
        "carbonate",
        "CO3^2-",
        "CO3"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        3.67
      ],
      "basicSites": 1,
      "conjugateAcid": "bicarbonate ion",
      "source": "crc97"
    },
    {
      "id": "bicarbonate",
      "name": "Bicarbonate ion",
      "formula": "HCO3-",
      "aliases": [
        "bicarbonate",
        "HCO3-",
        "HCO3",
        "hydrogen carbonate"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        7.65
      ],
      "basicSites": 1,
      "conjugateAcid": "carbonic acid",
      "source": "crc97"
    },
    {
      "id": "acetate",
      "name": "Acetate ion",
      "formula": "CH3COO-",
      "aliases": [
        "acetate",
        "CH3COO-",
        "CH3CO2-",
        "C2H3O2-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        9.255273
      ],
      "basicSites": 1,
      "conjugateAcid": "acetic acid",
      "source": "crc97"
    },
    {
      "id": "phosphate",
      "name": "Phosphate ion",
      "formula": "PO4^3-",
      "aliases": [
        "phosphate",
        "PO4^3-",
        "PO4"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        1.65
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrogen phosphate ion",
      "source": "crc97"
    },
    {
      "id": "hydrogen-phosphate",
      "name": "Hydrogen phosphate ion",
      "formula": "HPO4^2-",
      "aliases": [
        "hydrogen phosphate",
        "HPO4^2-",
        "HPO4"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        6.8
      ],
      "basicSites": 1,
      "conjugateAcid": "dihydrogen phosphate ion",
      "source": "crc97"
    },
    {
      "id": "dihydrogen-phosphate",
      "name": "Dihydrogen phosphate ion",
      "formula": "H2PO4-",
      "aliases": [
        "dihydrogen phosphate",
        "H2PO4-",
        "H2PO4"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        11.85
      ],
      "basicSites": 1,
      "conjugateAcid": "phosphoric acid",
      "source": "crc97"
    },
    {
      "id": "fluoride",
      "name": "Fluoride ion",
      "formula": "F-",
      "aliases": [
        "fluoride",
        "F-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        10.83
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrofluoric acid",
      "source": "crc97"
    },
    {
      "id": "cyanide",
      "name": "Cyanide ion",
      "formula": "CN-",
      "aliases": [
        "cyanide",
        "CN-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        4.79
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrocyanic acid",
      "source": "crc97"
    },
    {
      "id": "hypochlorite",
      "name": "Hypochlorite ion",
      "formula": "ClO-",
      "aliases": [
        "hypochlorite",
        "ClO-",
        "OCl-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        6.48
      ],
      "basicSites": 1,
      "conjugateAcid": "hypochlorous acid",
      "source": "crc97"
    },
    {
      "id": "nitrite",
      "name": "Nitrite ion",
      "formula": "NO2-",
      "aliases": [
        "nitrite",
        "NO2-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        10.65
      ],
      "basicSites": 1,
      "conjugateAcid": "nitrous acid",
      "source": "crc97"
    },
    {
      "id": "formate",
      "name": "Formate ion",
      "formula": "HCOO-",
      "aliases": [
        "formate",
        "HCOO-",
        "HCO2-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        10.25
      ],
      "basicSites": 1,
      "conjugateAcid": "formic acid",
      "source": "crc97"
    },
    {
      "id": "benzoate",
      "name": "Benzoate ion",
      "formula": "C6H5COO-",
      "aliases": [
        "benzoate",
        "C6H5COO-",
        "C6H5CO2-"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        9.8
      ],
      "basicSites": 1,
      "conjugateAcid": "benzoic acid",
      "source": "crc97"
    },
    {
      "id": "sulfite",
      "name": "Sulfite ion",
      "formula": "SO3^2-",
      "aliases": [
        "sulfite",
        "SO3^2-",
        "SO3"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        6.8
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrogensulfite ion",
      "source": "crc97"
    },
    {
      "id": "oxalate",
      "name": "Oxalate ion",
      "formula": "C2O4^2-",
      "aliases": [
        "oxalate",
        "C2O4^2-",
        "C2O4"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        9.81
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrogen oxalate ion",
      "source": "crc97"
    },
    {
      "id": "citrate",
      "name": "Citrate ion",
      "formula": "C6H5O7^3-",
      "aliases": [
        "citrate",
        "C6H5O7^3-",
        "C6H5O7"
      ],
      "class": "weak-monoprotic",
      "pKb": [
        7.6
      ],
      "basicSites": 1,
      "conjugateAcid": "hydrogen citrate ion",
      "source": "crc97"
    }
  ],
  "indicators": [
    {
      "id": "methyl-violet",
      "name": "Methyl violet",
      "aliases": [
        "methyl violet",
        "methyl-violet"
      ],
      "range": [
        0.0,
        1.6
      ],
      "pKa": 0.8,
      "acidColor": {
        "name": "yellow",
        "hex": "#FFD700",
        "rgb": [
          255,
          215,
          0
        ]
      },
      "baseColor": {
        "name": "violet",
        "hex": "#7B2D8E",
        "rgb": [
          123,
          45,
          142
        ]
      },
      "source": "vogel"
    },
    {
      "id": "thymol-blue-acid",
      "name": "Thymol blue (acid range)",
      "aliases": [
        "thymol blue",
        "thymol-blue-acid"
      ],
      "range": [
        1.2,
        2.8
      ],
      "pKa": 2.0,
      "acidColor": {
        "name": "red",
        "hex": "#E32636",
        "rgb": [
          227,
          38,
          54
        ]
      },
      "baseColor": {
        "name": "yellow",
        "hex": "#FFD700",
        "rgb": [
          255,
          215,
          0
        ]
      },
      "source": "vogel",
      "note": "First transition range of thymol blue; a second range is listed separately."
    },
    {
      "id": "methyl-orange",
      "name": "Methyl orange",
      "aliases": [
        "methyl orange",
        "methyl-orange"
      ],
      "range": [
        3.1,
        4.4
      ],
      "pKa": 3.75,
      "acidColor": {
        "name": "red",
        "hex": "#E32636",
        "rgb": [
          227,
          38,
          54
        ]
      },
      "baseColor": {
        "name": "yellow",
        "hex": "#FFC000",
        "rgb": [
          255,
          192,
          0
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "bromophenol-blue",
      "name": "Bromophenol blue",
      "aliases": [
        "bromophenol blue",
        "bromophenol-blue"
      ],
      "range": [
        3.0,
        4.6
      ],
      "pKa": 3.8,
      "acidColor": {
        "name": "yellow",
        "hex": "#FFE135",
        "rgb": [
          255,
          225,
          53
        ]
      },
      "baseColor": {
        "name": "blue-violet",
        "hex": "#5B3A9E",
        "rgb": [
          91,
          58,
          158
        ]
      },
      "source": "vogel"
    },
    {
      "id": "bromocresol-green",
      "name": "Bromocresol green",
      "aliases": [
        "bromocresol green",
        "bromocresol-green"
      ],
      "range": [
        3.8,
        5.4
      ],
      "pKa": 4.6,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "blue-green",
        "hex": "#1E8F6B",
        "rgb": [
          30,
          143,
          107
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "methyl-red",
      "name": "Methyl red",
      "aliases": [
        "methyl red",
        "methyl-red"
      ],
      "range": [
        4.4,
        6.2
      ],
      "pKa": 5.3,
      "acidColor": {
        "name": "red",
        "hex": "#D92121",
        "rgb": [
          217,
          33,
          33
        ]
      },
      "baseColor": {
        "name": "yellow",
        "hex": "#FFE135",
        "rgb": [
          255,
          225,
          53
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "litmus",
      "name": "Litmus",
      "aliases": [
        "litmus"
      ],
      "range": [
        4.5,
        8.3
      ],
      "pKa": 6.4,
      "acidColor": {
        "name": "red",
        "hex": "#D9534F",
        "rgb": [
          217,
          83,
          79
        ]
      },
      "baseColor": {
        "name": "blue",
        "hex": "#3B6FB6",
        "rgb": [
          59,
          111,
          182
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "bromocresol-purple",
      "name": "Bromocresol purple",
      "aliases": [
        "bromocresol purple",
        "bromocresol-purple"
      ],
      "range": [
        5.2,
        6.8
      ],
      "pKa": 6.0,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "purple",
        "hex": "#8B3A9E",
        "rgb": [
          139,
          58,
          158
        ]
      },
      "source": "vogel"
    },
    {
      "id": "bromothymol-blue",
      "name": "Bromothymol blue",
      "aliases": [
        "bromothymol blue",
        "bromothymol-blue"
      ],
      "range": [
        6.0,
        7.6
      ],
      "pKa": 6.8,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "blue",
        "hex": "#1E78C8",
        "rgb": [
          30,
          120,
          200
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "phenol-red",
      "name": "Phenol red",
      "aliases": [
        "phenol red",
        "phenol-red"
      ],
      "range": [
        6.8,
        8.2
      ],
      "pKa": 7.5,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "red",
        "hex": "#E0215A",
        "rgb": [
          224,
          33,
          90
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "cresol-red",
      "name": "Cresol red",
      "aliases": [
        "cresol red",
        "cresol-red"
      ],
      "range": [
        7.2,
        8.8
      ],
      "pKa": 8.0,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "red-purple",
        "hex": "#C71585",
        "rgb": [
          199,
          21,
          133
        ]
      },
      "source": "vogel"
    },
    {
      "id": "m-cresol-purple",
      "name": "m-Cresol purple",
      "aliases": [
        "m-cresol purple",
        "m-cresol-purple",
        "metacresol purple"
      ],
      "range": [
        7.4,
        9.0
      ],
      "pKa": 8.2,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "purple",
        "hex": "#8B3A9E",
        "rgb": [
          139,
          58,
          158
        ]
      },
      "source": "vogel"
    },
    {
      "id": "thymol-blue-base",
      "name": "Thymol blue (base range)",
      "aliases": [
        "thymol-blue-base"
      ],
      "range": [
        8.0,
        9.6
      ],
      "pKa": 8.8,
      "acidColor": {
        "name": "yellow",
        "hex": "#FFD700",
        "rgb": [
          255,
          215,
          0
        ]
      },
      "baseColor": {
        "name": "blue",
        "hex": "#1E78C8",
        "rgb": [
          30,
          120,
          200
        ]
      },
      "source": "vogel"
    },
    {
      "id": "phenolphthalein",
      "name": "Phenolphthalein",
      "aliases": [
        "phenolphthalein"
      ],
      "range": [
        8.3,
        10.0
      ],
      "pKa": 9.15,
      "acidColor": {
        "name": "colorless",
        "hex": "#FFFFFF",
        "rgb": [
          255,
          255,
          255
        ]
      },
      "baseColor": {
        "name": "pink",
        "hex": "#F2278E",
        "rgb": [
          242,
          39,
          142
        ]
      },
      "source": "vogel",
      "common": true
    },
    {
      "id": "thymolphthalein",
      "name": "Thymolphthalein",
      "aliases": [
        "thymolphthalein"
      ],
      "range": [
        9.4,
        10.6
      ],
      "pKa": 10.0,
      "acidColor": {
        "name": "colorless",
        "hex": "#FFFFFF",
        "rgb": [
          255,
          255,
          255
        ]
      },
      "baseColor": {
        "name": "blue",
        "hex": "#1E5AA8",
        "rgb": [
          30,
          90,
          168
        ]
      },
      "source": "vogel"
    },
    {
      "id": "alizarin-yellow-r",
      "name": "Alizarin yellow R",
      "aliases": [
        "alizarin yellow R",
        "alizarin-yellow-r",
        "alizarin yellow"
      ],
      "range": [
        10.1,
        12.0
      ],
      "pKa": 11.05,
      "acidColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "baseColor": {
        "name": "red",
        "hex": "#D92121",
        "rgb": [
          217,
          33,
          33
        ]
      },
      "source": "vogel"
    },
    {
      "id": "indigo-carmine",
      "name": "Indigo carmine",
      "aliases": [
        "indigo carmine",
        "indigo-carmine"
      ],
      "range": [
        11.4,
        13.0
      ],
      "pKa": 12.2,
      "acidColor": {
        "name": "blue",
        "hex": "#2B4F9E",
        "rgb": [
          43,
          79,
          158
        ]
      },
      "baseColor": {
        "name": "yellow",
        "hex": "#F2E205",
        "rgb": [
          242,
          226,
          5
        ]
      },
      "source": "vogel"
    }
  ]
};

export default ACIDS_BASE_DATA;
