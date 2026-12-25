// The menu (FF-47): the desktop More menu closes on a click elsewhere or Escape; on Activity, Add opens its form here.
(function () {
  var more = document.querySelector('[data-nav-more]');
  if (more) {
    document.addEventListener('click', function (e) { if (more.open && !more.contains(e.target)) more.open = false; });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && more.open) { more.open = false; more.querySelector('summary').focus(); }
    });
  }
  var card = document.getElementById('add-transaction-card');
  var toggle = document.querySelector('[data-add-toggle]');
  if (card && toggle) {
    document.querySelectorAll('[data-nav-add]').forEach(function (link) {
      link.addEventListener('click', function (e) {
        e.preventDefault();
        if (card.hidden) toggle.click();
        card.scrollIntoView({ behavior: 'smooth', block: 'start' });
        var first = card.querySelector('fieldset:not([disabled]) input:not([type=hidden]), fieldset:not([disabled]) select');
        if (first) first.focus({ preventScroll: true });
      });
    });
  }
})();
