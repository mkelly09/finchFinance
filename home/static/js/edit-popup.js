/*
  One edit pop-up for every list of transactions (FF-54). Server side: home/edit_popup.py.

  A row opens it with data-edit-url="/edit/expense/12/": click anywhere on the row, or focus it and press Enter.
  The form is loaded from the server, saved back to it, and errors come back inside the pop-up.
  After a save or delete the page refreshes in place: parts marked data-edit-refresh (with an id) are swapped
  for fresh copies, or, on pages without any, the page reloads where it was.
*/
(function () {
  const dialog = document.getElementById('edit-popup');
  if (!dialog) return;
  let opener = null;

  function toast(message) {
    if (!message) return;
    const el = document.createElement('div');
    el.className = 'ui-toast';
    el.setAttribute('role', 'status');
    el.textContent = message;
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, 4000);
  }

  // A message saved before a reload is shown once the page is back
  const waiting = sessionStorage.getItem('editPopupToast');
  if (waiting) { sessionStorage.removeItem('editPopupToast'); toast(waiting); }

  function show(html) {
    dialog.innerHTML = html;
    wire(dialog.querySelector('[data-edit-form]'));
    if (!dialog.open) dialog.showModal();
    const first = dialog.querySelector('.ui-pop-error, input:not([type=hidden]):not(:disabled), select:not(:disabled)');
    if (first && first.focus) first.focus();
  }

  function open(url, from) {
    opener = from || null;
    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' }, credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(show)
      .catch(function () { toast("That couldn't be opened. Try reloading the page."); });
  }

  function close() {
    if (dialog.open) dialog.close();
  }
  dialog.addEventListener('close', function () {
    dialog.innerHTML = '';
    if (opener && document.body.contains(opener)) opener.focus();
  });

  function refresh(message) {
    const regions = Array.from(document.querySelectorAll('[data-edit-refresh][id]'));
    if (!regions.length) {
      sessionStorage.setItem('editPopupToast', message || 'Saved.');
      location.reload();
      return;
    }
    fetch(location.href, { credentials: 'same-origin' })
      .then(function (r) { return r.text(); })
      .then(function (html) {
        const fresh = new DOMParser().parseFromString(html, 'text/html');
        regions.forEach(function (region) {
          const next = fresh.getElementById(region.id);
          if (next) region.replaceWith(document.importNode(next, true));
        });
        document.dispatchEvent(new CustomEvent('edit-popup:refreshed'));
        toast(message);
      })
      .catch(function () { location.reload(); });
  }

  function send(form, extra) {
    const data = new FormData(form);
    Object.keys(extra || {}).forEach(function (k) { data.set(k, extra[k]); });
    return fetch(form.action, {
      method: 'POST', body: data, credentials: 'same-origin',
      headers: { 'X-Requested-With': 'XMLHttpRequest' },
    }).then(function (r) {
      const type = r.headers.get('Content-Type') || '';
      if (type.indexOf('application/json') !== -1) {
        return r.json().then(function (j) { close(); refresh(j.message); });
      }
      return r.text().then(show);
    }).catch(function () { toast("That didn't save. Check your connection and try again."); });
  }

  function wire(form) {
    if (!form) return;

    // CRA category and its split only matter once a rental unit is chosen (the split: static/js/split-control.js)
    const unit = form.querySelector('select[name=rental_unit]');
    function rental() {
      form.querySelectorAll('.ui-pop-rental').forEach(function (el) { el.hidden = !(unit && unit.value); });
    }
    if (unit) { unit.addEventListener('change', rental); rental(); }
    if (window.finchSplit) window.finchSplit.refresh(form);

    // FF-61: suggest "One-time cost" for a big repair (the size and CRA category: home/edit_popup.py)
    const oneTime = form.querySelector('[data-field=is_one_time]');
    if (oneTime) {
      const tick = oneTime.querySelector('input[type=checkbox]'), suggest = oneTime.querySelector('[data-one-time-suggest]');
      const cra = form.querySelector('select[name=cra_category]'), amount = form.querySelector('input[name=amount]');
      const hint = function () {
        const picked = cra && cra.selectedIndex >= 0 ? cra.options[cra.selectedIndex].text : '';
        suggest.hidden = tick.checked || picked !== oneTime.dataset.oneTimeCra ||
          !(parseFloat(amount && amount.value) > parseFloat(oneTime.dataset.oneTimeOver));
      };
      [tick, cra, amount].forEach(function (el) { if (el) { el.addEventListener('change', hint); el.addEventListener('input', hint); } });
      hint();
    }

    form.addEventListener('submit', function (e) { e.preventDefault(); send(form); });
    form.querySelector('[data-edit-cancel]').addEventListener('click', close);
    const del = form.querySelector('[data-edit-delete]');
    if (del) del.addEventListener('click', function () {
      if (confirm('Delete this for good? It comes out of every total and balance.')) send(form, { action: 'delete' });
    });

    wireSplit(form);
  }

  function wireSplit(form) {
    const box = form.querySelector('[data-split]');
    if (!box) return;
    const mode = form.querySelector('[data-split-mode]');
    const rows = box.querySelector('[data-split-rows]');
    const template = box.querySelector('[data-split-template]');
    const start = form.querySelector('[data-split-start]');
    const left = box.querySelector('[data-split-left]');
    const total = form.querySelector('input[name=amount]');

    function add(amount) {
      const i = rows.querySelectorAll('[data-split-row]').length;
      const holder = document.createElement('div');
      holder.innerHTML = template.innerHTML.replace(/__i__/g, i);
      const row = holder.firstElementChild;
      // A new part starts from the transfer's own accounts
      ['from_account', 'to_account'].forEach(function (name) {
        const whole = form.querySelector('select[name=' + name + ']');
        const part = row.querySelector('select[name$="-' + name + '"]');
        if (whole && part) part.value = whole.value;
      });
      if (amount !== undefined) row.querySelector('[data-split-amount]').value = amount;
      rows.appendChild(row);
    }
    function sum() {
      let parts = 0;
      rows.querySelectorAll('[data-split-amount]').forEach(function (input) { parts += parseFloat(input.value) || 0; });
      const gap = Math.round(((parseFloat(total && total.value) || 0) - parts) * 100) / 100;
      left.textContent = gap === 0 ? 'adds up' : (gap > 0 ? '$' + gap.toFixed(2) + ' still to place' : '$' + (-gap).toFixed(2) + ' too much');
    }
    start && start.addEventListener('click', function () {
      box.hidden = false; start.hidden = true; mode.value = '1';
      if (!rows.children.length) { add(total ? total.value : ''); add(''); }
      sum();
    });
    box.querySelector('[data-split-stop]').addEventListener('click', function () {
      box.hidden = true; if (start) start.hidden = false; mode.value = '0';
    });
    box.querySelector('[data-split-add]').addEventListener('click', function () { add(''); sum(); });
    box.addEventListener('input', sum);
    total && total.addEventListener('input', sum);
    sum();
  }

  // Any row with data-edit-url opens it, unless the click was on something of its own (a link, a button, a box)
  document.addEventListener('click', function (e) {
    const row = e.target.closest('[data-edit-url]');
    if (!row || dialog.contains(row)) return;
    const own = e.target.closest('a, button, input, select, textarea, label, summary, form');
    if (own && row.contains(own) && own !== row) return;
    e.preventDefault();
    open(row.dataset.editUrl, row);
  });
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter') return;
    const row = e.target.closest && e.target.closest('[data-edit-url]');
    if (row && e.target === row) { e.preventDefault(); open(row.dataset.editUrl, row); }
  });

  window.editPopup = { open: open, refresh: refresh };
})();
