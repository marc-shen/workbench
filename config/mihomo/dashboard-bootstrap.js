window.__METACUBEXD_CONFIG__ = {defaultBackendURL: window.location.origin};

// config.js is deliberately outside the upstream precache. It can recover an
// old offline page even when that page still imports the previous entry bundle.
(() => {
  const revision = '__WORKBENCH_REVISION__';
  const scope = new URL('./', document.currentScript.src).href;
  const key = 'workbench:dashboard-assets:' + scope;
  async function migrate() {
    if (localStorage.getItem(key) === revision) return;
    if (navigator.serviceWorker) {
      const registrations = await navigator.serviceWorker.getRegistrations();
      for (const registration of registrations) {
        if (registration.scope === scope) await registration.unregister();
      }
    }
    if (globalThis.caches) {
      for (const name of await caches.keys()) {
        const cache = await caches.open(name);
        for (const request of await cache.keys()) {
          // Remove only recoverable assets under this dashboard's URL prefix.
          // Keep API caches, other sites, local settings and selected endpoints.
          if (request.url.startsWith(scope)) await cache.delete(request);
        }
      }
    }
    localStorage.setItem(key, revision);
    window.location.reload();
  }
  const run = () => migrate().catch(error => console.warn('Workbench dashboard cache migration failed', error));
  if (navigator.locks) void navigator.locks.request(key, run);
  else void run();
})();
