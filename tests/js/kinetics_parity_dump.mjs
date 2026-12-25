/**
 * Runs the shared kinetics acceptance cases through the browser ES module and
 * prints the raw results as JSON. The Python test suite invokes this script to
 * compare the two engines field by field.
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '../..');
const kinetics = await import(pathToFileURL(path.join(root, 'app/js/core/kinetics.js')).href);
const fixture = JSON.parse(fs.readFileSync(path.join(root, 'tests/data/kinetics_cases.json'), 'utf8'));
const results = fixture.cases.map((testCase) => kinetics[testCase.function](testCase.input));
process.stdout.write(JSON.stringify(results));
