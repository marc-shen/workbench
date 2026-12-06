import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';

const source = (await readFile(new URL('../config/mihomo/dashboard-bootstrap.js', import.meta.url), 'utf8'))
  .replace('__WORKBENCH_REVISION__', 'test-revision');
const scope = 'http://127.0.0.1:9090/ui/';
const stored = new Map([['selectedEndpoint', 'keep-me']]);
const removed = [], unregistered = [];
let task, reloads = 0;
const context = {
  URL, console,
  document: {currentScript: {src: scope + 'config.js'}},
  window: {location: {origin: 'http://127.0.0.1:9090', reload: () => { reloads++; }}},
  localStorage: {getItem: key => stored.get(key), setItem: (key, value) => stored.set(key, value)},
  navigator: {
    locks: {request: (key, fn) => { task = fn(); return task; }},
    serviceWorker: {getRegistrations: async () => [
      {scope, unregister: async () => unregistered.push(scope)},
      {scope: 'http://127.0.0.1:9090/other/', unregister: async () => unregistered.push('wrong')},
    ]},
  },
  caches: {keys: async () => ['workbox'], open: async () => ({
    keys: async () => [scope, scope + '_nuxt/old.js', 'http://127.0.0.1:9090/configs',
      'http://127.0.0.1:9090/other/data'].map(url => ({url})),
    delete: async request => removed.push(request.url),
  })},
};
vm.runInNewContext(source, context);
await task;
assert.deepEqual(removed, [scope, scope + '_nuxt/old.js']);
assert.deepEqual(unregistered, [scope]);
assert.equal(stored.get('selectedEndpoint'), 'keep-me');
assert.equal(reloads, 1);
vm.runInNewContext(source, context);
await task;
assert.equal(reloads, 1, 'Must not create a reload loop');
// A repair of the same pinned version still has to evict caches left by an
// intervening upstream update, despite a previous successful migration.
const repaired = source.replace('test-revision', 'repair-revision');
vm.runInNewContext(repaired, context);
await task;
assert.equal(reloads, 2);
assert.equal(stored.get('selectedEndpoint'), 'keep-me');
vm.runInNewContext(repaired, context);
await task;
assert.equal(reloads, 2, 'A repair must also reload only once');
console.log('Cache migration: dashboard-only invalidation, retained settings, and single reload PASS');
