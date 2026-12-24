// The "CRA split" control (FF-39, parts/split_control.html): shown once a rental unit and a CRA category are picked;
// shows the rule that would apply, or three percentages set by hand with their dollar amounts.
(function () {
  function scopeOf(el) { return el.closest('fieldset[data-add-kind]') || el.closest('form'); }
  function pick(scope, name) { return scope.querySelector('[name="' + name + '"], [name$="-' + name + '"]'); }
  function value(scope, name) { var f = pick(scope, name); return f ? f.value : ''; }
  function num(v) { var n = parseFloat(v); return isNaN(n) ? null : n; }
  function pct(n) { return String(Math.round(n * 100) / 100); }
  function money(n) {
    return (n < 0 ? '−$' : '$') + Math.abs(n).toLocaleString('en-CA', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function ruleFor(control, scope) {
    var data = JSON.parse(control.dataset.splitRules || '{}');
    var prop = (data.units || {})[value(scope, 'rental_unit')];
    var rules = (data.rules || {})[prop];
    if (!rules) return [0, 0, 100];  // a property without rules: all rental
    return rules.budget[value(scope, 'category')] || rules.cra[value(scope, 'cra_category')] || rules['default'] || [0, 0, 100];
  }

  function parts(control) {
    return ['business', 'personal', 'rental'].map(function (name) {
      return control.querySelector('[name$="split_' + name + '"]');
    });
  }

  function update(control) {
    var scope = scopeOf(control);
    if (!scope) return;
    control.hidden = !(value(scope, 'rental_unit') && value(scope, 'cra_category'));
    var rule = ruleFor(control, scope);
    control.querySelector('[data-split-rule]').textContent = '(' + rule.map(pct).join('/') + ')';

    var checked = control.querySelector('input[type=radio]:checked');
    var hand = checked && checked.value === 'hand';
    control.querySelector('[data-split-hand]').hidden = !hand;
    var inputs = parts(control);
    if (hand && inputs.every(function (i) { return i.value === ''; })) {
      inputs.forEach(function (input, i) { input.value = pct(rule[i]); });  // start from the rule
    }
    var shares = hand ? inputs.map(function (i) { return num(i.value); }) : rule;
    var amount = num(value(scope, 'amount'));
    ['business', 'personal', 'rental'].forEach(function (name, i) {
      var out = control.querySelector('[data-split-dollars="' + name + '"]');
      out.textContent = amount !== null && shares[i] !== null ? money(amount * shares[i] / 100) : '';
    });
    var total = shares.reduce(function (a, b) { return a + (b || 0); }, 0);
    control.querySelector('[data-split-left]').textContent =
      hand && Math.abs(total - 100) > 0.001 ? 'These add up to ' + pct(total) + '%; they need to add up to 100%.' : '';
  }

  function refresh(root) {
    (root || document).querySelectorAll('[data-split-control]').forEach(update);
  }

  function changed(e) {
    var scope = e.target.closest && scopeOf(e.target);
    if (!scope || !scope.querySelector('[data-split-control]')) return;
    var name = e.target.name || '';
    if (/split_(business|rental)$/.test(name)) {
      // personal is what's left
      var control = e.target.closest('[data-split-control]');
      var inputs = parts(control), b = num(inputs[0].value), r = num(inputs[2].value);
      if (b !== null && r !== null && b + r <= 100) inputs[1].value = pct(100 - b - r);
    }
    refresh(scope);
  }

  document.addEventListener('input', changed);
  document.addEventListener('change', changed);
  document.addEventListener('DOMContentLoaded', function () { refresh(document); });
  window.finchSplit = { refresh: refresh };
})();
