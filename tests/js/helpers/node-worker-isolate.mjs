/**
 * Worker-thread isolate used by the Node plugin sandbox tests. It reuses the
 * browser bootstrap from app/js/core/plugin-isolate.js and provides the small
 * amount of worker plumbing (self.postMessage / self.addEventListener) that
 * the browser worker global has built in.
 */
import { Worker } from 'node:worker_threads';
import { createIsolateScript } from '../../../app/js/core/plugin-isolate.js';

function workerScript() {
  return `
'use strict';
const { parentPort } = require('node:worker_threads');
const listeners = [];
globalThis.self = {
  postMessage: (message) => parentPort.postMessage(message),
  addEventListener: (type, fn) => { if (type === 'message') listeners.push(fn); },
};
parentPort.on('message', (data) => {
  for (const fn of listeners.slice()) fn({ data });
});
// The tests never reach the internet: a fetch the sandbox lets through
// answers here at once with the address it was sent to.
globalThis.fetch = async (input) => {
  const url = typeof input === 'string' ? input : (input && input.url) || String(input);
  return new Response('test-fetch:' + url);
};
${createIsolateScript()}
`;
}

export function createNodeWorkerIsolateFactory() {
  return function nodeWorkerIsolate() {
    const worker = new Worker(workerScript(), { eval: true });
    const listeners = [];
    let terminated = false;
    const emit = (message) => {
      for (const fn of listeners.slice()) fn(message);
    };
    worker.on('message', (data) => emit(data));
    worker.on('error', (error) => {
      emit({ __eqePlugin: 'eqe-plugin-isolate', type: 'error', message: error && error.message ? error.message : String(error) });
    });
    worker.on('exit', (code) => {
      if (!terminated && code !== 0) {
        emit({ __eqePlugin: 'eqe-plugin-isolate', type: 'error', message: `Plugin worker exited with code ${code}` });
      }
    });
    return {
      post(message) { if (!terminated) worker.postMessage(message); },
      onMessage(listener) { listeners.push(listener); },
      terminate() {
        if (terminated) return;
        terminated = true;
        worker.terminate().catch(() => {});
      },
    };
  };
}
