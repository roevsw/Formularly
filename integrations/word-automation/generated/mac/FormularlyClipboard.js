// Formularly clipboard helper for the macOS Office hooks.
// Runs under osascript -l JavaScript. Reads the custom pasteboard type
// org.formularly.equation written by the Formularly application and writes
// the payload (and the picture carriers when present) into the output folder.
// Prints a formularly-word/1 manifest for the calling AppleScript and VBA.

ObjC.import('AppKit');
ObjC.import('Foundation');

function manifestLine(key, value) {
  var text = String(value == null ? '' : value).replace(/[\r\n]+/g, ' ').trim();
  return key + '=' + text;
}

function manifestError(code, message) {
  return ['formularly-word/1', 'ok=0', manifestLine('code', code), manifestLine('error', message)].join('\n') + '\n';
}

function stringFromData(data) {
  if (!data || data.isNil()) return null;
  var text = $.NSString.alloc.initWithDataEncoding(data, $.NSUTF8StringEncoding);
  if (!text || text.isNil()) return null;
  try { return ObjC.unwrap(text); } catch (err) { return null; }
}

function writeString(path, text) {
  var value = $.NSString.alloc.initWithUTF8String(String(text));
  return !!value.writeToFileAtomicallyEncodingError(path, true, $.NSUTF8StringEncoding, null);
}

function writeData(path, data) {
  if (!data || data.isNil()) return false;
  return !!data.writeToFileAtomically(path, true);
}

function readPasteboard(outDir) {
  var pasteboard = $.NSPasteboard.generalPasteboard;
  var payloadData = pasteboard.dataForType('org.formularly.equation');
  if (!payloadData || payloadData.isNil()) {
    return manifestError('not_formularly', 'the pasteboard holds no Formularly equation');
  }
  var text = stringFromData(payloadData);
  var parsed = null;
  try { parsed = JSON.parse(text); } catch (err) { parsed = null; }
  if (!parsed || typeof parsed !== 'object' || typeof parsed.id !== 'string' || !parsed.id) {
    return manifestError('invalid_payload', 'the Formularly pasteboard data is not an equation payload');
  }
  if (!outDir) return manifestError('missing_folder', 'no folder was supplied for the clipboard payload');
  var payloadPath = outDir + '/payload.json';
  if (!writeString(payloadPath, text)) return manifestError('write_failed', 'cannot write the clipboard payload');
  var lines = ['formularly-word/1', 'ok=1'];
  lines.push(manifestLine('payload_json', payloadPath));
  lines.push(manifestLine('id', parsed.id));
  lines.push(manifestLine('kind', parsed.kind || 'inline'));
  lines.push(manifestLine('rev', parsed.rev || 1));
  var png = pasteboard.dataForType('public.png');
  if (png && !png.isNil()) {
    var pngPath = outDir + '/clipboard.png';
    if (writeData(pngPath, png)) lines.push(manifestLine('png', pngPath));
  }
  var svg = pasteboard.dataForType('public.svg-image');
  if (svg && !svg.isNil()) {
    var svgPath = outDir + '/clipboard.svg';
    if (writeData(svgPath, svg)) lines.push(manifestLine('svg', svgPath));
  }
  return lines.join('\n') + '\n';
}

function run(argv) {
  var mode = argv[0] || 'read';
  if (mode === 'read') return readPasteboard(argv[1] || '');
  return manifestError('unknown_mode', 'unsupported clipboard helper mode');
}
