import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
const source = await readFile(new URL('../config/mihomo/workbench-dns.js', import.meta.url), 'utf8');
const {createDnsSettings} = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'));
let dispose, reply, calls = [], mutations = [], notifications = [];
const model = createDnsSettings({reactive: value => value, ref: value => ({value}),
  onDispose: fn => { dispose = fn; }, translate: value => value,
  notify: {success: value => notifications.push(value), error: value => notifications.push(value)},
  mutate: async value => mutations.push(value),
  client: () => ({get: (path, options) => { calls.push({path, options}); return {json: () => reply()}; }})});
const saved = mode => ({schema: 1, source: 'saved-config', dns: {enable: true, 'enhanced-mode': mode,
  nameserver: ['https://cloudflare-dns.com/dns-query', '172.16.213.102']}});
try {
  reply = async () => saved('redir-host');
  await model.syncFromConfig({mode: 'rule'});
  assert.equal(model.form.enhancedMode, 'redir-host');
  assert.equal(model.form.nameserver, 'https://cloudflare-dns.com/dns-query\n172.16.213.102');
  assert.equal(model.editable.value, false);
  assert.match(model.note.value, /已保存配置/);
  assert.equal(calls[0].path, 'ui/workbench-dns.json');
  assert.equal(calls[0].options.cache, 'no-store');
  await model.save();
  assert.deepEqual(mutations, []);
  assert.deepEqual(notifications, []);

  reply = async () => { throw new Error('backend unavailable'); };
  await model.syncFromConfig({});
  assert.equal(model.form.enhancedMode, 'unknown');
  assert.equal(model.editable.value, false);
  reply = async () => ({dns: {'enhanced-mode': 'fake-ip'}});
  await model.syncFromConfig({});
  assert.equal(model.form.enhancedMode, 'unknown');

  let resolveOld;
  reply = () => new Promise(resolve => { resolveOld = resolve; });
  const old = model.syncFromConfig({});
  reply = async () => saved('redir-host');
  await model.syncFromConfig({});
  resolveOld(saved('fake-ip'));
  await old;
  assert.equal(model.form.enhancedMode, 'redir-host');

  const count = calls.length;
  await model.syncFromConfig({dns: {'enhanced-mode': 'fake-ip', nameserver: ['1.1.1.1'], 'use-hosts': true}});
  assert.equal(calls.length, count);
  assert.equal(model.form.enhancedMode, 'fake-ip');
  assert.equal(model.form.nameserver, '1.1.1.1');
  assert.equal(model.editable.value, true);
  await model.save();
  assert.equal(mutations[0].value['enhanced-mode'], 'fake-ip');

  reply = () => new Promise(resolve => { resolveOld = resolve; });
  const pending = model.syncFromConfig({});
  dispose();
  resolveOld(saved('fake-ip'));
  await pending;
  assert.equal(model.form.enhancedMode, 'unknown');
  console.log('DNS dashboard: saved/native settings, unknown/error, read-only, backend race and disposal passed');
} finally { dispose(); }
