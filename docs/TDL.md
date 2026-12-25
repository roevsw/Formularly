# TDL translators

Formularly can interpret translator description files (`.tdl`, Translator
Definition Language) supplied by the user.  Translator files are never
bundled with Formularly: the application reads the files you choose, either
through the export dialog, the command line, the JavaScript module or the
Python service.

## Where translators are loaded

- **Export dialog:** choose **Translator files (.tdl)**, select the
  main output translator together with every file it includes, and pick the
  translator from the **User translators** group.  Download and Copy work the
  same way as for the built-in formats.
- **Command line:** `python -m equation_editor tdl --tdl translator.tdl --from latex --input "x^2+1"`
  (also `python -m equation_editor.tdl` and `node scripts/tdl.mjs`).
- **Python API:** `equation_editor.tdl.load_tdl_file`, `create_tdl_translator`,
  `TDLTranslator.translate_detailed` and `translate_payload`.
- **JavaScript API:** `app/js/core/tdl.js` exports `parseTDL`,
  `inspectTDL`, `createTDLTranslator`, `translateWithTDL` and the error
  classes; `app/js/core/tdl-node.js` adds `loadTDLFile` and
  `createTDLTranslatorFromFile` for Node.js.  The helpers are also re-exported
  from `app/js/core/translators.js`.
- **HTTP API:** `POST /api/tdl/translate` with JSON fields `tdl` (translator
  source), `files` (include map), `format` (`latex`, `mathml`, `ast`/`json`),
  `source` and optional `inline`, `eqn_data`, `filename`.

## Supported rule language

The interpreter executes **output translator** files:

- An optional first line that names the file as an output translator, version 1.0,
  followed by its title, description and language (UTF-8 BOM, CRLF and LF line
  endings are accepted).
- `//` line comments and `/* ... */` block comments.
- `include "file.tdl";` resolved relative to the including file, inside the
  supplied translator directory only.  Include cycles, missing files, absolute
  paths and `..` escapes are reported as errors.
- `var/"Name" = "value";` variables, re-definable after includes, with
  recursive expansion and cycle protection.
- Settings: `escchar`, `sepchar`, `vardelims`, `eqndatachars`, `indent`.
- Rules `name/qualifier/... = "text";`, adjacent string concatenation, word
  rules (`styletype/user1 = mathmode;`) and `error "message";` rules.
- Character rules by code (`char/0x00B1`), by code range
  (`char/0x0030/0x0039/mathmode`) and by style (`mathmode`, `textmode` or a
  quoted named style); fallbacks `defchar`, `defmathchar`, `deftextchar`.
- Template rules for fractions, roots, scripts, n-ary operators, fences,
  accents, over/under constructs, arrows, boxes, strikes, matrices, piles and
  functions, including slot rules (`slot`, `slot/0`, `slot/1`, `slot/1/e`,
  `slot/t`, `slot/p`).
- Rule qualifiers and prefix fallback (`pile/t/l`, `sum/nol`, `sum/b`,
  `int/2/c/nol`, `frac/sl/sm` and so on), bare `#` sequential slots and
  extension for piles with more rows than the rule has placeholders.
- Text escapes: `<escchar>n` newline, `+`/`-` indentation, escaped separator
  and escape character; variable references with `<Name>` (default) or the
  configured `vardelims` pair such as `()`.
- Built-in placeholders `Char`, `CharHex`, `Cmd`, `Desc`, `FullDesc`,
  `EqnData`, `TranslatorName` and `TranslatorFileName`.
- `deftmpl`, `defemb`, `deffunc` and `defchar` fallbacks.  Unsupported
  constructs raise a `TDLError` with the rule key, source file and a readable
  description; nothing fails silently.

Equations are read from the Formularly AST, LaTeX or Presentation MathML;
LaTeX and MathML input use the existing equation parsers.  Output text is
whatever the supplied rules produce, so the same interpreter covers LaTeX,
MathML, HTML and custom text formats.

**Input translator** scripts (a first line naming the file as an input
translator, with `patterns`/`rules`/`outputs` blocks) use a different pattern-matching dialect.
They are recognised and reported explicitly as unsupported rather than being
silently mis-parsed; TeX/MathML input is parsed with the built-in parsers.

## Minimal example

```text
escchar = "@";
var/"open" = "\[";
var/"close" = "\]";

eqn = "<open>#<close>";
eqn/inline = "$#$";
char/0x0061/0x007A = "<Char>";
slot/1 = "#";
slot = "{#}";
slot/t = "#";
frac = "\frac{#1}{#2}";
root/nth = "\sqrt[#2]{#1}";
sup = "^{#2}";
sub = "_{#1}";
deftmpl = error "No rule for <Cmd> in <TranslatorFileName>";
defchar = error "No rule for <FullDesc>";
```

With this file, `x^2 + \frac{a}{b}` becomes `\[x^{2} + \frac{a}{b}\]`.

## CLI reference

```text
python -m equation_editor.tdl --tdl translator.tdl --from latex --input "x^2+1"
python -m equation_editor.tdl --tdl translator.tdl --from ast --input equation.json
python -m equation_editor.tdl --tdl translator.tdl --inspect --json
python -m equation_editor.tdl --tdl translator.tdl --list-rules
python -m equation_editor.tdl --from latex --to mathml --input "\frac{a}{b}"
python -m equation_editor.tdl --from mathml --to latex --input "<math><mfrac><mi>a</mi><mi>b</mi></mfrac></math>"
```

`--input -` reads standard input; `--output` writes a UTF-8 file; `--json`
wraps `{ok, text, warnings, translator}` (or `{ok: false, error, code}`).
Exit status is `0` on success, `2` for command-line usage errors, `3` for a
translator parse/rule error and `1` for other input errors.  The Node.js CLI
`scripts/tdl.mjs` accepts the same options.

## Limits

- Only output translators are executed; input translator pattern scripts are
  reported as unsupported.
- Templates that have no TDL construct of their own (chemistry
  structures, orbital diagrams, Lewis dot structures, phantom boxes) raise
  `unsupported_node` unless a translator explicitly defines a rule for the
  adapter's template name.
- Translator files are treated as data.  Includes are confined to the
  supplied directory/map and never read arbitrary paths.

## Tests

```bash
node --test tests/js/tdl.test.mjs
python3 -m unittest tests.test_tdl -v
```

The shared fixture `tests/fixtures/tdl-cases.json` holds synthetic translator
files and expected outputs used by both suites.  When
`FORMULARLY_TDL_REFERENCE_DIR` points at a directory of translator files, the
optional reference checks run the common LaTeX and MathML translators against
sample equations; the directory is not part of the repository.
