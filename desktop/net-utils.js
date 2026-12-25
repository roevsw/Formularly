// Network helpers shared by the Electron main process.
//
// Probing is bounded so a port held by another program, or a listener that
// accepts connections without answering HTTP, can never stall startup.
'use strict';

const net = require('node:net');

function validPort(port) {
  return Number.isInteger(port) && port > 0 && port <= 65535;
}

/**
 * Resolve true when 127.0.0.1:port can be bound; false when another program
 * holds it or the probe does not finish within timeoutMs.
 */
function portIsFree(port, host = '127.0.0.1', timeoutMs = 1000) {
  return new Promise((resolve) => {
    if (!validPort(port)) { resolve(false); return; }
    const server = net.createServer();
    let settled = false;
    let timer = null;
    const finish = (free) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      server.removeAllListeners();
      try { server.close(); } catch { /* already closed */ }
      resolve(free);
    };
    timer = setTimeout(() => finish(false), Math.max(1, timeoutMs));
    server.once('error', () => finish(false));
    server.listen({ port, host, exclusive: true }, () => finish(true));
  });
}

/**
 * Pick the first free port at or above preferred, or 0 when none of the
 * attempts is free (callers can then let the operating system choose).
 */
async function pickPort(preferred, attempts = 40, host = '127.0.0.1', probeTimeoutMs = 500) {
  if (!validPort(preferred)) return 0;
  const start = preferred;
  for (let port = start; port < Math.min(start + attempts, 65536); port += 1) {
    if (await portIsFree(port, host, probeTimeoutMs)) return port;
  }
  return 0;
}

/**
 * Poll url/api/health until it answers ok or the deadline passes. Every probe
 * is raced against its own timer, so a host that never responds cannot hang
 * the loop even when the fetch implementation ignores AbortSignal.
 */
async function waitForHealth(url, options = {}) {
  const {
    timeoutMs = 15000,
    probeTimeoutMs = 1000,
    intervalMs = 250,
    fetchImpl = globalThis.fetch,
  } = options;
  if (typeof fetchImpl !== 'function') return false;
  const deadline = Date.now() + Math.max(0, timeoutMs);
  while (Date.now() < deadline) {
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const remaining = Math.max(1, deadline - Date.now());
    const limit = Math.min(Math.max(1, probeTimeoutMs), remaining);
    let timer = null;
    let probe;
    try {
      probe = Promise.resolve(fetchImpl(url.replace(/\/+$/, '') + '/api/health', controller ? { signal: controller.signal } : {}));
    } catch {
      probe = Promise.resolve({ ok: false });
    }
    const outcome = await Promise.race([
      probe.then((res) => !!(res && res.ok)).catch(() => false),
      new Promise((resolve) => {
        timer = setTimeout(() => {
          try { if (controller) controller.abort(); } catch { /* ignore */ }
          resolve(false);
        }, limit);
      }),
    ]);
    if (timer) clearTimeout(timer);
    if (outcome) return true;
    const pause = Math.min(intervalMs, Math.max(0, deadline - Date.now()));
    if (pause <= 0) break;
    await new Promise((resolve) => setTimeout(resolve, pause));
  }
  return false;
}

module.exports = { portIsFree, pickPort, waitForHealth };
