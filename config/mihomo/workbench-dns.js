// Read only the selected backend's Workbench snapshot. Standard Mihomo does
// not expose DNS through GET/PATCH /configs; never infer defaults or save here.
export function createDnsSnapshot({ref, client}) {
  const state = ref({status: 'loading', mode: 'unknown', enabled: null, nameservers: [], hidden: 0});
  let generation = 0;
  const empty = status => ({status, mode: 'unknown', enabled: null, nameservers: [], hidden: 0});
  function invalidate() {
    ++generation;
    state.value = empty('loading');
  }
  async function refresh() {
    const request = ++generation;
    try {
      const saved = await client().get('ui/workbench-dns.json', {
        cache: 'no-store', retry: 0, timeout: 5000,
      }).json();
      if (request !== generation) return;
      const dns = saved?.dns;
      if (saved?.schema !== 1 || saved.source !== 'saved-config' ||
          !['fake-ip', 'redir-host'].includes(dns?.['enhanced-mode']) ||
          typeof dns.enable !== 'boolean' || !Array.isArray(dns.nameserver) ||
          !dns.nameserver.every(value => typeof value === 'string') ||
          !Number.isInteger(dns['nameserver-hidden-count']) || dns['nameserver-hidden-count'] < 0) {
        throw new Error('Invalid DNS snapshot');
      }
      state.value = {status: 'ready', mode: dns['enhanced-mode'], enabled: dns.enable,
        nameservers: dns.nameserver, hidden: dns['nameserver-hidden-count']};
    } catch {
      if (request === generation) state.value = empty('error');
    }
  }
  return {state, refresh, invalidate};
}

export function createDnsSnapshotPanel({node, ref, watch, endpointStore, client}) {
  return {
    name: 'WorkbenchDnsSnapshot',
    setup() {
      const endpoints = endpointStore();
      const snapshot = createDnsSnapshot({ref, client});
      watch(() => [endpoints.currentEndpoint?.id, endpoints.currentEndpoint?.url,
        endpoints.currentEndpoint?.secret], ([, url], previous, onCleanup) => {
        snapshot.invalidate();
        // Vue runs cleanup on endpoint changes AND component unmount. A late
        // response must never populate another backend's panel or a dead view.
        const timer = url ? setInterval(() => void snapshot.refresh(), 15000) : null;
        onCleanup(() => { clearInterval(timer); snapshot.invalidate(); });
        if (url) void snapshot.refresh();
      }, {immediate: true, flush: 'sync'});
      return () => {
        const value = snapshot.state.value;
        const status = value.status === 'loading' ? '正在读取 Workbench 已保存的 DNS 配置…' :
          value.status === 'error' ? '无法读取 DNS 配置（unknown）。请确认所选后端由 Workbench 管理，必要时运行 wb mihomo fix。' :
          '来源：Workbench 已保存配置。此处只读，不代表内核实时状态；修改请使用配置文件并重载。';
        return node('div', {'data-testid': 'workbench-dns', class: 'flex flex-col gap-3'}, [
          node('p', {role: 'status', 'data-testid': 'workbench-dns-status', class: 'text-sm'}, status),
          node('dl', {class: 'grid grid-cols-2 gap-2 text-sm'}, [
            node('dt', null, 'DNS 模式'),
            node('dd', {'data-testid': 'workbench-dns-mode', class: 'font-mono'}, value.mode),
            node('dt', null, 'DNS 启用状态'),
            node('dd', null, value.enabled === null ? 'unknown' : value.enabled ? '已启用' : '未启用'),
          ]),
          node('div', {'data-testid': 'workbench-dns-nameservers', class: 'flex flex-col gap-1 text-sm'}, [
            node('p', null, '已保存的默认 DNS 列表'),
            ...value.nameservers.map(server => node('code', {class: 'break-all'}, server)),
            ...(value.status === 'ready' && !value.nameservers.length ? [node('p', null, '无可公开的默认 DNS 地址')] : []),
          ]),
          ...(value.hidden ? [node('p', {class: 'text-sm'}, `另有 ${value.hidden} 个自定义 DNS 地址未公开。`)] : []),
        ]);
      };
    },
  };
}
