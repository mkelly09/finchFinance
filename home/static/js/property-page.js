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

  document.querySelectorAll("canvas[id^='mortgageBalanceChart-']").forEach(function (canvas) {
    var labels = canvas.dataset.labels || '', balances = canvas.dataset.balances || '';
    if (!labels || !balances) return;
    FinchCharts.line(canvas, { small: true, label: 'Mortgage balance', labels: labels.split(','),
      series: [{ name: 'Balance', color: C.debt, data: balances.split(',').map(parseFloat) }] });
  });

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

  // Prepayment calculator: how much sooner the mortgage is paid off with an extra amount each payment.
  function amortize(balance, annualRate, payment, perYear, start) {
    var rate = annualRate / perYear, periods = 0, interestPaid = 0, when = new Date(start.getTime());
    if (payment <= balance * rate) return { periods: null };
    while (balance > 0 && periods < 2000) {
      var interest = balance * rate, principal = Math.min(payment - interest, balance);
      interestPaid += interest;
      balance -= principal;
      periods += 1;
      if (perYear === 26) when.setDate(when.getDate() + 14);
      else if (perYear === 52) when.setDate(when.getDate() + 7);
      else when.setMonth(when.getMonth() + 1);
    }
    return { periods: periods, interest: interestPaid, end: when };
  }
  var PER_YEAR = { MONTHLY: 12, BIWEEKLY: 26, ACCEL_BIWEEKLY: 26, WEEKLY: 52 };
  var money = function (v) { return '$' + Math.round(v).toLocaleString('en-CA'); };

  document.querySelectorAll('.prepay-input').forEach(function (input) {
    var out = document.getElementById('prepaySummary-' + input.dataset.mortgageId);
    if (!out) return;
    function recalc() {
      var extra = parseFloat(input.value || '0'), balance = parseFloat(input.dataset.currentBalance || '0');
      var rate = parseFloat(input.dataset.rate || '0') / 100, payment = parseFloat(input.dataset.payment || '0');
      var perYear = PER_YEAR[input.dataset.frequency] || 12;
      if (!balance || !rate || !payment) { out.textContent = 'Set the balance, rate and payment to see this.'; return; }
      var base = amortize(balance, rate, payment, perYear, new Date());
      var more = amortize(balance, rate, payment + extra, perYear, new Date());
      if (!base.periods || !more.periods) { out.textContent = 'The payment is too small for this balance and rate.'; return; }
      var months = (base.periods - more.periods) / perYear * 12;
      var opts = { year: 'numeric', month: 'short' };
      out.textContent = 'Paid off ' + more.end.toLocaleDateString('en-CA', opts) + ' instead of ' +
        base.end.toLocaleDateString('en-CA', opts) + ': about ' + months.toFixed(1) + ' months sooner, saving about ' +
        money(base.interest - more.interest) + ' in interest.';
    }
    input.addEventListener('input', recalc);
  });
})();
