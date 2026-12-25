// Categories and limits (FF-63): tabs, folding groups, limit boxes that save on their own with Undo,
// the ⋯ menus, and the edit pop-ups. The page is home/templates/category_list.html.
(function () {
  var page = document.querySelector('[data-cats]');
  if (!page) return;
  var csrf = page.querySelector('[data-cats-action] [name=csrfmiddlewaretoken]').value;
  var toast = page.querySelector('[data-cats-toast]');
  var said = toast.querySelector('[data-cats-said]');
  var undo = null;  // {box, value} to put back

  // ---- Tabs ----
  function showTab(name) {
    page.querySelectorAll('[data-cats-tab]').forEach(function (b) {
      b.setAttribute('aria-selected', b.dataset.catsTab === name ? 'true' : 'false');
    });
    page.querySelectorAll('[data-pane]').forEach(function (p) { p.hidden = p.dataset.pane !== name; });
    page.querySelectorAll('[data-on-tab]').forEach(function (b) { b.hidden = b.dataset.onTab !== name; });
    var url = new URL(window.location);
    url.searchParams.set('tab', name);
    history.replaceState(null, '', url);
  }
  showTab(page.dataset.tab || 'spending');

  // ---- Saying what was saved ----
  function tell(text, canUndo) {
    said.textContent = text;
    toast.querySelector('[data-cats-undo]').hidden = !canUndo;
    toast.hidden = false;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(function () { toast.hidden = true; undo = null; }, 8000);
  }

  // ---- Limit boxes: save on leaving the box or Enter ----
  function save(box, value, isUndo) {
    var row = box.closest('[data-cats-row]');
    var body = new URLSearchParams({ value: value });
    box.classList.remove('is-bad');
    return fetch(row.dataset.url, {
      method: 'POST', body: body,
      headers: { 'X-CSRFToken': csrf, 'Content-Type': 'application/x-www-form-urlencoded' }
    }).then(function (r) {
      return r.json().then(function (data) { return { ok: r.ok, data: data }; });
    }).then(function (res) {
      if (!res.ok) {
        box.classList.add('is-bad');
        box.setAttribute('aria-invalid', 'true');
        tell(res.data.error, false);
        return;
      }
      var before = box.dataset.saved;
      box.removeAttribute('aria-invalid');
      box.value = res.data.box;
      box.dataset.saved = res.data.box;
      if ('state' in res.data) {
        row.classList.toggle('is-over', res.data.state === 'over');
        row.classList.toggle('is-under', res.data.state === 'under');
        row.querySelector('[data-cats-note]').textContent = res.data.note;
      }
      undo = isUndo ? null : { box: box, value: before };
      tell(isUndo ? 'Put back: ' + res.data.message.replace(/ saved$/, '') : res.data.message + '.', !isUndo);
    }).catch(function () {
      box.classList.add('is-bad');
      tell("That didn't save. Check your connection and try again.", false);
    });
  }

  page.addEventListener('change', function (e) {
    var box = e.target.closest('[data-cats-box]');
    if (box && box.value.trim() !== box.dataset.saved) save(box, box.value.trim());
  });
  page.addEventListener('keydown', function (e) {
    var box = e.target.closest('[data-cats-box]');
    if (!box) return;
    if (e.key === 'Enter') { e.preventDefault(); box.blur(); }
    if (e.key === 'Escape') { box.value = box.dataset.saved; box.classList.remove('is-bad'); box.blur(); }
  });

  toast.querySelector('[data-cats-undo]').addEventListener('click', function () {
    if (!undo) return;
    var u = undo; undo = null;
    save(u.box, u.value, true);
  });

  // ---- Pop-ups ----
  function openDialog(kind, fields, focus) {
    var dialog = page.querySelector('[data-cats-dialog="' + kind + '"]');
    var form = dialog.querySelector('form');
    form.reset();
    form.querySelector('[name=id]').value = fields ? fields.id : '';
    var title = dialog.querySelector('h2');
    title.textContent = fields ? title.dataset.titleEdit + ': ' + fields.name : title.dataset.titleNew;
    if (fields) {
      Object.keys(fields).forEach(function (key) {
        var input = form.querySelector('[name="' + key + '"]');
        if (!input || key === 'id') return;
        if (input.type === 'checkbox') input.checked = !!fields[key];
        else input.value = fields[key];
      });
    }
    if (kind === 'expense' && !fields) {
      var active = page.querySelector('[data-cats-tab][aria-selected=true]');
      if (active) form.querySelector('[name=group]').value = 'everyday';
    }
    propertyField(form);
    dialog.showModal();
    var target = form.querySelector('[name="' + (focus || 'name') + '"]');
    if (target) target.focus();
  }

  function propertyField(form) {
    var group = form.querySelector('[name=group]');
    var prop = form.querySelector('[data-cats-property]');
    if (group && prop) prop.hidden = group.value !== 'home';
  }
  page.addEventListener('change', function (e) {
    if (e.target.name === 'group') propertyField(e.target.form);
  });

  function closeMenus(except) {
    page.querySelectorAll('[data-cats-menu][aria-expanded=true]').forEach(function (b) {
      if (b === except) return;
      b.setAttribute('aria-expanded', 'false');
      b.nextElementSibling.hidden = true;
    });
  }

  page.addEventListener('click', function (e) {
    var t = e.target;
    var tab = t.closest('[data-cats-tab]');
    if (tab) { showTab(tab.dataset.catsTab); return; }

    var fold = t.closest('[data-cats-fold]');
    if (fold) {
      var open = fold.getAttribute('aria-expanded') !== 'true';
      fold.setAttribute('aria-expanded', open ? 'true' : 'false');
      fold.nextElementSibling.hidden = !open;
      var arrow = fold.querySelector('i');
      if (arrow) arrow.textContent = open ? '▾' : '▸';
      return;
    }

    var menu = t.closest('[data-cats-menu]');
    if (menu) {
      var willOpen = menu.getAttribute('aria-expanded') !== 'true';
      closeMenus(menu);
      menu.setAttribute('aria-expanded', willOpen ? 'true' : 'false');
      menu.nextElementSibling.hidden = !willOpen;
      return;
    }
    if (!t.closest('.ui-menu')) closeMenus();

    var row = t.closest('[data-cats-row]');
    var use = t.closest('[data-cats-use]');
    if (use && row) {
      closeMenus();
      var box = row.querySelector('[data-cats-box]');
      save(box, use.dataset.catsUse);
      return;
    }
    var edit = t.closest('[data-cats-edit]');
    if (edit && row) {
      closeMenus();
      openDialog(row.dataset.kind, JSON.parse(row.dataset.fields), edit.dataset.catsEdit);
      return;
    }
    var post = t.closest('[data-cats-post]');
    if (post && row) {
      closeMenus();
      var fields = JSON.parse(row.dataset.fields);
      var verb = post.dataset.catsPost;
      if (verb === 'delete' && !confirm('Delete ' + fields.name + "? This can't be undone. If anything uses it, it stays and you'll be told.")) return;
      var form = page.querySelector('[data-cats-action]');
      form.querySelector('[name=action]').value = row.dataset.kind + '_' + verb;
      form.querySelector('[name=id]').value = fields.id;
      form.submit();
      return;
    }
    var add = t.closest('[data-cats-add]');
    if (add) { openDialog(add.dataset.catsAdd, null); return; }

    var close = t.closest('[data-dialog-close]');
    if (close) close.closest('dialog').close();
  });

  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeMenus(); });
})();
