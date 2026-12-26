// Click a column heading to sort the table by it (FF-65). Put data-sort-table on the <table> and data-sort on each
// heading that sorts: "text", "money" ($1,234.56 or −$1,234.56), "date" (Dec 16, or Nov 30, 2025) or "count".
(function () {
  function value(cell, kind) {
    var text = cell ? cell.textContent.trim() : '';
    if (kind === 'money') return parseFloat(text.replace(/\u2212/g, '-').replace(/[^0-9.-]/g, '')) || 0;
    if (kind === 'count') return cell ? cell.querySelectorAll('[data-count]').length : 0;
    if (kind === 'date') {
      var full = /\d{4}/.test(text) ? text : text + ', ' + new Date().getFullYear();
      return new Date(full).getTime() || 0;
    }
    return text.toLowerCase();
  }
  document.querySelectorAll('table[data-sort-table]').forEach(function (table) {
    var heads = table.querySelectorAll('th[data-sort]');
    heads.forEach(function (th) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'ui-sort';
      while (th.firstChild) button.appendChild(th.firstChild);
      th.appendChild(button);
      button.addEventListener('click', function () {
        var up = th.getAttribute('aria-sort') !== 'ascending';
        heads.forEach(function (h) { h.removeAttribute('aria-sort'); });
        th.setAttribute('aria-sort', up ? 'ascending' : 'descending');
        var col = Array.prototype.indexOf.call(th.parentNode.children, th), kind = th.dataset.sort;
        var body = table.tBodies[0];
        Array.from(body.rows).sort(function (a, b) {
          var x = value(a.cells[col], kind), y = value(b.cells[col], kind);
          var c = typeof x === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
          return up ? c : -c;
        }).forEach(function (row) { body.appendChild(row); });
      });
    });
  });
})();
