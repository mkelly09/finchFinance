// The category page (FF-59, category_expense_list.html): the monthly graph, vendors that open, "Same as another
// vendor?" and the limit box. An income source's page (FF-65, income_category_income_list.html) uses the graph and
// the box, for its monthly target.
(function () {
  var data = JSON.parse(document.getElementById('category-months-data').textContent);
  var money = FinchCharts.money;

  // Clicking a month shows only that month below; clicking it again goes back to the whole period.
  function go(i) {
    var params = new URLSearchParams(location.search);
    if (i === data.picked) params.delete('month'); else params.set('month', data.keys[i]);
    location.search = params.toString();
  }
  if (data.labels.length) {
    var lines = [{ value: data.average, name: 'Average', color: FinchCharts.color.moneyOut, dash: true }];
    if (data.limit) lines.push({ value: data.limit, name: data.limit_name || 'Limit', color: getComputedStyle(document.documentElement).getPropertyValue('--ui-warn').trim() || '#8a5a00' });
    FinchCharts.bars('categoryMonthsChart', {
      name: data.name || 'Spent', label: (data.what || 'Spending each month') + '. Arrow keys read a month, Enter shows only that month.',
      labels: data.labels, data: data.totals, color: FinchCharts.color.moneyIn, picked: data.picked, lines: lines,
      onPick: go,
      footer: function (i) {
        var out = [];
        if (i === data.current) out.push('So far this month');
        else if (data.average !== null) {
          var gap = data.totals[i] - data.average;
          out.push((gap >= 0 ? 'Above average by ' : 'Below average by ') + money(Math.abs(gap)));
        }
        out.push(data.counts[i] + ' item' + (data.counts[i] === 1 ? '' : 's'));
        return out;
      },
    });
  }

  // A vendor (or "N more vendors") opens to what's in it.
  document.querySelectorAll('.ui-catp-v[aria-controls]').forEach(function (row) {
    row.addEventListener('click', function () {
      var open = row.getAttribute('aria-expanded') !== 'true';
      row.setAttribute('aria-expanded', String(open));
      document.getElementById(row.getAttribute('aria-controls')).hidden = !open;
      if (row.getAttribute('aria-controls') === 'catp-rest') row.hidden = true;
    });
  });

  // "Same as another vendor?" saves as soon as one is chosen.
  document.querySelectorAll('[data-merge]').forEach(function (select) {
    select.addEventListener('change', function () { if (select.value) select.form.submit(); });
  });

  // The limit: saved by FF-63's box (views.category_amount), then the page reloads with it.
  var form = document.querySelector('.ui-catp-limit-form');
  if (form) form.addEventListener('submit', function (e) {
    e.preventDefault();
    var msg = form.querySelector('[data-limit-msg]');
    fetch(form.dataset.url, { method: 'POST', body: new FormData(form), headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { return r.json(); })
      .then(function (out) {
        if (out.error) { msg.textContent = out.error; return; }
        location.reload();
      })
      .catch(function () { msg.textContent = "That didn't save. Check your connection and try again."; });
  });
})();
