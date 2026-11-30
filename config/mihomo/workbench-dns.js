// Stock Mihomo does not expose DNS in GET/PATCH /configs. Never invent a mode.
export function createDnsSettings({reactive, ref, onDispose, client, notify, translate, mutate}) {
  const form = reactive({enhancedMode: 'unknown', nameserver: '', fallback: '', fakeIpRange: '', useHosts: false});
  const saving = ref(false), editable = ref(false), note = ref('正在读取 DNS 设置…');
  let generation = 0, config;
  const lines = value => Array.isArray(value) ? value.join('\n') : '';
  const list = value => value.split('\n').map(line => line.trim()).filter(Boolean);
  const validMode = mode => ['fake-ip', 'redir-host'].includes(mode);

  async function syncFromConfig(value) {
    config = value;
    const request = ++generation;
    const dns = value?.dns;
    editable.value = false;
    Object.assign(form, {enhancedMode: 'unknown', nameserver: '', fallback: '', fakeIpRange: '', useHosts: false});
    if (validMode(dns?.['enhanced-mode'])) {
      Object.assign(form, {enhancedMode: dns['enhanced-mode'], nameserver: lines(dns.nameserver),
        fallback: lines(dns.fallback), fakeIpRange: dns['fake-ip-range'] || '', useHosts: dns['use-hosts'] ?? false});
      editable.value = true;
      note.value = translate('dnsSettingsNote');
      return;
    }
    note.value = '核心未提供 DNS 设置，正在读取 Workbench 已保存配置…';
    try {
      // Use the selected backend and its existing authentication, not the page origin.
      const saved = await client().get('ui/workbench-dns.json', {cache: 'no-store', retry: 0, timeout: 5000}).json();
      if (request !== generation) return;
      if (saved.schema !== 1 || saved.source !== 'saved-config' || !validMode(saved.dns?.['enhanced-mode'])) {
        throw new Error('Invalid DNS metadata');
      }
      form.enhancedMode = saved.dns['enhanced-mode'];
      form.nameserver = lines(saved.dns.nameserver);
      note.value = '来源：Workbench 已保存配置' + (saved.dns.enable ? '' : '（DNS 未启用）') +
        '。显示增强模式与默认 DNS 列表，其他字段未提供。修改请使用配置文件并重载。' +
        (saved.dns['nameserver-hidden-count'] ? '另有自定义 DNS 地址未公开。' : '');
    } catch {
      if (request !== generation) return;
      note.value = '无法读取 DNS 模式（unknown）。核心未提供 DNS 设置，且 Workbench 配置不可用。';
    }
  }
  function buildPayload() {
    return {'enhanced-mode': form.enhancedMode, nameserver: list(form.nameserver), fallback: list(form.fallback),
      'fake-ip-range': form.fakeIpRange, 'use-hosts': form.useHosts};
  }
  async function save() {
    if (!editable.value) return;
    saving.value = true;
    try {
      await mutate({key: 'dns', value: buildPayload()});
      notify.success(translate('dnsSettingsSaved'));
    } catch (error) {
      notify.error(translate('dnsSettingsSaveFailed'), {description: String(error)});
    } finally { saving.value = false; }
  }
  const timer = setInterval(() => { if (config && !editable.value) void syncFromConfig(config); }, 15000);
  onDispose(() => { ++generation; clearInterval(timer); });
  return {form, saving, editable, note, syncFromConfig, buildPayload, save};
}
