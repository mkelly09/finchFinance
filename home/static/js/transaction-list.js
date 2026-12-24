/*
  The transaction list's search and filters (FF-50): parts/transaction_list.html, home/transaction_list.py.

  Every change applies at once: the list is fetched again with the new address and swapped in, and the address
  changes too, so Back, refresh and bookmarks work. Search waits until typing pauses. Without this script the
  form's Apply buttons do the same with a page load.
*/
(function () {
  if (!document.querySelector('[data-tx]')) return;
  document.documentElement.classList.add('js');  // hides the Apply buttons this script makes unneeded

  function block() { return document.querySelector('[data-tx]'); }

  function address(form) {
    const query = new URLSearchParams();
    new FormData(form).forEach(function (value, key) {
      if (value === '' || (key === 'type' && value === 'all') || (key === 'when' && value === 'month') ||
          (key === 'sort' && value === 'newest')) return;
      query.append(key, value);
    });
    // Picking From/To dates means a custom range
    if ((query.get('from') || query.get('to')) && !query.get('when')) query.set('when', 'custom');
    if (query.get('when') && query.get('when') !== 'custom') { query.delete('from'); query.delete('to'); }
    // Keep the page's own values (added, ...) that the form doesn't hold
    const keep = new URLSearchParams(location.search);
    ['added', 'added_type'].forEach(function (k) { if (keep.get(k)) query.set(k, keep.get(k)); });
    return location.pathname + (query.toString() ? '?' + query : '');
  }

  let pending = null;
  function load(url, options) {
    options = options || {};
    if (pending) pending.abort();
    pending = new AbortController();
    const was = block();
    const open = Array.from(was.querySelectorAll('details[open]')).map(function (d) { return d.dataset.txDd; });
    const focused = document.activeElement;
    const focusKey = focused && focused.name ? [focused.name, focused.type === 'checkbox' || focused.type === 'radio' ? focused.value : null] : null;
    const caret = focused && focused.selectionStart != null && focused.type === 'search' ? focused.selectionStart : null;
    was.setAttribute('aria-busy', 'true');
    return fetch(url, { credentials: 'same-origin', signal: pending.signal })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        const fresh = new DOMParser().parseFromString(html, 'text/html').querySelector('[data-tx]');
        if (!fresh) { location.href = url; return; }
        if (options.typing) {
          // Keep the search box as it is (it has the caret); swap everything after it
          ['[data-tx-filters]', '.ui-tx-tags', '[data-tx-results-head]', '[data-tx-results]'].forEach(function (sel) {
            const now = was.querySelector(sel), next = fresh.querySelector(sel);
            if (now && next) now.replaceWith(document.importNode(next, true));
            else if (now) now.remove();
            else if (next) { const head = was.querySelector('[data-tx-results-head]'); head.before(document.importNode(next, true)); }
          });
          was.className = fresh.className;   // e.g. the account page's Balance column comes and goes (FF-55)
          was.removeAttribute('aria-busy');
        } else {
          const node = document.importNode(fresh, true);
          was.replaceWith(node);
          open.forEach(function (name) {
            const d = node.querySelector('details[data-tx-dd="' + name + '"]');
            if (d) d.open = true;
          });
          if (focusKey) {
            const sel = '[name="' + focusKey[0] + '"]' + (focusKey[1] !== null ? '[value="' + CSS.escape(focusKey[1]) + '"]' : '');
            const again = node.querySelector(sel);
            if (again) { again.focus(); if (caret !== null) again.setSelectionRange(caret, caret); }
          }
        }
        if (options.push) history.pushState(null, '', url); else history.replaceState(null, '', url);
      })
      .catch(function (e) { if (e.name !== 'AbortError') location.href = url; });
  }

  let timer = null;
  // The list's own fields (not the "Save this view" name, which belongs to another form)
  function listForm(el) {
    const form = el.closest && el.closest('[data-tx-form]');
    return form && el.form === form ? form : null;
  }

  document.addEventListener('input', function (e) {
    const form = listForm(e.target);
    if (!form) return;
    if (e.target.matches('[data-tx-search]')) {
      clearTimeout(timer);
      timer = setTimeout(function () { load(address(form), { typing: true }); }, 300);
    }
  });
  document.addEventListener('change', function (e) {
    const form = listForm(e.target);
    if (!form || e.target.matches('[data-tx-search]')) return;
    if (e.target.matches('[data-tx-custom]')) {
      const custom = form.querySelector('input[name=when][value=custom]');
      if (custom) custom.checked = true;
    }
    if (e.target.matches('[data-tx-lazy]')) return;   // amounts apply on Enter or Apply, not on every key
    load(address(form), { push: true });
  });
  document.addEventListener('submit', function (e) {
    const form = e.target.matches('[data-tx-form]') ? e.target : null;
    if (!form) return;
    e.preventDefault();
    clearTimeout(timer);
    load(address(form), { push: true });
  });
  // Tags, Clear all and Show more swap in place too
  document.addEventListener('click', function (e) {
    const ask = e.target.closest('[data-tx-confirm]');
    if (ask && !confirm(ask.dataset.txConfirm)) { e.preventDefault(); return; }
    const link = e.target.closest('.ui-tx-tag, .ui-tx-link[href^="?"], .ui-tx-more');
    if (link && block().contains(link)) {
      e.preventDefault();
      load(link.href, { push: true });
      return;
    }
    // A click outside closes an open dropdown
    document.querySelectorAll('[data-tx] details[open]').forEach(function (d) {
      if (!d.contains(e.target)) d.open = false;
    });
  });
  // Only one dropdown open at a time; Escape closes it
  document.addEventListener('toggle', function (e) {
    if (!e.target.matches || !e.target.matches('[data-tx] details') || !e.target.open) return;
    document.querySelectorAll('[data-tx] details[open]').forEach(function (d) { if (d !== e.target) d.open = false; });
  }, true);
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    const d = e.target.closest && e.target.closest('[data-tx] details[open]');
    if (d) { d.open = false; d.querySelector('summary').focus(); }
  });
  window.addEventListener('popstate', function () { load(location.href); });
})();
