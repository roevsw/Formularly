// Adapter protocol helpers shared by the runner and the command line tools.

export const PROTOCOL_VERSION = 1;

export function validateResponse(response) {
  if (response === null || typeof response !== 'object' || Array.isArray(response)) {
    return { ok: false, reason: 'response must be an object' };
  }
  if (typeof response.ok !== 'boolean') {
    return { ok: false, reason: 'response.ok must be a boolean' };
  }
  if (response.ok) {
    if (!Object.prototype.hasOwnProperty.call(response, 'result')) {
      return { ok: false, reason: 'successful response is missing result' };
    }
    const result = response.result;
    if (result === undefined || result === null) {
      return { ok: false, reason: 'successful response has a null or undefined result' };
    }
    if (typeof result === 'string' && result.trim() === '') {
      return { ok: false, reason: 'successful response has an empty result string' };
    }
    if (typeof result === 'number' && !Number.isFinite(result)) {
      return { ok: false, reason: 'successful response has a non-finite numeric result' };
    }
    if (response.steps !== undefined && !Array.isArray(response.steps)) {
      return { ok: false, reason: 'steps must be an array when present' };
    }
    return { ok: true };
  }
  const err = response.error;
  if (err === null || typeof err !== 'object' || Array.isArray(err)) {
    return { ok: false, reason: 'error response must include an error object' };
  }
  if (typeof err.code !== 'string' || !err.code.trim()) {
    return { ok: false, reason: 'error.code must be a non-empty string' };
  }
  if (typeof err.message !== 'string' || !err.message.trim()) {
    return { ok: false, reason: 'error.message must be a non-empty string' };
  }
  if (err.position !== undefined && (!Number.isInteger(err.position) || err.position < 0)) {
    return { ok: false, reason: 'error.position must be a non-negative integer' };
  }
  return { ok: true };
}

export function pickAdapter(candidate, config = undefined) {
  if (candidate === null || candidate === undefined) return null;
  if (typeof candidate === 'function') {
    if (typeof candidate.createAdapter === 'function') return candidate.createAdapter(config);
    return candidate;
  }
  if (typeof candidate === 'object') {
    if (typeof candidate.invoke === 'function') return candidate;
    if (candidate.default !== undefined) {
      const picked = pickAdapter(candidate.default, config);
      if (picked) return picked;
    }
    if (candidate.adapter !== undefined) {
      const picked = pickAdapter(candidate.adapter, config);
      if (picked) return picked;
    }
    if (typeof candidate.createAdapter === 'function') return pickAdapter(candidate.createAdapter(config));
  }
  return null;
}

export async function invokeAdapter(adapter, request) {
  const fn = typeof adapter === 'function' ? adapter : adapter && typeof adapter.invoke === 'function' ? adapter.invoke.bind(adapter) : null;
  if (!fn) return { protocolError: 'adapter must be a function or expose invoke(request)' };
  let response;
  try {
    response = await fn(request);
  } catch (err) {
    const message = err && err.stack ? err.stack : String(err);
    return { threw: true, message };
  }
  const checked = validateResponse(response);
  if (!checked.ok) return { response, protocolError: checked.reason };
  return { response };
}
