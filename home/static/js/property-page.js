// The property page (FF-61, rental_property_detail.html): bars that open to what's in them, the graphs, and the
// mortgage prepayment calculator.
(function () {
  var C = FinchCharts.color;

  // Rent, Running costs and Mortgage open to the units, categories or payments in them.
  document.querySelectorAll('.ui-prop-open').forEach(function (row) {
    row.addEventListener('click', function () {
      var open = row.getAttribute('aria-expanded') !== 'true';
      row.setAttribute('aria-expanded', String(open));
      document.getElementById(row.getAttribute('aria-controls')).hidden = !open;
    });
  });

  var data = JSON.parse(document.getElementById('property-months-data').textContent);
  if (data && data.labels.length && document.getElementById('propertyMonthsChart')) {
    FinchCharts.line('propertyMonthsChart', {
      label: 'Rent, costs and what was left over, by month', labels: data.labels,
      series: [
        { name: 'Rent', color: C.moneyIn, data: data.rent },
        { name: 'Running costs and mortgage', color: C.moneyOut, data: data.costs },
        { name: 'Left over', color: C.total, data: data.left },
      ],
    });
  }

  document.querySelectorAll("canvas[id^='mortgageHistoryChart-']").forEach(function (canvas) {
    var years = canvas.dataset.years || '', principal = canvas.dataset.principal || '';
    var interest = canvas.dataset.interest || '';
    if (!years || !principal) return;
    FinchCharts.stackedBar(canvas, { label: 'Principal and interest paid by year', labels: years.split(','),
      total: 'Paid',
      series: [
        { name: 'Principal', color: C.homes, data: principal.split(',').map(parseFloat) },
        { name: 'Interest', color: C.debt, data: interest ? interest.split(',').map(parseFloat) : [] },
      ] });
  });

  // The mortgage's balance: solid for what's been paid, dashed for what's expected at today's payment (worked out in
  // home/property_page.py), and a second dashed line for an extra amount each payment, with the same sums.
  function nextPayment(d, perYear) {
    var n = new Date(d.getTime());
    if (perYear === 12) { n.setDate(Math.min(n.getDate(), 28)); n.setMonth(n.getMonth() + 1); }
    else n.setDate(n.getDate() + Math.floor(365 / perYear));
    return n;
  }
  function project(plan, extra) {
    var balance = plan.balance, pay = plan.payment + extra, day = new Date(plan.last_paid + 'T00:00:00');
    var ends = {}, interest = 0, n = 0;
    if (pay <= balance * plan.rate) return null;
    while (balance > 0.005 && n < 40 * plan.per_year) {
      day = nextPayment(day, plan.per_year);
      var owed = balance * plan.rate;
      balance = Math.max(0, balance - (pay - owed));
      interest += owed; n += 1;
      ends[day.toLocaleDateString('en-US', { month: 'short', year: 'numeric' })] = Math.round(balance * 100) / 100;
    }
    return { ends: ends, interest: interest, end: day };
  }
  var money = function (v) { return '$' + Math.round(v).toLocaleString('en-CA'); };
  var monthName = function (d) { return d.toLocaleDateString('en-CA', { month: 'short', year: 'numeric' }); };

  document.querySelectorAll('[data-mortgage]').forEach(function (card) {
    var id = card.dataset.mortgage, data = document.getElementById('mortgage-plan-' + id);
    if (!data) return;
    var plan = JSON.parse(data.textContent), ahead = 5, extra = 0, chart = null, withExtra = null;
    var input = card.querySelector('[data-extra]'), summary = card.querySelector('[data-extra-summary]');

    function draw() {
      if (chart) chart.destroy();
      var end = ahead ? Math.min(plan.labels.length, plan.past + ahead * 12) : plan.labels.length;
      if (withExtra && !ahead) end = plan.labels.length;
      var cut = function (list) { return list.slice(0, end); };
      var series = [{ name: 'Balance', color: C.debt, data: cut(plan.actual) },
                    { name: 'Expected', color: C.debt, dash: true, data: cut(plan.expected) }];
      if (withExtra) {
        var extraLine = plan.labels.map(function (label, i) {
          if (i < plan.past - 1) return null;
          if (i === plan.past - 1) return plan.actual[i];
          return label in withExtra.ends ? withExtra.ends[label] : (i > plan.past ? 0 : null);
        });
        var last = extraLine.indexOf(0);   // stop the line once it's paid off
        if (last > -1) extraLine = extraLine.map(function (v, i) { return i > last ? null : v; });
        series.push({ name: 'With ' + money(extra) + ' extra', color: C.homes, dash: true, data: cut(extraLine) });
      }
      chart = FinchCharts.line('mortgagePlanChart-' + id, { label: 'Mortgage balance, paid and expected',
        labels: cut(plan.labels), series: series, dots: end > 40 ? false : undefined, zero: !ahead });
    }

    var group = card.querySelector('[data-ahead]');
    if (group) group.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      group.querySelectorAll('button').forEach(function (x) { x.setAttribute('aria-pressed', String(x === b)); });
      ahead = +b.dataset.n;
      draw();
    });

    if (input) input.addEventListener('input', function () {
      extra = Math.max(0, parseFloat(input.value) || 0);
      withExtra = extra ? project(plan, extra) : null;
      if (!extra) {
        summary.textContent = 'Try an extra amount to see a second line: when it would be paid off and the interest saved.';
      } else if (!withExtra || !plan.paid_off) {
        summary.textContent = "Can't work that out with this mortgage's rate and payment.";
      } else {
        var base = new Date(plan.paid_off + 'T00:00:00');
        var sooner = (base.getFullYear() - withExtra.end.getFullYear()) * 12 + base.getMonth() - withExtra.end.getMonth();
        summary.innerHTML = 'With <b>' + money(extra) + '</b> more each payment: paid off around <b>' +
          monthName(withExtra.end) + '</b>, ' + sooner + ' months sooner, with about <b>' +
          money(plan.interest_left - withExtra.interest) + '</b> less interest.';
      }
      draw();
    });
    draw();
  });
})();
