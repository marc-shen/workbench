import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const source = await readFile(new URL('../config/mihomo/workbench-dns.js', import.meta.url), 'utf8');
const {createDnsSnapshot, createDnsSnapshotPanel} = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
let reply, calls = [];
const ref = value => ({value});
const client = () => ({get: (path, options) => { calls.push({path, options}); return {json: () => reply()}; }});
const model = createDnsSnapshot({ref, client});
const saved = mode => ({schema: 1, source: 'saved-config', dns: {enable: true, 'enhanced-mode': mode,
  nameserver: ['https://cloudflare-dns.com/dns-query', '172.16.213.102'], 'nameserver-hidden-count': 1}});
reply = async () => saved('redir-host');
await model.refresh();
assert.deepEqual(model.state.value, {status: 'ready', mode: 'redir-host', enabled: true,
  nameservers: ['https://cloudflare-dns.com/dns-query', '172.16.213.102'], hidden: 1});
assert.equal(calls[0].path, 'ui/workbench-dns.json');
assert.deepEqual(calls[0].options, {cache: 'no-store', retry: 0, timeout: 5000});
reply = async () => ({...saved('fake-ip'), dns: {...saved('fake-ip').dns, enable: false}});
await model.refresh();
assert.equal(model.state.value.mode, 'fake-ip');
assert.equal(model.state.value.enabled, false);

for (const invalid of [null, {}, {dns: saved('fake-ip').dns}, {...saved('fake-ip'), source: 'runtime'},
  saved('invented'), {...saved('redir-host'), dns: {...saved('redir-host').dns, enable: 'true'}},
  {...saved('redir-host'), dns: {...saved('redir-host').dns, nameserver: [123]}},
  {...saved('redir-host'), dns: {...saved('redir-host').dns, 'nameserver-hidden-count': -1}}]) {
  reply = async () => invalid;
  await model.refresh();
  assert.equal(model.state.value.mode, 'unknown');
  assert.equal(model.state.value.status, 'error');
  assert.deepEqual(model.state.value.nameservers, []);
}
reply = async () => { throw new Error('unauthorized or offline'); };
await model.refresh();
assert.equal(model.state.value.mode, 'unknown');

let resolveOld;
reply = () => new Promise(resolve => { resolveOld = resolve; });
const old = model.refresh();
model.invalidate();
reply = async () => saved('redir-host');
await model.refresh();
resolveOld(saved('fake-ip'));
await old;
assert.equal(model.state.value.mode, 'redir-host');
reply = () => new Promise(resolve => { resolveOld = resolve; });
const pending = model.refresh();
model.invalidate();
resolveOld(saved('fake-ip'));
await pending;
assert.equal(model.state.value.mode, 'unknown');

// Exercise component lifecycle cleanup and endpoint changes, including auth.
let getter, watcher, cleanup;
const endpoint = {currentEndpoint: {id: 'one', url: 'https://one.test', secret: 'one-secret'}};
const component = createDnsSnapshotPanel({ref, client, node: (tag, props, children) => ({tag, props, children}),
  endpointStore: () => endpoint, watch: (get, callback, options) => {
    getter = get; watcher = callback;
    assert.equal(options.flush, 'sync');
    assert.equal(options.immediate, true);
    callback(get(), undefined, fn => { cleanup = fn; });
  }});
reply = () => new Promise(resolve => { resolveOld = resolve; });
const render = component.setup();
cleanup();
endpoint.currentEndpoint = {id: 'two', url: 'https://two.test', secret: 'two-secret'};
assert.deepEqual(getter(), ['two', 'https://two.test', 'two-secret']);
reply = async () => saved('redir-host');
watcher(getter(), undefined, fn => { cleanup = fn; });
await Promise.resolve();
resolveOld(saved('fake-ip'));
await Promise.resolve();
assert.match(JSON.stringify(render()), /redir-host/);
assert.doesNotMatch(JSON.stringify(render()), /fake-ip/);
cleanup();
assert.match(JSON.stringify(render()), /unknown/);
console.log('DNS snapshot: validation, errors, read-only rendering, endpoint race and lifecycle cleanup PASS');
