/**
 * Generated from app/data/elements.json by scripts/build_periodic_table_data.py.
 * Do not edit by hand: edit app/data/elements.json and regenerate.
 *
 * ELEMENTS is the element-picker projection (layout, display strings and
 * physical properties); PERIODIC_TABLE_ELEMENTS is the compact projection
 * used by the accessible grid and the Python service.  Both come from the
 * same 118 canonical records.
 */
export const ELEMENTS = [
  {"z": 1, "symbol": "H", "name": "Hydrogen", "weight": 1.008, "weightText": "1.0080", "weightUncertainty": 0.0002, "massNumberOnly": false, "category": "nonmetal", "group": 1, "period": 1, "block": "s", "table": "main", "row": 1, "col": 1, "electronConfiguration": "1s1", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [-1, 1], "state": "gas", "statePredicted": false, "meltingPoint": 13.81, "boilingPoint": 20.28, "density": 8.988e-05, "discovered": "1766"},
  {"z": 2, "symbol": "He", "name": "Helium", "weight": 4.0026, "weightText": "4.0026", "weightUncertainty": 0.0001, "massNumberOnly": false, "category": "noble-gas", "group": 18, "period": 1, "block": "s", "table": "main", "row": 1, "col": 18, "electronConfiguration": "1s2", "configPredicted": false, "electronegativity": null, "oxidationStates": [0], "state": "gas", "statePredicted": false, "meltingPoint": 0.95, "boilingPoint": 4.22, "density": 0.0001785, "discovered": "1868"},
  {"z": 3, "symbol": "Li", "name": "Lithium", "weight": 6.94, "weightText": "6.94", "weightUncertainty": 0.06, "massNumberOnly": false, "category": "alkali-metal", "group": 1, "period": 2, "block": "s", "table": "main", "row": 2, "col": 1, "electronConfiguration": "[He] 2s1", "configPredicted": false, "electronegativity": 0.98, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 453.65, "boilingPoint": 1615.0, "density": 0.534, "discovered": "1817"},
  {"z": 4, "symbol": "Be", "name": "Beryllium", "weight": 9.0122, "weightText": "9.0122", "weightUncertainty": 0.0001, "massNumberOnly": false, "category": "alkaline-earth-metal", "group": 2, "period": 2, "block": "s", "table": "main", "row": 2, "col": 2, "electronConfiguration": "[He] 2s2", "configPredicted": false, "electronegativity": 1.57, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 1560.0, "boilingPoint": 2744.0, "density": 1.85, "discovered": "1798"},
  {"z": 5, "symbol": "B", "name": "Boron", "weight": 10.81, "weightText": "10.81", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "metalloid", "group": 13, "period": 2, "block": "p", "table": "main", "row": 2, "col": 13, "electronConfiguration": "[He] 2s2 2p1", "configPredicted": false, "electronegativity": 2.04, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 2348.0, "boilingPoint": 4273.0, "density": 2.37, "discovered": "1808"},
  {"z": 6, "symbol": "C", "name": "Carbon", "weight": 12.011, "weightText": "12.011", "weightUncertainty": 0.002, "massNumberOnly": false, "category": "nonmetal", "group": 14, "period": 2, "block": "p", "table": "main", "row": 2, "col": 14, "electronConfiguration": "[He] 2s2 2p2", "configPredicted": false, "electronegativity": 2.55, "oxidationStates": [-4, 2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 3823.0, "boilingPoint": 4098.0, "density": 2.267, "discovered": "Ancient"},
  {"z": 7, "symbol": "N", "name": "Nitrogen", "weight": 14.007, "weightText": "14.007", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "nonmetal", "group": 15, "period": 2, "block": "p", "table": "main", "row": 2, "col": 15, "electronConfiguration": "[He] 2s2 2p3", "configPredicted": false, "electronegativity": 3.04, "oxidationStates": [-3, -2, -1, 1, 2, 3, 4, 5], "state": "gas", "statePredicted": false, "meltingPoint": 63.15, "boilingPoint": 77.36, "density": 0.0012506, "discovered": "1772"},
  {"z": 8, "symbol": "O", "name": "Oxygen", "weight": 15.999, "weightText": "15.999", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "nonmetal", "group": 16, "period": 2, "block": "p", "table": "main", "row": 2, "col": 16, "electronConfiguration": "[He] 2s2 2p4", "configPredicted": false, "electronegativity": 3.44, "oxidationStates": [-2, -1, 1, 2], "state": "gas", "statePredicted": false, "meltingPoint": 54.36, "boilingPoint": 90.2, "density": 0.001429, "discovered": "1774"},
  {"z": 9, "symbol": "F", "name": "Fluorine", "weight": 18.998, "weightText": "18.998", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "halogen", "group": 17, "period": 2, "block": "p", "table": "main", "row": 2, "col": 17, "electronConfiguration": "[He] 2s2 2p5", "configPredicted": false, "electronegativity": 3.98, "oxidationStates": [-1], "state": "gas", "statePredicted": false, "meltingPoint": 53.53, "boilingPoint": 85.03, "density": 0.001696, "discovered": "1670"},
  {"z": 10, "symbol": "Ne", "name": "Neon", "weight": 20.18, "weightText": "20.180", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "noble-gas", "group": 18, "period": 2, "block": "p", "table": "main", "row": 2, "col": 18, "electronConfiguration": "[He] 2s2 2p6", "configPredicted": false, "electronegativity": null, "oxidationStates": [0], "state": "gas", "statePredicted": false, "meltingPoint": 24.56, "boilingPoint": 27.07, "density": 0.0008999, "discovered": "1898"},
  {"z": 11, "symbol": "Na", "name": "Sodium", "weight": 22.99, "weightText": "22.990", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "alkali-metal", "group": 1, "period": 3, "block": "s", "table": "main", "row": 3, "col": 1, "electronConfiguration": "[Ne] 3s1", "configPredicted": false, "electronegativity": 0.93, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 370.95, "boilingPoint": 1156.0, "density": 0.97, "discovered": "1807"},
  {"z": 12, "symbol": "Mg", "name": "Magnesium", "weight": 24.305, "weightText": "24.305", "weightUncertainty": 0.002, "massNumberOnly": false, "category": "alkaline-earth-metal", "group": 2, "period": 3, "block": "s", "table": "main", "row": 3, "col": 2, "electronConfiguration": "[Ne] 3s2", "configPredicted": false, "electronegativity": 1.31, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 923.0, "boilingPoint": 1363.0, "density": 1.74, "discovered": "1808"},
  {"z": 13, "symbol": "Al", "name": "Aluminum", "weight": 26.982, "weightText": "26.982", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "post-transition-metal", "group": 13, "period": 3, "block": "p", "table": "main", "row": 3, "col": 13, "electronConfiguration": "[Ne] 3s2 3p1", "configPredicted": false, "electronegativity": 1.61, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 933.437, "boilingPoint": 2792.0, "density": 2.7, "discovered": "Ancient"},
  {"z": 14, "symbol": "Si", "name": "Silicon", "weight": 28.085, "weightText": "28.085", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "metalloid", "group": 14, "period": 3, "block": "p", "table": "main", "row": 3, "col": 14, "electronConfiguration": "[Ne] 3s2 3p2", "configPredicted": false, "electronegativity": 1.9, "oxidationStates": [-4, 2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 1687.0, "boilingPoint": 3538.0, "density": 2.3296, "discovered": "1854"},
  {"z": 15, "symbol": "P", "name": "Phosphorus", "weight": 30.974, "weightText": "30.974", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "nonmetal", "group": 15, "period": 3, "block": "p", "table": "main", "row": 3, "col": 15, "electronConfiguration": "[Ne] 3s2 3p3", "configPredicted": false, "electronegativity": 2.19, "oxidationStates": [-3, 3, 5], "state": "solid", "statePredicted": false, "meltingPoint": 317.3, "boilingPoint": 553.65, "density": 1.82, "discovered": "1669"},
  {"z": 16, "symbol": "S", "name": "Sulfur", "weight": 32.06, "weightText": "32.06", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "nonmetal", "group": 16, "period": 3, "block": "p", "table": "main", "row": 3, "col": 16, "electronConfiguration": "[Ne] 3s2 3p4", "configPredicted": false, "electronegativity": 2.58, "oxidationStates": [-2, 2, 4, 6], "state": "solid", "statePredicted": false, "meltingPoint": 388.36, "boilingPoint": 717.75, "density": 2.067, "discovered": "Ancient"},
  {"z": 17, "symbol": "Cl", "name": "Chlorine", "weight": 35.45, "weightText": "35.45", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "halogen", "group": 17, "period": 3, "block": "p", "table": "main", "row": 3, "col": 17, "electronConfiguration": "[Ne] 3s2 3p5", "configPredicted": false, "electronegativity": 3.16, "oxidationStates": [-1, 1, 3, 5, 7], "state": "gas", "statePredicted": false, "meltingPoint": 171.65, "boilingPoint": 239.11, "density": 0.003214, "discovered": "1774"},
  {"z": 18, "symbol": "Ar", "name": "Argon", "weight": 39.95, "weightText": "39.95", "weightUncertainty": 0.16, "massNumberOnly": false, "category": "noble-gas", "group": 18, "period": 3, "block": "p", "table": "main", "row": 3, "col": 18, "electronConfiguration": "[Ne] 3s2 3p6", "configPredicted": false, "electronegativity": null, "oxidationStates": [0], "state": "gas", "statePredicted": false, "meltingPoint": 83.8, "boilingPoint": 87.3, "density": 0.0017837, "discovered": "1894"},
  {"z": 19, "symbol": "K", "name": "Potassium", "weight": 39.098, "weightText": "39.098", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "alkali-metal", "group": 1, "period": 4, "block": "s", "table": "main", "row": 4, "col": 1, "electronConfiguration": "[Ar] 4s1", "configPredicted": false, "electronegativity": 0.82, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 336.53, "boilingPoint": 1032.0, "density": 0.89, "discovered": "1807"},
  {"z": 20, "symbol": "Ca", "name": "Calcium", "weight": 40.078, "weightText": "40.078", "weightUncertainty": 0.004, "massNumberOnly": false, "category": "alkaline-earth-metal", "group": 2, "period": 4, "block": "s", "table": "main", "row": 4, "col": 2, "electronConfiguration": "[Ar] 4s2", "configPredicted": false, "electronegativity": 1.0, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 1115.0, "boilingPoint": 1757.0, "density": 1.54, "discovered": "Ancient"},
  {"z": 21, "symbol": "Sc", "name": "Scandium", "weight": 44.956, "weightText": "44.956", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 3, "period": 4, "block": "d", "table": "main", "row": 4, "col": 3, "electronConfiguration": "[Ar] 3d1 4s2", "configPredicted": false, "electronegativity": 1.36, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1814.0, "boilingPoint": 3109.0, "density": 2.99, "discovered": "1879"},
  {"z": 22, "symbol": "Ti", "name": "Titanium", "weight": 47.867, "weightText": "47.867", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 4, "period": 4, "block": "d", "table": "main", "row": 4, "col": 4, "electronConfiguration": "[Ar] 3d2 4s2", "configPredicted": false, "electronegativity": 1.54, "oxidationStates": [2, 3, 4], "state": "solid", "statePredicted": false, "meltingPoint": 1941.0, "boilingPoint": 3560.0, "density": 4.5, "discovered": "1791"},
  {"z": 23, "symbol": "V", "name": "Vanadium", "weight": 50.942, "weightText": "50.942", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 5, "period": 4, "block": "d", "table": "main", "row": 4, "col": 5, "electronConfiguration": "[Ar] 3d3 4s2", "configPredicted": false, "electronegativity": 1.63, "oxidationStates": [2, 3, 4, 5], "state": "solid", "statePredicted": false, "meltingPoint": 2183.0, "boilingPoint": 3680.0, "density": 6.0, "discovered": "1801"},
  {"z": 24, "symbol": "Cr", "name": "Chromium", "weight": 51.996, "weightText": "51.996", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 6, "period": 4, "block": "d", "table": "main", "row": 4, "col": 6, "electronConfiguration": "[Ar] 3d5 4s1", "configPredicted": false, "electronegativity": 1.66, "oxidationStates": [2, 3, 6], "state": "solid", "statePredicted": false, "meltingPoint": 2180.0, "boilingPoint": 2944.0, "density": 7.15, "discovered": "1797"},
  {"z": 25, "symbol": "Mn", "name": "Manganese", "weight": 54.938, "weightText": "54.938", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 7, "period": 4, "block": "d", "table": "main", "row": 4, "col": 7, "electronConfiguration": "[Ar] 3d5 4s2", "configPredicted": false, "electronegativity": 1.55, "oxidationStates": [2, 3, 4, 6, 7], "state": "solid", "statePredicted": false, "meltingPoint": 1519.0, "boilingPoint": 2334.0, "density": 7.3, "discovered": "1774"},
  {"z": 26, "symbol": "Fe", "name": "Iron", "weight": 55.845, "weightText": "55.845", "weightUncertainty": 0.002, "massNumberOnly": false, "category": "transition-metal", "group": 8, "period": 4, "block": "d", "table": "main", "row": 4, "col": 8, "electronConfiguration": "[Ar] 3d6 4s2", "configPredicted": false, "electronegativity": 1.83, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1811.0, "boilingPoint": 3134.0, "density": 7.874, "discovered": "Ancient"},
  {"z": 27, "symbol": "Co", "name": "Cobalt", "weight": 58.933, "weightText": "58.933", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 9, "period": 4, "block": "d", "table": "main", "row": 4, "col": 9, "electronConfiguration": "[Ar] 3d7 4s2", "configPredicted": false, "electronegativity": 1.88, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1768.0, "boilingPoint": 3200.0, "density": 8.86, "discovered": "1735"},
  {"z": 28, "symbol": "Ni", "name": "Nickel", "weight": 58.693, "weightText": "58.693", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 10, "period": 4, "block": "d", "table": "main", "row": 4, "col": 10, "electronConfiguration": "[Ar] 3d8 4s2", "configPredicted": false, "electronegativity": 1.91, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1728.0, "boilingPoint": 3186.0, "density": 8.912, "discovered": "1751"},
  {"z": 29, "symbol": "Cu", "name": "Copper", "weight": 63.546, "weightText": "63.546", "weightUncertainty": 0.003, "massNumberOnly": false, "category": "transition-metal", "group": 11, "period": 4, "block": "d", "table": "main", "row": 4, "col": 11, "electronConfiguration": "[Ar] 3d10 4s1", "configPredicted": false, "electronegativity": 1.9, "oxidationStates": [1, 2], "state": "solid", "statePredicted": false, "meltingPoint": 1357.77, "boilingPoint": 2835.0, "density": 8.933, "discovered": "Ancient"},
  {"z": 30, "symbol": "Zn", "name": "Zinc", "weight": 65.38, "weightText": "65.38", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "transition-metal", "group": 12, "period": 4, "block": "d", "table": "main", "row": 4, "col": 12, "electronConfiguration": "[Ar] 3d10 4s2", "configPredicted": false, "electronegativity": 1.65, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 692.68, "boilingPoint": 1180.0, "density": 7.134, "discovered": "1746"},
  {"z": 31, "symbol": "Ga", "name": "Gallium", "weight": 69.723, "weightText": "69.723", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "post-transition-metal", "group": 13, "period": 4, "block": "p", "table": "main", "row": 4, "col": 13, "electronConfiguration": "[Ar] 3d10 4s2 4p1", "configPredicted": false, "electronegativity": 1.81, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 302.91, "boilingPoint": 2477.0, "density": 5.91, "discovered": "1875"},
  {"z": 32, "symbol": "Ge", "name": "Germanium", "weight": 72.63, "weightText": "72.630", "weightUncertainty": 0.008, "massNumberOnly": false, "category": "metalloid", "group": 14, "period": 4, "block": "p", "table": "main", "row": 4, "col": 14, "electronConfiguration": "[Ar] 3d10 4s2 4p2", "configPredicted": false, "electronegativity": 2.01, "oxidationStates": [2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 1211.4, "boilingPoint": 3106.0, "density": 5.323, "discovered": "1886"},
  {"z": 33, "symbol": "As", "name": "Arsenic", "weight": 74.922, "weightText": "74.922", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "metalloid", "group": 15, "period": 4, "block": "p", "table": "main", "row": 4, "col": 15, "electronConfiguration": "[Ar] 3d10 4s2 4p3", "configPredicted": false, "electronegativity": 2.18, "oxidationStates": [-3, 3, 5], "state": "solid", "statePredicted": false, "meltingPoint": 1090.0, "boilingPoint": 887.0, "density": 5.776, "discovered": "Ancient"},
  {"z": 34, "symbol": "Se", "name": "Selenium", "weight": 78.971, "weightText": "78.971", "weightUncertainty": 0.008, "massNumberOnly": false, "category": "nonmetal", "group": 16, "period": 4, "block": "p", "table": "main", "row": 4, "col": 16, "electronConfiguration": "[Ar] 3d10 4s2 4p4", "configPredicted": false, "electronegativity": 2.55, "oxidationStates": [-2, 4, 6], "state": "solid", "statePredicted": false, "meltingPoint": 493.65, "boilingPoint": 958.0, "density": 4.809, "discovered": "1817"},
  {"z": 35, "symbol": "Br", "name": "Bromine", "weight": 79.904, "weightText": "79.904", "weightUncertainty": 0.003, "massNumberOnly": false, "category": "halogen", "group": 17, "period": 4, "block": "p", "table": "main", "row": 4, "col": 17, "electronConfiguration": "[Ar] 3d10 4s2 4p5", "configPredicted": false, "electronegativity": 2.96, "oxidationStates": [-1, 1, 3, 5, 7], "state": "liquid", "statePredicted": false, "meltingPoint": 265.95, "boilingPoint": 331.95, "density": 3.11, "discovered": "1826"},
  {"z": 36, "symbol": "Kr", "name": "Krypton", "weight": 83.798, "weightText": "83.798", "weightUncertainty": 0.002, "massNumberOnly": false, "category": "noble-gas", "group": 18, "period": 4, "block": "p", "table": "main", "row": 4, "col": 18, "electronConfiguration": "[Ar] 3d10 4s2 4p6", "configPredicted": false, "electronegativity": 3.0, "oxidationStates": [0, 2], "state": "gas", "statePredicted": false, "meltingPoint": 115.79, "boilingPoint": 119.93, "density": 0.003733, "discovered": "1898"},
  {"z": 37, "symbol": "Rb", "name": "Rubidium", "weight": 85.468, "weightText": "85.468", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "alkali-metal", "group": 1, "period": 5, "block": "s", "table": "main", "row": 5, "col": 1, "electronConfiguration": "[Kr] 5s1", "configPredicted": false, "electronegativity": 0.82, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 312.46, "boilingPoint": 961.0, "density": 1.53, "discovered": "1861"},
  {"z": 38, "symbol": "Sr", "name": "Strontium", "weight": 87.62, "weightText": "87.62", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "alkaline-earth-metal", "group": 2, "period": 5, "block": "s", "table": "main", "row": 5, "col": 2, "electronConfiguration": "[Kr] 5s2", "configPredicted": false, "electronegativity": 0.95, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 1050.0, "boilingPoint": 1655.0, "density": 2.64, "discovered": "1790"},
  {"z": 39, "symbol": "Y", "name": "Yttrium", "weight": 88.906, "weightText": "88.906", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 3, "period": 5, "block": "d", "table": "main", "row": 5, "col": 3, "electronConfiguration": "[Kr] 4d1 5s2", "configPredicted": false, "electronegativity": 1.22, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1795.0, "boilingPoint": 3618.0, "density": 4.47, "discovered": "1794"},
  {"z": 40, "symbol": "Zr", "name": "Zirconium", "weight": 91.222, "weightText": "91.222", "weightUncertainty": 0.003, "massNumberOnly": false, "category": "transition-metal", "group": 4, "period": 5, "block": "d", "table": "main", "row": 5, "col": 4, "electronConfiguration": "[Kr] 4d2 5s2", "configPredicted": false, "electronegativity": 1.33, "oxidationStates": [4], "state": "solid", "statePredicted": false, "meltingPoint": 2128.0, "boilingPoint": 4682.0, "density": 6.52, "discovered": "1789"},
  {"z": 41, "symbol": "Nb", "name": "Niobium", "weight": 92.906, "weightText": "92.906", "weightUncertainty": 0.001, "massNumberOnly": false, "category": "transition-metal", "group": 5, "period": 5, "block": "d", "table": "main", "row": 5, "col": 5, "electronConfiguration": "[Kr] 4d4 5s1", "configPredicted": false, "electronegativity": 1.6, "oxidationStates": [3, 5], "state": "solid", "statePredicted": false, "meltingPoint": 2750.0, "boilingPoint": 5017.0, "density": 8.57, "discovered": "1801"},
  {"z": 42, "symbol": "Mo", "name": "Molybdenum", "weight": 95.95, "weightText": "95.95", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 6, "period": 5, "block": "d", "table": "main", "row": 5, "col": 6, "electronConfiguration": "[Kr] 4d5 5s1", "configPredicted": false, "electronegativity": 2.16, "oxidationStates": [6], "state": "solid", "statePredicted": false, "meltingPoint": 2896.0, "boilingPoint": 4912.0, "density": 10.2, "discovered": "1778"},
  {"z": 43, "symbol": "Tc", "name": "Technetium", "weight": 98.0, "weightText": "[98]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 7, "period": 5, "block": "d", "table": "main", "row": 5, "col": 7, "electronConfiguration": "[Kr] 4d5 5s2", "configPredicted": false, "electronegativity": 1.9, "oxidationStates": [4, 6, 7], "state": "solid", "statePredicted": false, "meltingPoint": 2430.0, "boilingPoint": 4538.0, "density": 11.0, "discovered": "1937"},
  {"z": 44, "symbol": "Ru", "name": "Ruthenium", "weight": 101.07, "weightText": "101.07", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "transition-metal", "group": 8, "period": 5, "block": "d", "table": "main", "row": 5, "col": 8, "electronConfiguration": "[Kr] 4d7 5s1", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 2607.0, "boilingPoint": 4423.0, "density": 12.1, "discovered": "1827"},
  {"z": 45, "symbol": "Rh", "name": "Rhodium", "weight": 102.91, "weightText": "102.91", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 9, "period": 5, "block": "d", "table": "main", "row": 5, "col": 9, "electronConfiguration": "[Kr] 4d8 5s1", "configPredicted": false, "electronegativity": 2.28, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 2237.0, "boilingPoint": 3968.0, "density": 12.4, "discovered": "1803"},
  {"z": 46, "symbol": "Pd", "name": "Palladium", "weight": 106.42, "weightText": "106.42", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 10, "period": 5, "block": "d", "table": "main", "row": 5, "col": 10, "electronConfiguration": "[Kr] 4d10", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1828.05, "boilingPoint": 3236.0, "density": 12.0, "discovered": "1803"},
  {"z": 47, "symbol": "Ag", "name": "Silver", "weight": 107.87, "weightText": "107.87", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 11, "period": 5, "block": "d", "table": "main", "row": 5, "col": 11, "electronConfiguration": "[Kr] 4d10 5s1", "configPredicted": false, "electronegativity": 1.93, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 1234.93, "boilingPoint": 2435.0, "density": 10.501, "discovered": "Ancient"},
  {"z": 48, "symbol": "Cd", "name": "Cadmium", "weight": 112.41, "weightText": "112.41", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 12, "period": 5, "block": "d", "table": "main", "row": 5, "col": 12, "electronConfiguration": "[Kr] 4d10 5s2", "configPredicted": false, "electronegativity": 1.69, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 594.22, "boilingPoint": 1040.0, "density": 8.69, "discovered": "1817"},
  {"z": 49, "symbol": "In", "name": "Indium", "weight": 114.82, "weightText": "114.82", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "post-transition-metal", "group": 13, "period": 5, "block": "p", "table": "main", "row": 5, "col": 13, "electronConfiguration": "[Kr] 4d10 5s2 5p1", "configPredicted": false, "electronegativity": 1.78, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 429.75, "boilingPoint": 2345.0, "density": 7.31, "discovered": "1863"},
  {"z": 50, "symbol": "Sn", "name": "Tin", "weight": 118.71, "weightText": "118.71", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "post-transition-metal", "group": 14, "period": 5, "block": "p", "table": "main", "row": 5, "col": 14, "electronConfiguration": "[Kr] 4d10 5s2 5p2", "configPredicted": false, "electronegativity": 1.96, "oxidationStates": [2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 505.08, "boilingPoint": 2875.0, "density": 7.287, "discovered": "Ancient"},
  {"z": 51, "symbol": "Sb", "name": "Antimony", "weight": 121.76, "weightText": "121.76", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "metalloid", "group": 15, "period": 5, "block": "p", "table": "main", "row": 5, "col": 15, "electronConfiguration": "[Kr] 4d10 5s2 5p3", "configPredicted": false, "electronegativity": 2.05, "oxidationStates": [-3, 3, 5], "state": "solid", "statePredicted": false, "meltingPoint": 903.78, "boilingPoint": 1860.0, "density": 6.685, "discovered": "Ancient"},
  {"z": 52, "symbol": "Te", "name": "Tellurium", "weight": 127.6, "weightText": "127.60", "weightUncertainty": 0.03, "massNumberOnly": false, "category": "metalloid", "group": 16, "period": 5, "block": "p", "table": "main", "row": 5, "col": 16, "electronConfiguration": "[Kr] 4d10 5s2 5p4", "configPredicted": false, "electronegativity": 2.1, "oxidationStates": [-2, 4, 6], "state": "solid", "statePredicted": false, "meltingPoint": 722.66, "boilingPoint": 1261.0, "density": 6.232, "discovered": "1782"},
  {"z": 53, "symbol": "I", "name": "Iodine", "weight": 126.9, "weightText": "126.90", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "halogen", "group": 17, "period": 5, "block": "p", "table": "main", "row": 5, "col": 17, "electronConfiguration": "[Kr] 4d10 5s2 5p5", "configPredicted": false, "electronegativity": 2.66, "oxidationStates": [-1, 1, 3, 5, 7], "state": "solid", "statePredicted": false, "meltingPoint": 386.85, "boilingPoint": 457.55, "density": 4.93, "discovered": "1811"},
  {"z": 54, "symbol": "Xe", "name": "Xenon", "weight": 131.29, "weightText": "131.29", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "noble-gas", "group": 18, "period": 5, "block": "p", "table": "main", "row": 5, "col": 18, "electronConfiguration": "[Kr] 4d10 5s2 5p6", "configPredicted": false, "electronegativity": 2.6, "oxidationStates": [0, 2, 4, 6, 8], "state": "gas", "statePredicted": false, "meltingPoint": 161.36, "boilingPoint": 165.03, "density": 0.005887, "discovered": "1898"},
  {"z": 55, "symbol": "Cs", "name": "Cesium", "weight": 132.91, "weightText": "132.91", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "alkali-metal", "group": 1, "period": 6, "block": "s", "table": "main", "row": 6, "col": 1, "electronConfiguration": "[Xe] 6s1", "configPredicted": false, "electronegativity": 0.79, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 301.59, "boilingPoint": 944.0, "density": 1.93, "discovered": "1860"},
  {"z": 56, "symbol": "Ba", "name": "Barium", "weight": 137.33, "weightText": "137.33", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "alkaline-earth-metal", "group": 2, "period": 6, "block": "s", "table": "main", "row": 6, "col": 2, "electronConfiguration": "[Xe] 6s2", "configPredicted": false, "electronegativity": 0.89, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 1000.0, "boilingPoint": 2170.0, "density": 3.62, "discovered": "1808"},
  {"z": 57, "symbol": "La", "name": "Lanthanum", "weight": 138.91, "weightText": "138.91", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 3, "electronConfiguration": "[Xe] 5d1 6s2", "configPredicted": false, "electronegativity": 1.1, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1191.0, "boilingPoint": 3737.0, "density": 6.15, "discovered": "1839"},
  {"z": 58, "symbol": "Ce", "name": "Cerium", "weight": 140.12, "weightText": "140.12", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 4, "electronConfiguration": "[Xe] 4f1 5d1 6s2", "configPredicted": false, "electronegativity": 1.12, "oxidationStates": [3, 4], "state": "solid", "statePredicted": false, "meltingPoint": 1071.0, "boilingPoint": 3697.0, "density": 6.77, "discovered": "1803"},
  {"z": 59, "symbol": "Pr", "name": "Praseodymium", "weight": 140.91, "weightText": "140.91", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 5, "electronConfiguration": "[Xe] 4f3 6s2", "configPredicted": false, "electronegativity": 1.13, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1204.0, "boilingPoint": 3793.0, "density": 6.77, "discovered": "1885"},
  {"z": 60, "symbol": "Nd", "name": "Neodymium", "weight": 144.24, "weightText": "144.24", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 6, "electronConfiguration": "[Xe] 4f4 6s2", "configPredicted": false, "electronegativity": 1.14, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1294.0, "boilingPoint": 3347.0, "density": 7.01, "discovered": "1885"},
  {"z": 61, "symbol": "Pm", "name": "Promethium", "weight": 145.0, "weightText": "[145]", "weightUncertainty": null, "massNumberOnly": true, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 7, "electronConfiguration": "[Xe] 4f5 6s2", "configPredicted": false, "electronegativity": null, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1315.0, "boilingPoint": 3273.0, "density": 7.26, "discovered": "1945"},
  {"z": 62, "symbol": "Sm", "name": "Samarium", "weight": 150.36, "weightText": "150.36", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 8, "electronConfiguration": "[Xe] 4f6 6s2", "configPredicted": false, "electronegativity": 1.17, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1347.0, "boilingPoint": 2067.0, "density": 7.52, "discovered": "1879"},
  {"z": 63, "symbol": "Eu", "name": "Europium", "weight": 151.96, "weightText": "151.96", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 9, "electronConfiguration": "[Xe] 4f7 6s2", "configPredicted": false, "electronegativity": null, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1095.0, "boilingPoint": 1802.0, "density": 5.24, "discovered": "1901"},
  {"z": 64, "symbol": "Gd", "name": "Gadolinium", "weight": 157.25, "weightText": "157.25", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 10, "electronConfiguration": "[Xe] 4f7 5d1 6s2", "configPredicted": false, "electronegativity": 1.2, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1586.0, "boilingPoint": 3546.0, "density": 7.9, "discovered": "1880"},
  {"z": 65, "symbol": "Tb", "name": "Terbium", "weight": 158.93, "weightText": "158.93", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 11, "electronConfiguration": "[Xe] 4f9 6s2", "configPredicted": false, "electronegativity": null, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1629.0, "boilingPoint": 3503.0, "density": 8.23, "discovered": "1843"},
  {"z": 66, "symbol": "Dy", "name": "Dysprosium", "weight": 162.5, "weightText": "162.50", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 12, "electronConfiguration": "[Xe] 4f10 6s2", "configPredicted": false, "electronegativity": 1.22, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1685.0, "boilingPoint": 2840.0, "density": 8.55, "discovered": "1886"},
  {"z": 67, "symbol": "Ho", "name": "Holmium", "weight": 164.93, "weightText": "164.93", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 13, "electronConfiguration": "[Xe] 4f11 6s2", "configPredicted": false, "electronegativity": 1.23, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1747.0, "boilingPoint": 2973.0, "density": 8.8, "discovered": "1878"},
  {"z": 68, "symbol": "Er", "name": "Erbium", "weight": 167.26, "weightText": "167.26", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 14, "electronConfiguration": "[Xe] 4f12 6s2", "configPredicted": false, "electronegativity": 1.24, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1802.0, "boilingPoint": 3141.0, "density": 9.07, "discovered": "1843"},
  {"z": 69, "symbol": "Tm", "name": "Thulium", "weight": 168.93, "weightText": "168.93", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 15, "electronConfiguration": "[Xe] 4f13 6s2", "configPredicted": false, "electronegativity": 1.25, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1818.0, "boilingPoint": 2223.0, "density": 9.32, "discovered": "1879"},
  {"z": 70, "symbol": "Yb", "name": "Ytterbium", "weight": 173.05, "weightText": "173.05", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 16, "electronConfiguration": "[Xe] 4f14 6s2", "configPredicted": false, "electronegativity": null, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1092.0, "boilingPoint": 1469.0, "density": 6.9, "discovered": "1878"},
  {"z": 71, "symbol": "Lu", "name": "Lutetium", "weight": 174.97, "weightText": "174.97", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "lanthanide", "group": null, "period": 6, "block": "f", "table": "lanthanide", "row": 8, "col": 17, "electronConfiguration": "[Xe] 4f14 5d1 6s2", "configPredicted": false, "electronegativity": 1.27, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1936.0, "boilingPoint": 3675.0, "density": 9.84, "discovered": "1907"},
  {"z": 72, "symbol": "Hf", "name": "Hafnium", "weight": 178.49, "weightText": "178.49", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 4, "period": 6, "block": "d", "table": "main", "row": 6, "col": 4, "electronConfiguration": "[Xe] 4f14 5d2 6s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [4], "state": "solid", "statePredicted": false, "meltingPoint": 2506.0, "boilingPoint": 4876.0, "density": 13.3, "discovered": "1923"},
  {"z": 73, "symbol": "Ta", "name": "Tantalum", "weight": 180.95, "weightText": "180.95", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 5, "period": 6, "block": "d", "table": "main", "row": 6, "col": 5, "electronConfiguration": "[Xe] 4f14 5d3 6s2", "configPredicted": false, "electronegativity": 1.5, "oxidationStates": [5], "state": "solid", "statePredicted": false, "meltingPoint": 3290.0, "boilingPoint": 5731.0, "density": 16.4, "discovered": "1802"},
  {"z": 74, "symbol": "W", "name": "Tungsten", "weight": 183.84, "weightText": "183.84", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 6, "period": 6, "block": "d", "table": "main", "row": 6, "col": 6, "electronConfiguration": "[Xe] 4f14 5d4 6s2", "configPredicted": false, "electronegativity": 2.36, "oxidationStates": [6], "state": "solid", "statePredicted": false, "meltingPoint": 3695.0, "boilingPoint": 5828.0, "density": 19.3, "discovered": "1783"},
  {"z": 75, "symbol": "Re", "name": "Rhenium", "weight": 186.21, "weightText": "186.21", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 7, "period": 6, "block": "d", "table": "main", "row": 6, "col": 7, "electronConfiguration": "[Xe] 4f14 5d5 6s2", "configPredicted": false, "electronegativity": 1.9, "oxidationStates": [4, 6, 7], "state": "solid", "statePredicted": false, "meltingPoint": 3459.0, "boilingPoint": 5869.0, "density": 20.8, "discovered": "1925"},
  {"z": 76, "symbol": "Os", "name": "Osmium", "weight": 190.23, "weightText": "190.23", "weightUncertainty": 0.03, "massNumberOnly": false, "category": "transition-metal", "group": 8, "period": 6, "block": "d", "table": "main", "row": 6, "col": 8, "electronConfiguration": "[Xe] 4f14 5d6 6s2", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [3, 4], "state": "solid", "statePredicted": false, "meltingPoint": 3306.0, "boilingPoint": 5285.0, "density": 22.57, "discovered": "1803"},
  {"z": 77, "symbol": "Ir", "name": "Iridium", "weight": 192.22, "weightText": "192.22", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 9, "period": 6, "block": "d", "table": "main", "row": 6, "col": 9, "electronConfiguration": "[Xe] 4f14 5d7 6s2", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [3, 4], "state": "solid", "statePredicted": false, "meltingPoint": 2719.0, "boilingPoint": 4701.0, "density": 22.42, "discovered": "1803"},
  {"z": 78, "symbol": "Pt", "name": "Platinum", "weight": 195.08, "weightText": "195.08", "weightUncertainty": 0.02, "massNumberOnly": false, "category": "transition-metal", "group": 10, "period": 6, "block": "d", "table": "main", "row": 6, "col": 10, "electronConfiguration": "[Xe] 4f14 5d9 6s1", "configPredicted": false, "electronegativity": 2.28, "oxidationStates": [2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 2041.55, "boilingPoint": 4098.0, "density": 21.46, "discovered": "1735"},
  {"z": 79, "symbol": "Au", "name": "Gold", "weight": 196.97, "weightText": "196.97", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 11, "period": 6, "block": "d", "table": "main", "row": 6, "col": 11, "electronConfiguration": "[Xe] 4f14 5d10 6s1", "configPredicted": false, "electronegativity": 2.54, "oxidationStates": [1, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1337.33, "boilingPoint": 3129.0, "density": 19.282, "discovered": "Ancient"},
  {"z": 80, "symbol": "Hg", "name": "Mercury", "weight": 200.59, "weightText": "200.59", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "transition-metal", "group": 12, "period": 6, "block": "d", "table": "main", "row": 6, "col": 12, "electronConfiguration": "[Xe] 4f14 5d10 6s2", "configPredicted": false, "electronegativity": 2.0, "oxidationStates": [1, 2], "state": "liquid", "statePredicted": false, "meltingPoint": 234.32, "boilingPoint": 629.88, "density": 13.5336, "discovered": "Ancient"},
  {"z": 81, "symbol": "Tl", "name": "Thallium", "weight": 204.38, "weightText": "204.38", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "post-transition-metal", "group": 13, "period": 6, "block": "p", "table": "main", "row": 6, "col": 13, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p1", "configPredicted": false, "electronegativity": 1.62, "oxidationStates": [1, 3], "state": "solid", "statePredicted": false, "meltingPoint": 577.0, "boilingPoint": 1746.0, "density": 11.8, "discovered": "1861"},
  {"z": 82, "symbol": "Pb", "name": "Lead", "weight": 207.2, "weightText": "207.2", "weightUncertainty": 1.1, "massNumberOnly": false, "category": "post-transition-metal", "group": 14, "period": 6, "block": "p", "table": "main", "row": 6, "col": 14, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p2", "configPredicted": false, "electronegativity": 2.33, "oxidationStates": [2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 600.61, "boilingPoint": 2022.0, "density": 11.342, "discovered": "Ancient"},
  {"z": 83, "symbol": "Bi", "name": "Bismuth", "weight": 208.98, "weightText": "208.98", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "post-transition-metal", "group": 15, "period": 6, "block": "p", "table": "main", "row": 6, "col": 15, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p3", "configPredicted": false, "electronegativity": 2.02, "oxidationStates": [3, 5], "state": "solid", "statePredicted": false, "meltingPoint": 544.55, "boilingPoint": 1837.0, "density": 9.807, "discovered": "1753"},
  {"z": 84, "symbol": "Po", "name": "Polonium", "weight": 209.0, "weightText": "[209]", "weightUncertainty": null, "massNumberOnly": true, "category": "metalloid", "group": 16, "period": 6, "block": "p", "table": "main", "row": 6, "col": 16, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p4", "configPredicted": false, "electronegativity": 2.0, "oxidationStates": [2, 4], "state": "solid", "statePredicted": false, "meltingPoint": 527.0, "boilingPoint": 1235.0, "density": 9.32, "discovered": "1898"},
  {"z": 85, "symbol": "At", "name": "Astatine", "weight": 210.0, "weightText": "[210]", "weightUncertainty": null, "massNumberOnly": true, "category": "halogen", "group": 17, "period": 6, "block": "p", "table": "main", "row": 6, "col": 17, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p5", "configPredicted": false, "electronegativity": 2.2, "oxidationStates": [-1, 1, 3, 5, 7], "state": "solid", "statePredicted": false, "meltingPoint": 575.0, "boilingPoint": null, "density": 7.0, "discovered": "1940"},
  {"z": 86, "symbol": "Rn", "name": "Radon", "weight": 222.0, "weightText": "[222]", "weightUncertainty": null, "massNumberOnly": true, "category": "noble-gas", "group": 18, "period": 6, "block": "p", "table": "main", "row": 6, "col": 18, "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p6", "configPredicted": false, "electronegativity": null, "oxidationStates": [0, 2], "state": "gas", "statePredicted": false, "meltingPoint": 202.0, "boilingPoint": 211.45, "density": 0.00973, "discovered": "1900"},
  {"z": 87, "symbol": "Fr", "name": "Francium", "weight": 223.0, "weightText": "[223]", "weightUncertainty": null, "massNumberOnly": true, "category": "alkali-metal", "group": 1, "period": 7, "block": "s", "table": "main", "row": 7, "col": 1, "electronConfiguration": "[Rn] 7s1", "configPredicted": false, "electronegativity": 0.7, "oxidationStates": [1], "state": "solid", "statePredicted": false, "meltingPoint": 300.0, "boilingPoint": null, "density": null, "discovered": "1939"},
  {"z": 88, "symbol": "Ra", "name": "Radium", "weight": 226.0, "weightText": "[226]", "weightUncertainty": null, "massNumberOnly": true, "category": "alkaline-earth-metal", "group": 2, "period": 7, "block": "s", "table": "main", "row": 7, "col": 2, "electronConfiguration": "[Rn] 7s2", "configPredicted": false, "electronegativity": 0.9, "oxidationStates": [2], "state": "solid", "statePredicted": false, "meltingPoint": 973.0, "boilingPoint": 1413.0, "density": 5.0, "discovered": "1898"},
  {"z": 89, "symbol": "Ac", "name": "Actinium", "weight": 227.0, "weightText": "[227]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 3, "electronConfiguration": "[Rn] 6d1 7s2", "configPredicted": false, "electronegativity": 1.1, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1324.0, "boilingPoint": 3471.0, "density": 10.07, "discovered": "1899"},
  {"z": 90, "symbol": "Th", "name": "Thorium", "weight": 232.04, "weightText": "232.04", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 4, "electronConfiguration": "[Rn] 6d2 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [4], "state": "solid", "statePredicted": false, "meltingPoint": 2023.0, "boilingPoint": 5061.0, "density": 11.72, "discovered": "1828"},
  {"z": 91, "symbol": "Pa", "name": "Protactinium", "weight": 231.04, "weightText": "231.04", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 5, "electronConfiguration": "[Rn] 5f2 6d1 7s2", "configPredicted": false, "electronegativity": 1.5, "oxidationStates": [4, 5], "state": "solid", "statePredicted": false, "meltingPoint": 1845.0, "boilingPoint": null, "density": 15.37, "discovered": "1913"},
  {"z": 92, "symbol": "U", "name": "Uranium", "weight": 238.03, "weightText": "238.03", "weightUncertainty": 0.01, "massNumberOnly": false, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 6, "electronConfiguration": "[Rn] 5f3 6d1 7s2", "configPredicted": false, "electronegativity": 1.38, "oxidationStates": [3, 4, 5, 6], "state": "solid", "statePredicted": false, "meltingPoint": 1408.0, "boilingPoint": 4404.0, "density": 18.95, "discovered": "1789"},
  {"z": 93, "symbol": "Np", "name": "Neptunium", "weight": 237.0, "weightText": "[237]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 7, "electronConfiguration": "[Rn] 5f4 6d1 7s2", "configPredicted": false, "electronegativity": 1.36, "oxidationStates": [3, 4, 5, 6], "state": "solid", "statePredicted": false, "meltingPoint": 917.0, "boilingPoint": 4175.0, "density": 20.25, "discovered": "1940"},
  {"z": 94, "symbol": "Pu", "name": "Plutonium", "weight": 244.0, "weightText": "[244]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 8, "electronConfiguration": "[Rn] 5f6 7s2", "configPredicted": false, "electronegativity": 1.28, "oxidationStates": [3, 4, 5, 6], "state": "solid", "statePredicted": false, "meltingPoint": 913.0, "boilingPoint": 3501.0, "density": 19.84, "discovered": "1940"},
  {"z": 95, "symbol": "Am", "name": "Americium", "weight": 243.0, "weightText": "[243]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 9, "electronConfiguration": "[Rn] 5f7 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3, 4, 5, 6], "state": "solid", "statePredicted": false, "meltingPoint": 1449.0, "boilingPoint": 2284.0, "density": 13.69, "discovered": "1944"},
  {"z": 96, "symbol": "Cm", "name": "Curium", "weight": 247.0, "weightText": "[247]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 10, "electronConfiguration": "[Rn] 5f7 6d1 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1618.0, "boilingPoint": 3400.0, "density": 13.51, "discovered": "1944"},
  {"z": 97, "symbol": "Bk", "name": "Berkelium", "weight": 247.0, "weightText": "[247]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 11, "electronConfiguration": "[Rn] 5f9 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3, 4], "state": "solid", "statePredicted": false, "meltingPoint": 1323.0, "boilingPoint": null, "density": 14.0, "discovered": "1949"},
  {"z": 98, "symbol": "Cf", "name": "Californium", "weight": 251.0, "weightText": "[251]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 12, "electronConfiguration": "[Rn] 5f10 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1173.0, "boilingPoint": null, "density": null, "discovered": "1950"},
  {"z": 99, "symbol": "Es", "name": "Einsteinium", "weight": 252.0, "weightText": "[252]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 13, "electronConfiguration": "[Rn] 5f11 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1133.0, "boilingPoint": null, "density": null, "discovered": "1952"},
  {"z": 100, "symbol": "Fm", "name": "Fermium", "weight": 257.0, "weightText": "[257]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 14, "electronConfiguration": "[Rn] 5f12 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1800.0, "boilingPoint": null, "density": null, "discovered": "1952"},
  {"z": 101, "symbol": "Md", "name": "Mendelevium", "weight": 258.0, "weightText": "[258]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 15, "electronConfiguration": "[Rn] 5f13 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1100.0, "boilingPoint": null, "density": null, "discovered": "1955"},
  {"z": 102, "symbol": "No", "name": "Nobelium", "weight": 259.0, "weightText": "[259]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 16, "electronConfiguration": "[Rn] 5f14 7s2", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [2, 3], "state": "solid", "statePredicted": false, "meltingPoint": 1100.0, "boilingPoint": null, "density": null, "discovered": "1957"},
  {"z": 103, "symbol": "Lr", "name": "Lawrencium", "weight": 266.0, "weightText": "[266]", "weightUncertainty": null, "massNumberOnly": true, "category": "actinide", "group": null, "period": 7, "block": "f", "table": "actinide", "row": 9, "col": 17, "electronConfiguration": "[Rn] 5f14 7s2 7p1", "configPredicted": false, "electronegativity": 1.3, "oxidationStates": [3], "state": "solid", "statePredicted": false, "meltingPoint": 1900.0, "boilingPoint": null, "density": null, "discovered": "1961"},
  {"z": 104, "symbol": "Rf", "name": "Rutherfordium", "weight": 267.0, "weightText": "[267]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 4, "period": 7, "block": "d", "table": "main", "row": 7, "col": 4, "electronConfiguration": "[Rn] 5f14 6d2 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [4], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1964"},
  {"z": 105, "symbol": "Db", "name": "Dubnium", "weight": 268.0, "weightText": "[268]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 5, "period": 7, "block": "d", "table": "main", "row": 7, "col": 5, "electronConfiguration": "[Rn] 5f14 6d3 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [3, 4, 5], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1967"},
  {"z": 106, "symbol": "Sg", "name": "Seaborgium", "weight": 269.0, "weightText": "[269]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 6, "period": 7, "block": "d", "table": "main", "row": 7, "col": 6, "electronConfiguration": "[Rn] 5f14 6d4 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [0, 3, 4, 5, 6], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1974"},
  {"z": 107, "symbol": "Bh", "name": "Bohrium", "weight": 270.0, "weightText": "[270]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 7, "period": 7, "block": "d", "table": "main", "row": 7, "col": 7, "electronConfiguration": "[Rn] 5f14 6d5 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [3, 4, 5, 7], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1976"},
  {"z": 108, "symbol": "Hs", "name": "Hassium", "weight": 269.0, "weightText": "[269]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 8, "period": 7, "block": "d", "table": "main", "row": 7, "col": 8, "electronConfiguration": "[Rn] 5f14 6d6 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [2, 3, 4, 5, 6, 8], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1984"},
  {"z": 109, "symbol": "Mt", "name": "Meitnerium", "weight": 278.0, "weightText": "[278]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 9, "period": 7, "block": "d", "table": "main", "row": 7, "col": 9, "electronConfiguration": "[Rn] 5f14 6d7 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [1, 3, 4, 6, 8, 9], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1982"},
  {"z": 110, "symbol": "Ds", "name": "Darmstadtium", "weight": 281.0, "weightText": "[281]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 10, "period": 7, "block": "d", "table": "main", "row": 7, "col": 10, "electronConfiguration": "[Rn] 5f14 6d8 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [0, 2, 4, 6, 8], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1994"},
  {"z": 111, "symbol": "Rg", "name": "Roentgenium", "weight": 282.0, "weightText": "[282]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 11, "period": 7, "block": "d", "table": "main", "row": 7, "col": 11, "electronConfiguration": "[Rn] 5f14 6d9 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [-1, 1, 3, 5], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1994"},
  {"z": 112, "symbol": "Cn", "name": "Copernicium", "weight": 285.0, "weightText": "[285]", "weightUncertainty": null, "massNumberOnly": true, "category": "transition-metal", "group": 12, "period": 7, "block": "d", "table": "main", "row": 7, "col": 12, "electronConfiguration": "[Rn] 5f14 6d10 7s2", "configPredicted": true, "electronegativity": null, "oxidationStates": [0, 1, 2], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1996"},
  {"z": 113, "symbol": "Nh", "name": "Nihonium", "weight": 286.0, "weightText": "[286]", "weightUncertainty": null, "massNumberOnly": true, "category": "post-transition-metal", "group": 13, "period": 7, "block": "p", "table": "main", "row": 7, "col": 13, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p1", "configPredicted": true, "electronegativity": null, "oxidationStates": [], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "2004"},
  {"z": 114, "symbol": "Fl", "name": "Flerovium", "weight": 289.0, "weightText": "[289]", "weightUncertainty": null, "massNumberOnly": true, "category": "post-transition-metal", "group": 14, "period": 7, "block": "p", "table": "main", "row": 7, "col": 14, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p2", "configPredicted": true, "electronegativity": null, "oxidationStates": [0, 1, 2, 4, 6], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "1998"},
  {"z": 115, "symbol": "Mc", "name": "Moscovium", "weight": 286.0, "weightText": "[286]", "weightUncertainty": null, "massNumberOnly": true, "category": "post-transition-metal", "group": 15, "period": 7, "block": "p", "table": "main", "row": 7, "col": 15, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p3", "configPredicted": true, "electronegativity": null, "oxidationStates": [1, 3], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "2003"},
  {"z": 116, "symbol": "Lv", "name": "Livermorium", "weight": 293.0, "weightText": "[293]", "weightUncertainty": null, "massNumberOnly": true, "category": "post-transition-metal", "group": 16, "period": 7, "block": "p", "table": "main", "row": 7, "col": 16, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p4", "configPredicted": true, "electronegativity": null, "oxidationStates": [-2, 2, 4], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "2000"},
  {"z": 117, "symbol": "Ts", "name": "Tennessine", "weight": 294.0, "weightText": "[294]", "weightUncertainty": null, "massNumberOnly": true, "category": "halogen", "group": 17, "period": 7, "block": "p", "table": "main", "row": 7, "col": 17, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p5", "configPredicted": true, "electronegativity": null, "oxidationStates": [-1, 1, 3, 5], "state": "solid", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "2010"},
  {"z": 118, "symbol": "Og", "name": "Oganesson", "weight": 295.0, "weightText": "[295]", "weightUncertainty": null, "massNumberOnly": true, "category": "noble-gas", "group": 18, "period": 7, "block": "p", "table": "main", "row": 7, "col": 18, "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p6", "configPredicted": true, "electronegativity": null, "oxidationStates": [-1, 0, 1, 2, 4, 6], "state": "gas", "statePredicted": true, "meltingPoint": null, "boilingPoint": null, "density": null, "discovered": "2006"}
];

export const PERIODIC_TABLE_ELEMENTS = [
  {
    "z": 1,
    "symbol": "H",
    "name": "Hydrogen",
    "atomicWeight": 1.008,
    "atomicWeightText": "1.008",
    "atomicWeightKind": "interval",
    "category": "reactive-nonmetal",
    "group": 1,
    "period": 1,
    "block": "s",
    "electronConfiguration": "1s1",
    "electronegativity": 2.2,
    "oxidationStates": [
      -1,
      1
    ],
    "state": "gas",
    "atomicWeightInterval": [
      1.00784,
      1.00811
    ],
    "aliases": [
      "Hydrogen"
    ]
  },
  {
    "z": 2,
    "symbol": "He",
    "name": "Helium",
    "atomicWeight": 4.0026,
    "atomicWeightText": "4.0026",
    "atomicWeightKind": "standard",
    "category": "noble-gas",
    "group": 18,
    "period": 1,
    "block": "s",
    "electronConfiguration": "1s2",
    "electronegativity": null,
    "oxidationStates": [
      0
    ],
    "state": "gas",
    "aliases": [
      "Helium"
    ]
  },
  {
    "z": 3,
    "symbol": "Li",
    "name": "Lithium",
    "atomicWeight": 6.94,
    "atomicWeightText": "6.94",
    "atomicWeightKind": "interval",
    "category": "alkali-metal",
    "group": 1,
    "period": 2,
    "block": "s",
    "electronConfiguration": "[He] 2s1",
    "electronegativity": 0.98,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "atomicWeightInterval": [
      6.938,
      6.997
    ],
    "aliases": [
      "Lithium"
    ]
  },
  {
    "z": 4,
    "symbol": "Be",
    "name": "Beryllium",
    "atomicWeight": 9.0122,
    "atomicWeightText": "9.0122",
    "atomicWeightKind": "standard",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 2,
    "block": "s",
    "electronConfiguration": "[He] 2s2",
    "electronegativity": 1.57,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Beryllium"
    ]
  },
  {
    "z": 5,
    "symbol": "B",
    "name": "Boron",
    "atomicWeight": 10.81,
    "atomicWeightText": "10.81",
    "atomicWeightKind": "interval",
    "category": "metalloid",
    "group": 13,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p1",
    "electronegativity": 2.04,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "atomicWeightInterval": [
      10.806,
      10.821
    ],
    "aliases": [
      "Boron"
    ]
  },
  {
    "z": 6,
    "symbol": "C",
    "name": "Carbon",
    "atomicWeight": 12.011,
    "atomicWeightText": "12.011",
    "atomicWeightKind": "interval",
    "category": "reactive-nonmetal",
    "group": 14,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p2",
    "electronegativity": 2.55,
    "oxidationStates": [
      -4,
      2,
      4
    ],
    "state": "solid",
    "atomicWeightInterval": [
      12.0096,
      12.0116
    ],
    "aliases": [
      "Carbon"
    ]
  },
  {
    "z": 7,
    "symbol": "N",
    "name": "Nitrogen",
    "atomicWeight": 14.007,
    "atomicWeightText": "14.007",
    "atomicWeightKind": "interval",
    "category": "reactive-nonmetal",
    "group": 15,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p3",
    "electronegativity": 3.04,
    "oxidationStates": [
      -3,
      -2,
      -1,
      1,
      2,
      3,
      4,
      5
    ],
    "state": "gas",
    "atomicWeightInterval": [
      14.00643,
      14.00728
    ],
    "aliases": [
      "Nitrogen"
    ]
  },
  {
    "z": 8,
    "symbol": "O",
    "name": "Oxygen",
    "atomicWeight": 15.999,
    "atomicWeightText": "15.999",
    "atomicWeightKind": "interval",
    "category": "reactive-nonmetal",
    "group": 16,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p4",
    "electronegativity": 3.44,
    "oxidationStates": [
      -2,
      -1,
      1,
      2
    ],
    "state": "gas",
    "atomicWeightInterval": [
      15.99903,
      15.99977
    ],
    "aliases": [
      "Oxygen"
    ]
  },
  {
    "z": 9,
    "symbol": "F",
    "name": "Fluorine",
    "atomicWeight": 18.998,
    "atomicWeightText": "18.998",
    "atomicWeightKind": "standard",
    "category": "halogen",
    "group": 17,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p5",
    "electronegativity": 3.98,
    "oxidationStates": [
      -1
    ],
    "state": "gas",
    "aliases": [
      "Fluorine"
    ]
  },
  {
    "z": 10,
    "symbol": "Ne",
    "name": "Neon",
    "atomicWeight": 20.18,
    "atomicWeightText": "20.180",
    "atomicWeightKind": "standard",
    "category": "noble-gas",
    "group": 18,
    "period": 2,
    "block": "p",
    "electronConfiguration": "[He] 2s2 2p6",
    "electronegativity": null,
    "oxidationStates": [
      0
    ],
    "state": "gas",
    "aliases": [
      "Neon"
    ]
  },
  {
    "z": 11,
    "symbol": "Na",
    "name": "Sodium",
    "atomicWeight": 22.99,
    "atomicWeightText": "22.990",
    "atomicWeightKind": "standard",
    "category": "alkali-metal",
    "group": 1,
    "period": 3,
    "block": "s",
    "electronConfiguration": "[Ne] 3s1",
    "electronegativity": 0.93,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Sodium"
    ]
  },
  {
    "z": 12,
    "symbol": "Mg",
    "name": "Magnesium",
    "atomicWeight": 24.305,
    "atomicWeightText": "24.305",
    "atomicWeightKind": "interval",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 3,
    "block": "s",
    "electronConfiguration": "[Ne] 3s2",
    "electronegativity": 1.31,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "atomicWeightInterval": [
      24.304,
      24.307
    ],
    "aliases": [
      "Magnesium"
    ]
  },
  {
    "z": 13,
    "symbol": "Al",
    "name": "Aluminum",
    "atomicWeight": 26.982,
    "atomicWeightText": "26.982",
    "atomicWeightKind": "standard",
    "category": "post-transition-metal",
    "group": 13,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p1",
    "electronegativity": 1.61,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Aluminium",
      "Aluminum"
    ]
  },
  {
    "z": 14,
    "symbol": "Si",
    "name": "Silicon",
    "atomicWeight": 28.085,
    "atomicWeightText": "28.085",
    "atomicWeightKind": "interval",
    "category": "metalloid",
    "group": 14,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p2",
    "electronegativity": 1.9,
    "oxidationStates": [
      -4,
      2,
      4
    ],
    "state": "solid",
    "atomicWeightInterval": [
      28.084,
      28.086
    ],
    "aliases": [
      "Silicon"
    ]
  },
  {
    "z": 15,
    "symbol": "P",
    "name": "Phosphorus",
    "atomicWeight": 30.974,
    "atomicWeightText": "30.974",
    "atomicWeightKind": "standard",
    "category": "reactive-nonmetal",
    "group": 15,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p3",
    "electronegativity": 2.19,
    "oxidationStates": [
      -3,
      3,
      5
    ],
    "state": "solid",
    "aliases": [
      "Phosphorus"
    ]
  },
  {
    "z": 16,
    "symbol": "S",
    "name": "Sulfur",
    "atomicWeight": 32.06,
    "atomicWeightText": "32.06",
    "atomicWeightKind": "interval",
    "category": "reactive-nonmetal",
    "group": 16,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p4",
    "electronegativity": 2.58,
    "oxidationStates": [
      -2,
      2,
      4,
      6
    ],
    "state": "solid",
    "atomicWeightInterval": [
      32.059,
      32.076
    ],
    "aliases": [
      "Sulphur",
      "Sulfur"
    ]
  },
  {
    "z": 17,
    "symbol": "Cl",
    "name": "Chlorine",
    "atomicWeight": 35.45,
    "atomicWeightText": "35.45",
    "atomicWeightKind": "interval",
    "category": "halogen",
    "group": 17,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p5",
    "electronegativity": 3.16,
    "oxidationStates": [
      -1,
      1,
      3,
      5,
      7
    ],
    "state": "gas",
    "atomicWeightInterval": [
      35.446,
      35.457
    ],
    "aliases": [
      "Chlorine"
    ]
  },
  {
    "z": 18,
    "symbol": "Ar",
    "name": "Argon",
    "atomicWeight": 39.95,
    "atomicWeightText": "39.95",
    "atomicWeightKind": "interval",
    "category": "noble-gas",
    "group": 18,
    "period": 3,
    "block": "p",
    "electronConfiguration": "[Ne] 3s2 3p6",
    "electronegativity": null,
    "oxidationStates": [
      0
    ],
    "state": "gas",
    "atomicWeightInterval": [
      39.792,
      39.963
    ],
    "aliases": [
      "Argon"
    ]
  },
  {
    "z": 19,
    "symbol": "K",
    "name": "Potassium",
    "atomicWeight": 39.098,
    "atomicWeightText": "39.098",
    "atomicWeightKind": "standard",
    "category": "alkali-metal",
    "group": 1,
    "period": 4,
    "block": "s",
    "electronConfiguration": "[Ar] 4s1",
    "electronegativity": 0.82,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Potassium"
    ]
  },
  {
    "z": 20,
    "symbol": "Ca",
    "name": "Calcium",
    "atomicWeight": 40.078,
    "atomicWeightText": "40.078",
    "atomicWeightKind": "standard",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 4,
    "block": "s",
    "electronConfiguration": "[Ar] 4s2",
    "electronegativity": 1.0,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Calcium"
    ]
  },
  {
    "z": 21,
    "symbol": "Sc",
    "name": "Scandium",
    "atomicWeight": 44.956,
    "atomicWeightText": "44.956",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 3,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d1 4s2",
    "electronegativity": 1.36,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Scandium"
    ]
  },
  {
    "z": 22,
    "symbol": "Ti",
    "name": "Titanium",
    "atomicWeight": 47.867,
    "atomicWeightText": "47.867",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 4,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d2 4s2",
    "electronegativity": 1.54,
    "oxidationStates": [
      2,
      3,
      4
    ],
    "state": "solid",
    "aliases": [
      "Titanium"
    ]
  },
  {
    "z": 23,
    "symbol": "V",
    "name": "Vanadium",
    "atomicWeight": 50.942,
    "atomicWeightText": "50.942",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 5,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d3 4s2",
    "electronegativity": 1.63,
    "oxidationStates": [
      2,
      3,
      4,
      5
    ],
    "state": "solid",
    "aliases": [
      "Vanadium"
    ]
  },
  {
    "z": 24,
    "symbol": "Cr",
    "name": "Chromium",
    "atomicWeight": 51.996,
    "atomicWeightText": "51.996",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 6,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d5 4s1",
    "electronegativity": 1.66,
    "oxidationStates": [
      2,
      3,
      6
    ],
    "state": "solid",
    "aliases": [
      "Chromium"
    ]
  },
  {
    "z": 25,
    "symbol": "Mn",
    "name": "Manganese",
    "atomicWeight": 54.938,
    "atomicWeightText": "54.938",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 7,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d5 4s2",
    "electronegativity": 1.55,
    "oxidationStates": [
      2,
      3,
      4,
      6,
      7
    ],
    "state": "solid",
    "aliases": [
      "Manganese"
    ]
  },
  {
    "z": 26,
    "symbol": "Fe",
    "name": "Iron",
    "atomicWeight": 55.845,
    "atomicWeightText": "55.845",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 8,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d6 4s2",
    "electronegativity": 1.83,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Iron"
    ]
  },
  {
    "z": 27,
    "symbol": "Co",
    "name": "Cobalt",
    "atomicWeight": 58.933,
    "atomicWeightText": "58.933",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 9,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d7 4s2",
    "electronegativity": 1.88,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Cobalt"
    ]
  },
  {
    "z": 28,
    "symbol": "Ni",
    "name": "Nickel",
    "atomicWeight": 58.693,
    "atomicWeightText": "58.693",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 10,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d8 4s2",
    "electronegativity": 1.91,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Nickel"
    ]
  },
  {
    "z": 29,
    "symbol": "Cu",
    "name": "Copper",
    "atomicWeight": 63.546,
    "atomicWeightText": "63.546",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 11,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d10 4s1",
    "electronegativity": 1.9,
    "oxidationStates": [
      1,
      2
    ],
    "state": "solid",
    "aliases": [
      "Copper"
    ]
  },
  {
    "z": 30,
    "symbol": "Zn",
    "name": "Zinc",
    "atomicWeight": 65.38,
    "atomicWeightText": "65.38",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 12,
    "period": 4,
    "block": "d",
    "electronConfiguration": "[Ar] 3d10 4s2",
    "electronegativity": 1.65,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Zinc"
    ]
  },
  {
    "z": 31,
    "symbol": "Ga",
    "name": "Gallium",
    "atomicWeight": 69.723,
    "atomicWeightText": "69.723",
    "atomicWeightKind": "standard",
    "category": "post-transition-metal",
    "group": 13,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p1",
    "electronegativity": 1.81,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Gallium"
    ]
  },
  {
    "z": 32,
    "symbol": "Ge",
    "name": "Germanium",
    "atomicWeight": 72.63,
    "atomicWeightText": "72.630",
    "atomicWeightKind": "standard",
    "category": "metalloid",
    "group": 14,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p2",
    "electronegativity": 2.01,
    "oxidationStates": [
      2,
      4
    ],
    "state": "solid",
    "aliases": [
      "Germanium"
    ]
  },
  {
    "z": 33,
    "symbol": "As",
    "name": "Arsenic",
    "atomicWeight": 74.922,
    "atomicWeightText": "74.922",
    "atomicWeightKind": "standard",
    "category": "metalloid",
    "group": 15,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p3",
    "electronegativity": 2.18,
    "oxidationStates": [
      -3,
      3,
      5
    ],
    "state": "solid",
    "aliases": [
      "Arsenic"
    ]
  },
  {
    "z": 34,
    "symbol": "Se",
    "name": "Selenium",
    "atomicWeight": 78.971,
    "atomicWeightText": "78.971",
    "atomicWeightKind": "standard",
    "category": "reactive-nonmetal",
    "group": 16,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p4",
    "electronegativity": 2.55,
    "oxidationStates": [
      -2,
      4,
      6
    ],
    "state": "solid",
    "aliases": [
      "Selenium"
    ]
  },
  {
    "z": 35,
    "symbol": "Br",
    "name": "Bromine",
    "atomicWeight": 79.904,
    "atomicWeightText": "79.904",
    "atomicWeightKind": "interval",
    "category": "halogen",
    "group": 17,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p5",
    "electronegativity": 2.96,
    "oxidationStates": [
      -1,
      1,
      3,
      5,
      7
    ],
    "state": "liquid",
    "atomicWeightInterval": [
      79.901,
      79.907
    ],
    "aliases": [
      "Bromine"
    ]
  },
  {
    "z": 36,
    "symbol": "Kr",
    "name": "Krypton",
    "atomicWeight": 83.798,
    "atomicWeightText": "83.798",
    "atomicWeightKind": "standard",
    "category": "noble-gas",
    "group": 18,
    "period": 4,
    "block": "p",
    "electronConfiguration": "[Ar] 3d10 4s2 4p6",
    "electronegativity": 3.0,
    "oxidationStates": [
      0,
      2
    ],
    "state": "gas",
    "aliases": [
      "Krypton"
    ]
  },
  {
    "z": 37,
    "symbol": "Rb",
    "name": "Rubidium",
    "atomicWeight": 85.468,
    "atomicWeightText": "85.468",
    "atomicWeightKind": "standard",
    "category": "alkali-metal",
    "group": 1,
    "period": 5,
    "block": "s",
    "electronConfiguration": "[Kr] 5s1",
    "electronegativity": 0.82,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Rubidium"
    ]
  },
  {
    "z": 38,
    "symbol": "Sr",
    "name": "Strontium",
    "atomicWeight": 87.62,
    "atomicWeightText": "87.62",
    "atomicWeightKind": "standard",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 5,
    "block": "s",
    "electronConfiguration": "[Kr] 5s2",
    "electronegativity": 0.95,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Strontium"
    ]
  },
  {
    "z": 39,
    "symbol": "Y",
    "name": "Yttrium",
    "atomicWeight": 88.906,
    "atomicWeightText": "88.906",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 3,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d1 5s2",
    "electronegativity": 1.22,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Yttrium"
    ]
  },
  {
    "z": 40,
    "symbol": "Zr",
    "name": "Zirconium",
    "atomicWeight": 91.222,
    "atomicWeightText": "91.222",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 4,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d2 5s2",
    "electronegativity": 1.33,
    "oxidationStates": [
      4
    ],
    "state": "solid",
    "aliases": [
      "Zirconium"
    ]
  },
  {
    "z": 41,
    "symbol": "Nb",
    "name": "Niobium",
    "atomicWeight": 92.906,
    "atomicWeightText": "92.906",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 5,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d4 5s1",
    "electronegativity": 1.6,
    "oxidationStates": [
      3,
      5
    ],
    "state": "solid",
    "aliases": [
      "Niobium"
    ]
  },
  {
    "z": 42,
    "symbol": "Mo",
    "name": "Molybdenum",
    "atomicWeight": 95.95,
    "atomicWeightText": "95.95",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 6,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d5 5s1",
    "electronegativity": 2.16,
    "oxidationStates": [
      6
    ],
    "state": "solid",
    "aliases": [
      "Molybdenum"
    ]
  },
  {
    "z": 43,
    "symbol": "Tc",
    "name": "Technetium",
    "atomicWeight": 98.0,
    "atomicWeightText": "98",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 7,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d5 5s2",
    "electronegativity": 1.9,
    "oxidationStates": [
      4,
      6,
      7
    ],
    "state": "solid",
    "aliases": [
      "Technetium"
    ]
  },
  {
    "z": 44,
    "symbol": "Ru",
    "name": "Ruthenium",
    "atomicWeight": 101.07,
    "atomicWeightText": "101.07",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 8,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d7 5s1",
    "electronegativity": 2.2,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Ruthenium"
    ]
  },
  {
    "z": 45,
    "symbol": "Rh",
    "name": "Rhodium",
    "atomicWeight": 102.91,
    "atomicWeightText": "102.91",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 9,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d8 5s1",
    "electronegativity": 2.28,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Rhodium"
    ]
  },
  {
    "z": 46,
    "symbol": "Pd",
    "name": "Palladium",
    "atomicWeight": 106.42,
    "atomicWeightText": "106.42",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 10,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d10",
    "electronegativity": 2.2,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Palladium"
    ]
  },
  {
    "z": 47,
    "symbol": "Ag",
    "name": "Silver",
    "atomicWeight": 107.87,
    "atomicWeightText": "107.87",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 11,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d10 5s1",
    "electronegativity": 1.93,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Silver"
    ]
  },
  {
    "z": 48,
    "symbol": "Cd",
    "name": "Cadmium",
    "atomicWeight": 112.41,
    "atomicWeightText": "112.41",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 12,
    "period": 5,
    "block": "d",
    "electronConfiguration": "[Kr] 4d10 5s2",
    "electronegativity": 1.69,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Cadmium"
    ]
  },
  {
    "z": 49,
    "symbol": "In",
    "name": "Indium",
    "atomicWeight": 114.82,
    "atomicWeightText": "114.82",
    "atomicWeightKind": "standard",
    "category": "post-transition-metal",
    "group": 13,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p1",
    "electronegativity": 1.78,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Indium"
    ]
  },
  {
    "z": 50,
    "symbol": "Sn",
    "name": "Tin",
    "atomicWeight": 118.71,
    "atomicWeightText": "118.71",
    "atomicWeightKind": "standard",
    "category": "post-transition-metal",
    "group": 14,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p2",
    "electronegativity": 1.96,
    "oxidationStates": [
      2,
      4
    ],
    "state": "solid",
    "aliases": [
      "Tin"
    ]
  },
  {
    "z": 51,
    "symbol": "Sb",
    "name": "Antimony",
    "atomicWeight": 121.76,
    "atomicWeightText": "121.76",
    "atomicWeightKind": "standard",
    "category": "metalloid",
    "group": 15,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p3",
    "electronegativity": 2.05,
    "oxidationStates": [
      -3,
      3,
      5
    ],
    "state": "solid",
    "aliases": [
      "Antimony"
    ]
  },
  {
    "z": 52,
    "symbol": "Te",
    "name": "Tellurium",
    "atomicWeight": 127.6,
    "atomicWeightText": "127.60",
    "atomicWeightKind": "standard",
    "category": "metalloid",
    "group": 16,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p4",
    "electronegativity": 2.1,
    "oxidationStates": [
      -2,
      4,
      6
    ],
    "state": "solid",
    "aliases": [
      "Tellurium"
    ]
  },
  {
    "z": 53,
    "symbol": "I",
    "name": "Iodine",
    "atomicWeight": 126.9,
    "atomicWeightText": "126.90",
    "atomicWeightKind": "standard",
    "category": "halogen",
    "group": 17,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p5",
    "electronegativity": 2.66,
    "oxidationStates": [
      -1,
      1,
      3,
      5,
      7
    ],
    "state": "solid",
    "aliases": [
      "Iodine"
    ]
  },
  {
    "z": 54,
    "symbol": "Xe",
    "name": "Xenon",
    "atomicWeight": 131.29,
    "atomicWeightText": "131.29",
    "atomicWeightKind": "standard",
    "category": "noble-gas",
    "group": 18,
    "period": 5,
    "block": "p",
    "electronConfiguration": "[Kr] 4d10 5s2 5p6",
    "electronegativity": 2.6,
    "oxidationStates": [
      0,
      2,
      4,
      6,
      8
    ],
    "state": "gas",
    "aliases": [
      "Xenon"
    ]
  },
  {
    "z": 55,
    "symbol": "Cs",
    "name": "Cesium",
    "atomicWeight": 132.91,
    "atomicWeightText": "132.91",
    "atomicWeightKind": "standard",
    "category": "alkali-metal",
    "group": 1,
    "period": 6,
    "block": "s",
    "electronConfiguration": "[Xe] 6s1",
    "electronegativity": 0.79,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Caesium",
      "Cesium"
    ]
  },
  {
    "z": 56,
    "symbol": "Ba",
    "name": "Barium",
    "atomicWeight": 137.33,
    "atomicWeightText": "137.33",
    "atomicWeightKind": "standard",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 6,
    "block": "s",
    "electronConfiguration": "[Xe] 6s2",
    "electronegativity": 0.89,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Barium"
    ]
  },
  {
    "z": 57,
    "symbol": "La",
    "name": "Lanthanum",
    "atomicWeight": 138.91,
    "atomicWeightText": "138.91",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 5d1 6s2",
    "electronegativity": 1.1,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Lanthanum"
    ]
  },
  {
    "z": 58,
    "symbol": "Ce",
    "name": "Cerium",
    "atomicWeight": 140.12,
    "atomicWeightText": "140.12",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f1 5d1 6s2",
    "electronegativity": 1.12,
    "oxidationStates": [
      3,
      4
    ],
    "state": "solid",
    "aliases": [
      "Cerium"
    ]
  },
  {
    "z": 59,
    "symbol": "Pr",
    "name": "Praseodymium",
    "atomicWeight": 140.91,
    "atomicWeightText": "140.91",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f3 6s2",
    "electronegativity": 1.13,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Praseodymium"
    ]
  },
  {
    "z": 60,
    "symbol": "Nd",
    "name": "Neodymium",
    "atomicWeight": 144.24,
    "atomicWeightText": "144.24",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f4 6s2",
    "electronegativity": 1.14,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Neodymium"
    ]
  },
  {
    "z": 61,
    "symbol": "Pm",
    "name": "Promethium",
    "atomicWeight": 145.0,
    "atomicWeightText": "145",
    "atomicWeightKind": "mass-number",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f5 6s2",
    "electronegativity": null,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Promethium"
    ]
  },
  {
    "z": 62,
    "symbol": "Sm",
    "name": "Samarium",
    "atomicWeight": 150.36,
    "atomicWeightText": "150.36",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f6 6s2",
    "electronegativity": 1.17,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Samarium"
    ]
  },
  {
    "z": 63,
    "symbol": "Eu",
    "name": "Europium",
    "atomicWeight": 151.96,
    "atomicWeightText": "151.96",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f7 6s2",
    "electronegativity": null,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Europium"
    ]
  },
  {
    "z": 64,
    "symbol": "Gd",
    "name": "Gadolinium",
    "atomicWeight": 157.25,
    "atomicWeightText": "157.25",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f7 5d1 6s2",
    "electronegativity": 1.2,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Gadolinium"
    ]
  },
  {
    "z": 65,
    "symbol": "Tb",
    "name": "Terbium",
    "atomicWeight": 158.93,
    "atomicWeightText": "158.93",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f9 6s2",
    "electronegativity": null,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Terbium"
    ]
  },
  {
    "z": 66,
    "symbol": "Dy",
    "name": "Dysprosium",
    "atomicWeight": 162.5,
    "atomicWeightText": "162.50",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f10 6s2",
    "electronegativity": 1.22,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Dysprosium"
    ]
  },
  {
    "z": 67,
    "symbol": "Ho",
    "name": "Holmium",
    "atomicWeight": 164.93,
    "atomicWeightText": "164.93",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f11 6s2",
    "electronegativity": 1.23,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Holmium"
    ]
  },
  {
    "z": 68,
    "symbol": "Er",
    "name": "Erbium",
    "atomicWeight": 167.26,
    "atomicWeightText": "167.26",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f12 6s2",
    "electronegativity": 1.24,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Erbium"
    ]
  },
  {
    "z": 69,
    "symbol": "Tm",
    "name": "Thulium",
    "atomicWeight": 168.93,
    "atomicWeightText": "168.93",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f13 6s2",
    "electronegativity": 1.25,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Thulium"
    ]
  },
  {
    "z": 70,
    "symbol": "Yb",
    "name": "Ytterbium",
    "atomicWeight": 173.05,
    "atomicWeightText": "173.05",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f14 6s2",
    "electronegativity": null,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Ytterbium"
    ]
  },
  {
    "z": 71,
    "symbol": "Lu",
    "name": "Lutetium",
    "atomicWeight": 174.97,
    "atomicWeightText": "174.97",
    "atomicWeightKind": "standard",
    "category": "lanthanide",
    "group": 3,
    "period": 6,
    "block": "f",
    "electronConfiguration": "[Xe] 4f14 5d1 6s2",
    "electronegativity": 1.27,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Lutetium"
    ]
  },
  {
    "z": 72,
    "symbol": "Hf",
    "name": "Hafnium",
    "atomicWeight": 178.49,
    "atomicWeightText": "178.49",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 4,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d2 6s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      4
    ],
    "state": "solid",
    "aliases": [
      "Hafnium"
    ]
  },
  {
    "z": 73,
    "symbol": "Ta",
    "name": "Tantalum",
    "atomicWeight": 180.95,
    "atomicWeightText": "180.95",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 5,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d3 6s2",
    "electronegativity": 1.5,
    "oxidationStates": [
      5
    ],
    "state": "solid",
    "aliases": [
      "Tantalum"
    ]
  },
  {
    "z": 74,
    "symbol": "W",
    "name": "Tungsten",
    "atomicWeight": 183.84,
    "atomicWeightText": "183.84",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 6,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d4 6s2",
    "electronegativity": 2.36,
    "oxidationStates": [
      6
    ],
    "state": "solid",
    "aliases": [
      "Tungsten",
      "Wolfram"
    ]
  },
  {
    "z": 75,
    "symbol": "Re",
    "name": "Rhenium",
    "atomicWeight": 186.21,
    "atomicWeightText": "186.21",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 7,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d5 6s2",
    "electronegativity": 1.9,
    "oxidationStates": [
      4,
      6,
      7
    ],
    "state": "solid",
    "aliases": [
      "Rhenium"
    ]
  },
  {
    "z": 76,
    "symbol": "Os",
    "name": "Osmium",
    "atomicWeight": 190.23,
    "atomicWeightText": "190.23",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 8,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d6 6s2",
    "electronegativity": 2.2,
    "oxidationStates": [
      3,
      4
    ],
    "state": "solid",
    "aliases": [
      "Osmium"
    ]
  },
  {
    "z": 77,
    "symbol": "Ir",
    "name": "Iridium",
    "atomicWeight": 192.22,
    "atomicWeightText": "192.22",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 9,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d7 6s2",
    "electronegativity": 2.2,
    "oxidationStates": [
      3,
      4
    ],
    "state": "solid",
    "aliases": [
      "Iridium"
    ]
  },
  {
    "z": 78,
    "symbol": "Pt",
    "name": "Platinum",
    "atomicWeight": 195.08,
    "atomicWeightText": "195.08",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 10,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d9 6s1",
    "electronegativity": 2.28,
    "oxidationStates": [
      2,
      4
    ],
    "state": "solid",
    "aliases": [
      "Platinum"
    ]
  },
  {
    "z": 79,
    "symbol": "Au",
    "name": "Gold",
    "atomicWeight": 196.97,
    "atomicWeightText": "196.97",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 11,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d10 6s1",
    "electronegativity": 2.54,
    "oxidationStates": [
      1,
      3
    ],
    "state": "solid",
    "aliases": [
      "Gold"
    ]
  },
  {
    "z": 80,
    "symbol": "Hg",
    "name": "Mercury",
    "atomicWeight": 200.59,
    "atomicWeightText": "200.59",
    "atomicWeightKind": "standard",
    "category": "transition-metal",
    "group": 12,
    "period": 6,
    "block": "d",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2",
    "electronegativity": 2.0,
    "oxidationStates": [
      1,
      2
    ],
    "state": "liquid",
    "aliases": [
      "Mercury"
    ]
  },
  {
    "z": 81,
    "symbol": "Tl",
    "name": "Thallium",
    "atomicWeight": 204.38,
    "atomicWeightText": "204.38",
    "atomicWeightKind": "interval",
    "category": "post-transition-metal",
    "group": 13,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p1",
    "electronegativity": 1.62,
    "oxidationStates": [
      1,
      3
    ],
    "state": "solid",
    "atomicWeightInterval": [
      204.382,
      204.385
    ],
    "aliases": [
      "Thallium"
    ]
  },
  {
    "z": 82,
    "symbol": "Pb",
    "name": "Lead",
    "atomicWeight": 207.2,
    "atomicWeightText": "207.2",
    "atomicWeightKind": "interval",
    "category": "post-transition-metal",
    "group": 14,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p2",
    "electronegativity": 2.33,
    "oxidationStates": [
      2,
      4
    ],
    "state": "solid",
    "atomicWeightInterval": [
      206.14,
      207.94
    ],
    "aliases": [
      "Lead"
    ]
  },
  {
    "z": 83,
    "symbol": "Bi",
    "name": "Bismuth",
    "atomicWeight": 208.98,
    "atomicWeightText": "208.98",
    "atomicWeightKind": "standard",
    "category": "post-transition-metal",
    "group": 15,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p3",
    "electronegativity": 2.02,
    "oxidationStates": [
      3,
      5
    ],
    "state": "solid",
    "aliases": [
      "Bismuth"
    ]
  },
  {
    "z": 84,
    "symbol": "Po",
    "name": "Polonium",
    "atomicWeight": 209.0,
    "atomicWeightText": "209",
    "atomicWeightKind": "mass-number",
    "category": "metalloid",
    "group": 16,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p4",
    "electronegativity": 2.0,
    "oxidationStates": [
      2,
      4
    ],
    "state": "solid",
    "aliases": [
      "Polonium"
    ]
  },
  {
    "z": 85,
    "symbol": "At",
    "name": "Astatine",
    "atomicWeight": 210.0,
    "atomicWeightText": "210",
    "atomicWeightKind": "mass-number",
    "category": "halogen",
    "group": 17,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p5",
    "electronegativity": 2.2,
    "oxidationStates": [
      -1,
      1,
      3,
      5,
      7
    ],
    "state": "solid",
    "aliases": [
      "Astatine"
    ]
  },
  {
    "z": 86,
    "symbol": "Rn",
    "name": "Radon",
    "atomicWeight": 222.0,
    "atomicWeightText": "222",
    "atomicWeightKind": "mass-number",
    "category": "noble-gas",
    "group": 18,
    "period": 6,
    "block": "p",
    "electronConfiguration": "[Xe] 4f14 5d10 6s2 6p6",
    "electronegativity": null,
    "oxidationStates": [
      0,
      2
    ],
    "state": "gas",
    "aliases": [
      "Radon"
    ]
  },
  {
    "z": 87,
    "symbol": "Fr",
    "name": "Francium",
    "atomicWeight": 223.0,
    "atomicWeightText": "223",
    "atomicWeightKind": "mass-number",
    "category": "alkali-metal",
    "group": 1,
    "period": 7,
    "block": "s",
    "electronConfiguration": "[Rn] 7s1",
    "electronegativity": 0.7,
    "oxidationStates": [
      1
    ],
    "state": "solid",
    "aliases": [
      "Francium"
    ]
  },
  {
    "z": 88,
    "symbol": "Ra",
    "name": "Radium",
    "atomicWeight": 226.0,
    "atomicWeightText": "226",
    "atomicWeightKind": "mass-number",
    "category": "alkaline-earth-metal",
    "group": 2,
    "period": 7,
    "block": "s",
    "electronConfiguration": "[Rn] 7s2",
    "electronegativity": 0.9,
    "oxidationStates": [
      2
    ],
    "state": "solid",
    "aliases": [
      "Radium"
    ]
  },
  {
    "z": 89,
    "symbol": "Ac",
    "name": "Actinium",
    "atomicWeight": 227.0,
    "atomicWeightText": "227",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 6d1 7s2",
    "electronegativity": 1.1,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Actinium"
    ]
  },
  {
    "z": 90,
    "symbol": "Th",
    "name": "Thorium",
    "atomicWeight": 232.04,
    "atomicWeightText": "232.04",
    "atomicWeightKind": "standard",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 6d2 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      4
    ],
    "state": "solid",
    "aliases": [
      "Thorium"
    ]
  },
  {
    "z": 91,
    "symbol": "Pa",
    "name": "Protactinium",
    "atomicWeight": 231.04,
    "atomicWeightText": "231.04",
    "atomicWeightKind": "standard",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f2 6d1 7s2",
    "electronegativity": 1.5,
    "oxidationStates": [
      4,
      5
    ],
    "state": "solid",
    "aliases": [
      "Protactinium"
    ]
  },
  {
    "z": 92,
    "symbol": "U",
    "name": "Uranium",
    "atomicWeight": 238.03,
    "atomicWeightText": "238.03",
    "atomicWeightKind": "standard",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f3 6d1 7s2",
    "electronegativity": 1.38,
    "oxidationStates": [
      3,
      4,
      5,
      6
    ],
    "state": "solid",
    "aliases": [
      "Uranium"
    ]
  },
  {
    "z": 93,
    "symbol": "Np",
    "name": "Neptunium",
    "atomicWeight": 237.0,
    "atomicWeightText": "237",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f4 6d1 7s2",
    "electronegativity": 1.36,
    "oxidationStates": [
      3,
      4,
      5,
      6
    ],
    "state": "solid",
    "aliases": [
      "Neptunium"
    ]
  },
  {
    "z": 94,
    "symbol": "Pu",
    "name": "Plutonium",
    "atomicWeight": 244.0,
    "atomicWeightText": "244",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f6 7s2",
    "electronegativity": 1.28,
    "oxidationStates": [
      3,
      4,
      5,
      6
    ],
    "state": "solid",
    "aliases": [
      "Plutonium"
    ]
  },
  {
    "z": 95,
    "symbol": "Am",
    "name": "Americium",
    "atomicWeight": 243.0,
    "atomicWeightText": "243",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f7 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3,
      4,
      5,
      6
    ],
    "state": "solid",
    "aliases": [
      "Americium"
    ]
  },
  {
    "z": 96,
    "symbol": "Cm",
    "name": "Curium",
    "atomicWeight": 247.0,
    "atomicWeightText": "247",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f7 6d1 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Curium"
    ]
  },
  {
    "z": 97,
    "symbol": "Bk",
    "name": "Berkelium",
    "atomicWeight": 247.0,
    "atomicWeightText": "247",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f9 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3,
      4
    ],
    "state": "solid",
    "aliases": [
      "Berkelium"
    ]
  },
  {
    "z": 98,
    "symbol": "Cf",
    "name": "Californium",
    "atomicWeight": 251.0,
    "atomicWeightText": "251",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f10 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Californium"
    ]
  },
  {
    "z": 99,
    "symbol": "Es",
    "name": "Einsteinium",
    "atomicWeight": 252.0,
    "atomicWeightText": "252",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f11 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Einsteinium"
    ]
  },
  {
    "z": 100,
    "symbol": "Fm",
    "name": "Fermium",
    "atomicWeight": 257.0,
    "atomicWeightText": "257",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f12 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Fermium"
    ]
  },
  {
    "z": 101,
    "symbol": "Md",
    "name": "Mendelevium",
    "atomicWeight": 258.0,
    "atomicWeightText": "258",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f13 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Mendelevium"
    ]
  },
  {
    "z": 102,
    "symbol": "No",
    "name": "Nobelium",
    "atomicWeight": 259.0,
    "atomicWeightText": "259",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f14 7s2",
    "electronegativity": 1.3,
    "oxidationStates": [
      2,
      3
    ],
    "state": "solid",
    "aliases": [
      "Nobelium"
    ]
  },
  {
    "z": 103,
    "symbol": "Lr",
    "name": "Lawrencium",
    "atomicWeight": 266.0,
    "atomicWeightText": "266",
    "atomicWeightKind": "mass-number",
    "category": "actinide",
    "group": 3,
    "period": 7,
    "block": "f",
    "electronConfiguration": "[Rn] 5f14 7s2 7p1",
    "electronegativity": 1.3,
    "oxidationStates": [
      3
    ],
    "state": "solid",
    "aliases": [
      "Lawrencium"
    ]
  },
  {
    "z": 104,
    "symbol": "Rf",
    "name": "Rutherfordium",
    "atomicWeight": 267.0,
    "atomicWeightText": "267",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 4,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d2 7s2",
    "electronegativity": null,
    "oxidationStates": [
      4
    ],
    "state": "unknown",
    "aliases": [
      "Rutherfordium"
    ]
  },
  {
    "z": 105,
    "symbol": "Db",
    "name": "Dubnium",
    "atomicWeight": 268.0,
    "atomicWeightText": "268",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 5,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d3 7s2",
    "electronegativity": null,
    "oxidationStates": [
      3,
      4,
      5
    ],
    "state": "unknown",
    "aliases": [
      "Dubnium"
    ]
  },
  {
    "z": 106,
    "symbol": "Sg",
    "name": "Seaborgium",
    "atomicWeight": 269.0,
    "atomicWeightText": "269",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 6,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d4 7s2",
    "electronegativity": null,
    "oxidationStates": [
      0,
      3,
      4,
      5,
      6
    ],
    "state": "unknown",
    "aliases": [
      "Seaborgium"
    ]
  },
  {
    "z": 107,
    "symbol": "Bh",
    "name": "Bohrium",
    "atomicWeight": 270.0,
    "atomicWeightText": "270",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 7,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d5 7s2",
    "electronegativity": null,
    "oxidationStates": [
      3,
      4,
      5,
      7
    ],
    "state": "unknown",
    "aliases": [
      "Bohrium"
    ]
  },
  {
    "z": 108,
    "symbol": "Hs",
    "name": "Hassium",
    "atomicWeight": 269.0,
    "atomicWeightText": "269",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 8,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d6 7s2",
    "electronegativity": null,
    "oxidationStates": [
      2,
      3,
      4,
      5,
      6,
      8
    ],
    "state": "unknown",
    "aliases": [
      "Hassium"
    ]
  },
  {
    "z": 109,
    "symbol": "Mt",
    "name": "Meitnerium",
    "atomicWeight": 278.0,
    "atomicWeightText": "278",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 9,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d7 7s2",
    "electronegativity": null,
    "oxidationStates": [
      1,
      3,
      4,
      6,
      8,
      9
    ],
    "state": "unknown",
    "aliases": [
      "Meitnerium"
    ]
  },
  {
    "z": 110,
    "symbol": "Ds",
    "name": "Darmstadtium",
    "atomicWeight": 281.0,
    "atomicWeightText": "281",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 10,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d8 7s2",
    "electronegativity": null,
    "oxidationStates": [
      0,
      2,
      4,
      6,
      8
    ],
    "state": "unknown",
    "aliases": [
      "Darmstadtium"
    ]
  },
  {
    "z": 111,
    "symbol": "Rg",
    "name": "Roentgenium",
    "atomicWeight": 282.0,
    "atomicWeightText": "282",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 11,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d9 7s2",
    "electronegativity": null,
    "oxidationStates": [
      -1,
      1,
      3,
      5
    ],
    "state": "unknown",
    "aliases": [
      "Roentgenium"
    ]
  },
  {
    "z": 112,
    "symbol": "Cn",
    "name": "Copernicium",
    "atomicWeight": 285.0,
    "atomicWeightText": "285",
    "atomicWeightKind": "mass-number",
    "category": "transition-metal",
    "group": 12,
    "period": 7,
    "block": "d",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2",
    "electronegativity": null,
    "oxidationStates": [
      0,
      1,
      2
    ],
    "state": "unknown",
    "aliases": [
      "Copernicium"
    ]
  },
  {
    "z": 113,
    "symbol": "Nh",
    "name": "Nihonium",
    "atomicWeight": 286.0,
    "atomicWeightText": "286",
    "atomicWeightKind": "mass-number",
    "category": "post-transition-metal",
    "group": 13,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p1",
    "electronegativity": null,
    "oxidationStates": [],
    "state": "unknown",
    "aliases": [
      "Nihonium"
    ]
  },
  {
    "z": 114,
    "symbol": "Fl",
    "name": "Flerovium",
    "atomicWeight": 289.0,
    "atomicWeightText": "289",
    "atomicWeightKind": "mass-number",
    "category": "post-transition-metal",
    "group": 14,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p2",
    "electronegativity": null,
    "oxidationStates": [
      0,
      1,
      2,
      4,
      6
    ],
    "state": "unknown",
    "aliases": [
      "Flerovium"
    ]
  },
  {
    "z": 115,
    "symbol": "Mc",
    "name": "Moscovium",
    "atomicWeight": 286.0,
    "atomicWeightText": "286",
    "atomicWeightKind": "mass-number",
    "category": "post-transition-metal",
    "group": 15,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p3",
    "electronegativity": null,
    "oxidationStates": [
      1,
      3
    ],
    "state": "unknown",
    "aliases": [
      "Moscovium"
    ]
  },
  {
    "z": 116,
    "symbol": "Lv",
    "name": "Livermorium",
    "atomicWeight": 293.0,
    "atomicWeightText": "293",
    "atomicWeightKind": "mass-number",
    "category": "post-transition-metal",
    "group": 16,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p4",
    "electronegativity": null,
    "oxidationStates": [
      -2,
      2,
      4
    ],
    "state": "unknown",
    "aliases": [
      "Livermorium"
    ]
  },
  {
    "z": 117,
    "symbol": "Ts",
    "name": "Tennessine",
    "atomicWeight": 294.0,
    "atomicWeightText": "294",
    "atomicWeightKind": "mass-number",
    "category": "halogen",
    "group": 17,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p5",
    "electronegativity": null,
    "oxidationStates": [
      -1,
      1,
      3,
      5
    ],
    "state": "unknown",
    "aliases": [
      "Tennessine"
    ]
  },
  {
    "z": 118,
    "symbol": "Og",
    "name": "Oganesson",
    "atomicWeight": 295.0,
    "atomicWeightText": "295",
    "atomicWeightKind": "mass-number",
    "category": "noble-gas",
    "group": 18,
    "period": 7,
    "block": "p",
    "electronConfiguration": "[Rn] 5f14 6d10 7s2 7p6",
    "electronegativity": null,
    "oxidationStates": [
      -1,
      0,
      1,
      2,
      4,
      6
    ],
    "state": "unknown",
    "aliases": [
      "Oganesson"
    ]
  }
];

export const PERIODIC_TABLE_META = {
  "title": "Periodic table element data",
  "elementCount": 118,
  "atomicWeights": {
    "source": "IUPAC/CIAAW Standard Atomic Weights 2024 (abridged; based on Atomic Weights 2021, including the 2024 revisions for Gd, Lu and Zr)",
    "year": 2024,
    "url": "https://ciaaw.org/abridged-atomic-weights.htm",
    "fullTableUrl": "https://ciaaw.org/atomic-weights.htm",
    "note": "Values are conventional abridged standard atomic weights in g/mol. atomicWeightInterval records the CIAAW interval for elements whose normal terrestrial isotopic composition varies. Square-bracketed mass numbers are the mass number of the longest-lived known isotope of elements that have no standard atomic weight."
  },
  "electronegativity": {
    "scale": "Pauling",
    "source": "CRC Handbook of Chemistry and Physics; IUPAC periodic table",
    "note": "Null where no accepted value is tabulated; values for the heaviest elements are estimates."
  },
  "electronConfigurations": {
    "source": "NIST Atomic Spectra Database; IUPAC periodic table",
    "note": "Ground-state configurations with a noble-gas core in brackets. Configurations for elements without measured values follow published predictions."
  },
  "oxidationStates": {
    "source": "IUPAC periodic table and CRC Handbook common oxidation states",
    "note": "Frequently observed states; not an exhaustive list. Empty arrays mark elements whose chemistry is not characterised."
  },
  "licence": "MIT (Formularly project). Numeric data compiled from public IUPAC/CIAAW, NIST and CRC sources.",
  "canonicalSource": "app/data/elements.json"
};

export default ELEMENTS;
