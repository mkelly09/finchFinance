// Missing receipts, grouped by who sends the bill (FF-60, parts/receipts_missing.html).
// Choosing files opens "Which bill is each file for?". A month in the file name (bill_2026-02.pdf) picks the bill
// from that month when there is only one; otherwise you choose. A yearly statement covers all the payments. No AI.
(function () {
  var box = document.getElementById('receipts');
  if (!box) return;

  function monthIn(name) {
    var m = name.match(/(20\d\d)[-_. ]?(0[1-9]|1[0-2])(?!\d)/);
    return m ? m[1] + '-' + m[2] : '';
  }

  box.querySelectorAll('[data-group]').forEach(function (group) {
    var name = group.querySelector('.ui-rcpt-nm'), list = group.querySelector('.ui-rcpt-in');
    var input = group.querySelector('[data-rcpt-files]'), form = group.querySelector('[data-rcpt-form]');
    var rows = form.querySelector('[data-rcpt-rows]'), err = form.querySelector('[data-rcpt-err]');
    var choices = form.querySelector('[data-rcpt-choices]');

    name.addEventListener('click', function () {
      var open = name.getAttribute('aria-expanded') !== 'true';
      name.setAttribute('aria-expanded', String(open));
      list.hidden = !open;
    });

    input.addEventListener('change', function () {
      rows.replaceChildren();
      err.hidden = true;
      Array.prototype.forEach.call(input.files, function (file, i) {
        var row = document.createElement('label'), label = document.createElement('span');
        row.className = 'ui-rcpt-f';
        label.textContent = file.name;
        row.append(label);
        if (form.hasAttribute('data-yearly')) {
          var all = document.createElement('input');
          all.type = 'hidden'; all.name = 'for_' + i; all.value = 'all';
          row.append(all);
        } else {
          var select = document.createElement('select');
          select.name = 'for_' + i;
          select.append(choices.content.cloneNode(true));
          var month = monthIn(file.name);
          var same = month ? select.querySelectorAll('option[data-month="' + month + '"]') : [];
          if (same.length === 1) same[0].selected = true;
          row.append(select);
        }
        rows.append(row);
      });
      form.hidden = !input.files.length;
      var first = form.querySelector('select');
      if (first) first.focus();
    });

    form.addEventListener('submit', function (e) {
      var unset = Array.prototype.filter.call(form.querySelectorAll('select'), function (s) { return !s.value; });
      if (unset.length) {
        e.preventDefault();
        err.textContent = 'Choose a bill for ' + unset[0].parentNode.firstChild.textContent + '.';
        err.hidden = false;
        unset[0].focus();
      }
    });

    form.querySelector('[data-rcpt-cancel]').addEventListener('click', function () {
      input.value = '';
      rows.replaceChildren();
      form.hidden = true;
    });
  });
})();
