/*
  The short add form on Activity (FF-49): dashboard.html, home/add_form.py.
  - Add shows the form; the cursor starts in Amount, and Enter saves.
  - Expense / Income / Transfer show their own line; the other types' fields are disabled, so only one is sent.
    Screenshot shows FF-38's panel instead.
  - A known vendor fills in the category from its last entry, with a line saying so, unless the category was picked
    by hand. Rental and bucket fields fold under one link, which opens by itself when something there gets filled in.
  - After a save the new row is highlighted in the list.
*/
(function () {
  var card = document.getElementById('add-transaction-card');
  if (!card) return;
  var form = document.getElementById('add-transaction-form');
  var typeInput = form.querySelector('[data-add-type]');
  var shotPanel = document.getElementById('screenshot-panel');

  function data(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : {};
  }
  var vendors = data('add-vendor-categories');        // {"corner grocer": [name, category id, category name]}
  var sourceUnits = data('income-source-default-unit-map');

  function active() { return form.querySelector('[data-add-kind="' + typeInput.value + '"]'); }
  function focusAmount() {
    var box = active() && active().querySelector('input[name$="-amount"]');
    if (box) { box.focus(); box.select(); }
  }
  function field(set, name) { return set.querySelector('[name$="-' + name + '"]'); }

  // ----- Add, and the type chips -----
  var toggle = document.querySelector('[data-add-toggle]');
  if (toggle) toggle.addEventListener('click', function () {
    card.hidden = !card.hidden;
    toggle.setAttribute('aria-expanded', String(!card.hidden));
    if (!card.hidden) focusAmount();
  });

  card.querySelectorAll('[data-entry-type]').forEach(function (chip) {
    chip.addEventListener('click', function () {
      var type = chip.dataset.entryType;
      card.querySelectorAll('[data-entry-type]').forEach(function (c) {
        c.classList.toggle('on', c === chip);
        c.setAttribute('aria-pressed', String(c === chip));
      });
      var shot = type === 'screenshot';
      form.hidden = shot;
      if (shotPanel) shotPanel.hidden = !shot;
      if (shot) {
        var zone = shotPanel && shotPanel.querySelector('.shot-zone');
        if (zone) zone.focus();
        return;
      }
      typeInput.value = type;
      form.querySelectorAll('[data-add-kind]').forEach(function (set) {
        var on = set.dataset.addKind === type;
        set.hidden = !on;
        set.disabled = !on;
      });
      focusAmount();
    });
  });

  // ----- Folded fields -----
  function openMore(set) { var more = set.querySelector('[data-add-more]'); if (more) more.open = true; }

  function showRental(set) {
    var unit = field(set, 'rental_unit');
    set.querySelectorAll('.ui-pop-rental').forEach(function (el) { el.hidden = !(unit && unit.value); });
    if (window.finchSplit) window.finchSplit.refresh(set);
  }

  function chooseUnit(set, unit, value) {
    if (!unit || unit.value || !value) return;
    unit.value = String(value);
    showRental(set);
    openMore(set);
  }

  form.querySelectorAll('[data-add-kind]').forEach(function (set) {
    showRental(set);
    var unit = field(set, 'rental_unit');
    if (unit) unit.addEventListener('change', function () { showRental(set); });
  });

  // ----- Expense: a known vendor's category, and rental categories' shared unit -----
  var expense = form.querySelector('[data-add-kind="expense"]');
  if (expense) {
    var vendor = field(expense, 'vendor_name'), category = field(expense, 'category');
    var hint = expense.querySelector('[data-add-hint]');
    var unit = field(expense, 'rental_unit');
    var byHand = Boolean(category.value);       // a category already there (after an error) counts as picked

    function sharedUnitFor() {
      // A category named for a property (e.g. "Arnprior Hydro") picks that property's Shared/Common unit
      var name = category.selectedIndex >= 0 ? category.options[category.selectedIndex].text : '';
      if (!unit || !name) return;
      Array.prototype.some.call(unit.options, function (o) {
        var property = o.text.split(/\s+[–—-]\s+/)[0];
        if (property && o.text.indexOf('Shared/Common') !== -1 && name.indexOf(property) !== -1) {
          chooseUnit(expense, unit, o.value);
          return true;
        }
        return false;
      });
    }

    function fromVendor() {
      var known = vendors[vendor.value.trim().toLowerCase().replace(/\s+/g, ' ')];
      if (!known || byHand) { if (!byHand) hint.textContent = ''; return; }
      category.value = String(known[1]);
      hint.textContent = known[2] + ' comes from your last ' + known[0] + ' entry.';
      sharedUnitFor();
    }

    vendor.addEventListener('input', fromVendor);
    vendor.addEventListener('change', fromVendor);
    category.addEventListener('change', function () {
      byHand = Boolean(category.value);
      hint.textContent = '';
      sharedUnitFor();
    });
  }

  // ----- Income: a source's usual rental unit -----
  var income = form.querySelector('[data-add-kind="income"]');
  if (income) {
    var source = field(income, 'income_category');
    source.addEventListener('change', function () {
      chooseUnit(income, field(income, 'rental_unit'), sourceUnits[source.value]);
    });
  }

  // ----- After a save: highlight the new row; the form stays open for the next one -----
  var params = new URLSearchParams(location.search);
  var added = params.get('added'), addedType = params.get('added_type');
  if (added && addedType) {
    var row = document.querySelector('[data-transaction-id="' + CSS.escape(added) + '"][data-transaction-type="' + CSS.escape(addedType) + '"]');
    if (row) row.classList.add('just-added');
  }
  if (!card.hidden) focusAmount();
})();
