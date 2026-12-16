const pages = new Set(['dashboard','register','users','departments','reports','devices','settings']);
export function readRoute(hash = window.location.hash) {
  const [path, query = ''] = hash.replace(/^#\/?/, '').split('?');
  return { page: pages.has(path) ? path : 'dashboard', params: new URLSearchParams(query) };
}
export function routeUrl(page, params = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([,v]) => v !== '' && v != null)).toString();
  return '#/' + (pages.has(page) ? page : 'dashboard') + (query ? '?' + query : '');
}
export function navigate(page, params = {}) {
  window.location.hash = routeUrl(page, params);
}
