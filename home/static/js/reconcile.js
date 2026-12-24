/*
  Reconcile on the account page (FF-55, bank_account_detail.html): type what the bank shows, see the difference.
  The same: "Save as matched". Different: "Look for it in the list", or add an adjustment for the difference.
  The server checks the difference again (views.reconcile_account), so the page works without this too.
*/
(function () {
  var dialog = document.getElementById('reconcile');
  if (!dialog) return;
  var bank = dialog.querySelector('[data-reconcile-bank]');
  var diffOut = dialog.querySelector('[data-reconcile-diff]');
  var say = dialog.querySelector('[data-reconcile-say]');
  var fix = dialog.querySelector('[data-reconcile-fix]');
  var look = dialog.querySelector('[data-reconcile-look]');
  var go = dialog.querySelector('[data-reconcile-go]');
  var shown = parseFloat(dialog.dataset.shown) || 0;
  var card = dialog.hasAttribute('data-card');

  function money(n) {
    return (n < 0 ? '−' : '') + '$' + Math.abs(n).toLocaleString('en-CA', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function compare() {
    var typed = parseFloat(bank.value.replace(/[$,\s]/g, ''));
    if (isNaN(typed)) {
      diffOut.textContent = '—'; diffOut.className = ''; say.textContent = '';
      fix.hidden = true; look.hidden = true; go.textContent = 'Check'; go.value = 'match';
      return;
    }
    var diff = Math.round((typed - shown) * 100) / 100;           // as typed: the bank's balance, or a card's amount owed
    var change = card ? -diff : diff;                              // what the adjustment does to the balance
    diffOut.textContent = diff ? money(diff) : 'None';
    diffOut.className = diff ? 'ui-warn' : 'ui-good';
    fix.hidden = !diff; look.hidden = !diff;
    if (!diff) {
      say.textContent = 'They match. Today will be saved as the last match.';
      go.textContent = 'Save as matched'; go.value = 'match';
    } else {
      say.textContent = (card ? 'The card shows ' + money(Math.abs(diff)) + (diff > 0 ? ' more' : ' less') + ' owed. '
                              : 'The bank has ' + money(Math.abs(diff)) + (diff < 0 ? ' less. ' : ' more. '))
        + 'A missing or doubled transaction is the usual cause.';
      go.textContent = 'Add a ' + money(change) + ' adjustment'; go.value = 'adjust';
    }
  }

  document.addEventListener('click', function (e) {
    if (e.target.closest('[data-reconcile-open]')) { compare(); dialog.showModal(); bank.focus(); bank.select(); }
  });
  dialog.querySelector('[data-reconcile-close]').addEventListener('click', function () { dialog.close(); });
  look.addEventListener('click', function () {
    dialog.close();
    var search = document.querySelector('[data-tx-search]');
    if (search) { search.scrollIntoView({ block: 'center' }); search.focus(); }
  });
  bank.addEventListener('input', compare);
})();
