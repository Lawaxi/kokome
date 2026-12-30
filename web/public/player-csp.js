(() => {
  let blocked = false;
  const listeners = new Set();
  window.__kokomePlayerCsp = {
    get blocked() { return blocked; },
    reset() { blocked = false; },
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
  };
  document.addEventListener('securitypolicyviolation', event => {
    if (event.disposition === 'report') return;
    const directive = (event.effectiveDirective || event.violatedDirective || '').split(' ')[0];
    if (!['frame-src', 'child-src'].includes(directive)) return;
    let host;
    try { host = new URL(event.blockedURI).hostname; } catch (_) { return; }
    if (host !== 'www.bilibili.com' && host !== 'player.bilibili.com') return;
    blocked = true;
    listeners.forEach(fn => fn());
  }, true);
})();
