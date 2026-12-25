// The import review page (FF-48): rows in three cards, Needs you, Sorted for you, Already entered.
// Every row keeps all its form fields, folded or not, so the formset posts whole. One listener on the
// form handles every row, split parts included.
(function () {
    "use strict";
    const form = document.querySelector("[data-imp-form]");
    if (!form) return;

    const totalForms = form.querySelector("input[name='form-TOTAL_FORMS']");
    const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

    const field = (item, name) => item.querySelector(`[name$='-${name}']`);
    const items = () => Array.from(form.querySelectorAll("[data-imp-item]"));
    const kindOf = (item) => (field(item, "entry_type") || {}).value || "expense";
    const isSkipped = (item) => !!(field(item, "skip") && field(item, "skip").value && field(item, "skip").value !== "False");
    const group = (key) => form.querySelector(`[data-imp-group='${key}']`);

    function money(value, plus) {
        const n = parseFloat(String(value || "").replace(/,/g, ""));
        if (isNaN(n)) return "";
        const text = "$" + Math.abs(n).toLocaleString("en-CA", {minimumFractionDigits: 2, maximumFractionDigits: 2});
        return n < 0 ? "\u2212" + text : (plus && n > 0 ? "+" + text : text);
    }

    function day(value) {
        const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
        if (!m) return value || "";
        const text = `${MONTHS[+m[2] - 1]} ${+m[3]}`;
        return +m[1] === new Date().getFullYear() ? text : `${text}, ${m[1]}`;
    }

    function selectedText(select) {
        return select && select.value ? select.options[select.selectedIndex].text : "";
    }

    // What's picked for the row's type: a category, an income category, or a transfer's accounts.
    function chosen(item) {
        const kind = kindOf(item);
        if (kind === "income") return {value: field(item, "income_source").value, text: selectedText(field(item, "income_source"))};
        if (kind === "transfer") {
            const from = field(item, "from_account"), to = field(item, "to_account");
            if (to.value) return {value: "t", text: "Transfer to " + selectedText(to)};
            if (from.value) return {value: "t", text: "Transfer from " + selectedText(from)};
            return {value: "", text: ""};
        }
        return {value: field(item, "expense_category").value, text: selectedText(field(item, "expense_category"))};
    }

    function sync(item) {
        const kind = kindOf(item);
        item.querySelectorAll("[data-for]").forEach((el) => {
            el.hidden = !el.dataset.for.split(" ").includes(kind);
        });
        const pick = chosen(item);
        let matched = false;
        item.querySelectorAll("[data-imp-pick]").forEach((chip) => {
            chip.hidden = chip.dataset.kind !== kind;
            const on = !chip.hidden && chip.dataset.impPick === pick.value;
            matched = matched || on;
            chip.classList.toggle("on", on);
            chip.setAttribute("aria-pressed", on ? "true" : "false");
        });
        if (pick.value) item.classList.remove("is-missing");
        const chosenChip = item.querySelector("[data-imp-chosen]");
        chosenChip.hidden = matched || !pick.value;
        chosenChip.textContent = pick.text;
        item.querySelector("[data-imp-vendor]").textContent = field(item, "vendor_name").value || "(no name)";
        item.querySelector("[data-imp-date]").textContent = day(field(item, "date").value);
        item.querySelector("[data-imp-amt]").textContent = money(field(item, "amount").value, kind === "income");
        const acct = item.querySelector("[data-imp-acct]");
        if (acct) acct.textContent = selectedText(field(item, "bank_account"));
    }

    function toggle(item, open) {
        const panel = item.querySelector("[data-imp-edit]");
        const button = item.querySelector("[data-imp-toggle]");
        open = open === undefined ? panel.hidden : open;
        panel.hidden = !open;
        button.setAttribute("aria-expanded", open ? "true" : "false");
    }

    function counts() {
        let fresh = 0;
        ["needs", "sorted", "skipped"].forEach((key) => {
            const section = group(key);
            const n = section.querySelectorAll("[data-imp-item]").length;
            section.querySelector("[data-imp-count]").textContent = n;
            section.hidden = n === 0;
            if (key !== "skipped") fresh += n;
        });
        form.querySelectorAll("[data-imp-go]").forEach((button) => {
            button.textContent = `Import ${fresh} transaction${fresh === 1 ? "" : "s"}`;
        });
    }

    function skip(item) {
        field(item, "skip").value = "on";
        item.classList.add("is-skipped");
        toggle(item, false);
        item.querySelector("[data-imp-skip]").hidden = true;
        if (!item.querySelector("[data-imp-anyway]")) {
            const anyway = document.createElement("button");
            anyway.type = "button";
            anyway.className = "ui-btn ui-imp-anyway";
            anyway.dataset.impAnyway = "";
            anyway.textContent = "Import anyway";
            item.querySelector(".ui-imp-chips").appendChild(anyway);
        }
        group("skipped").querySelector("[data-imp-list]").appendChild(item);
        counts();
        splitNotes();
    }

    function bringBack(item) {
        field(item, "skip").value = "";
        item.classList.remove("is-skipped");
        item.querySelectorAll(".already-badge, [data-imp-anyway]").forEach((el) => el.remove());
        item.querySelector("[data-imp-skip]").hidden = false;
        const where = chosen(item).value ? "sorted" : "needs";
        group(where).querySelector("[data-imp-list]").appendChild(item);
        counts();
        splitNotes();
        if (where === "needs") toggle(item, true);
    }

    // Arnprior or Foxview categories mean that house's shared unit.
    function rentalFromCategory(item) {
        if (kindOf(item) !== "expense") return;
        const text = selectedText(field(item, "expense_category"));
        const unit = field(item, "expense_rental_unit");
        const house = ["Arnprior", "Foxview"].find((name) => text.includes(name));
        if (!house || !unit) return;
        const option = Array.from(unit.options).find((o) => o.text.includes(house) && o.text.includes("Shared/Common"));
        if (option) unit.value = option.value;
    }

    // Split: a copy of the row right under it, for the second part. The two amounts should add up.
    function split(item) {
        const amount = parseFloat(field(item, "amount").value || "0");
        if (!(amount > 0)) {
            problem("Split needs an amount above $0 on the row first.");
            return;
        }
        const index = parseInt(totalForms.value, 10);
        const old = /^form-(\d+)-/.exec(field(item, "amount").name)[1];
        totalForms.value = index + 1;
        const copy = item.cloneNode(true);
        copy.querySelectorAll("[name], [id], label[for]").forEach((el) => {
            ["name", "id", "htmlFor"].forEach((attr) => {
                if (el[attr]) el[attr] = el[attr].replace(`form-${old}-`, `form-${index}-`);
            });
        });
        let groupId = field(item, "split_group_id").value;
        if (!groupId) {
            groupId = `grp-${Date.now()}-${old}`;
            field(item, "split_group_id").value = groupId;
        }
        field(copy, "split_group_id").value = groupId;
        field(copy, "is_split_child").value = "on";
        item.dataset.original = copy.dataset.original = amount.toFixed(2);
        ["expense_category", "income_source"].forEach((name) => { field(copy, name).value = ""; });
        field(copy, "amount").value = "0.00";
        field(copy, "skip").value = "";
        copy.classList.remove("is-skipped");
        copy.querySelectorAll(".row-badges, [data-imp-anyway]").forEach((el) => el.remove());
        copy.querySelector("[data-imp-skip]").hidden = false;
        item.after(copy);
        sync(copy);
        toggle(copy, true);
        splitNotes();
        counts();
        field(copy, "amount").focus();
        field(copy, "amount").select();
    }

    function splitNotes() {
        const groups = {};
        items().forEach((item) => {
            const id = field(item, "split_group_id").value;
            const note = item.querySelector("[data-imp-splitnote]");
            note.hidden = true;
            if (id && !isSkipped(item)) (groups[id] = groups[id] || []).push(item);
        });
        Object.values(groups).forEach((parts) => {
            if (parts.length < 2) return;
            const original = parseFloat(parts[0].dataset.original || "0");
            const sum = parts.reduce((total, part) => total + (parseFloat(field(part, "amount").value) || 0), 0);
            parts.forEach((part, i) => {
                const note = part.querySelector("[data-imp-splitnote]");
                const off = original > 0 && Math.abs(sum - original) > 0.005;
                note.hidden = false;
                note.classList.toggle("ui-warn", off);
                note.textContent = `Split part ${i + 1} of ${parts.length}` +
                    (off ? `: the parts add up to ${money(sum)}, not ${money(original)}` : "");
            });
        });
    }

    // Once every row has its category, the warning from Import goes away.
    function recheck() {
        const box = form.querySelector("[data-imp-problem]");
        if (box.hidden) return;
        if (!items().some((item) => !isSkipped(item) && !chosen(item).value)) problem("");
    }

    function problem(text) {
        const box = form.querySelector("[data-imp-problem]");
        box.textContent = text;
        box.hidden = !text;
        if (text) box.scrollIntoView({block: "center", behavior: "smooth"});
    }

    form.addEventListener("click", (event) => {
        const target = event.target.closest("button");
        if (!target) return;
        const item = target.closest("[data-imp-item]");
        if (target.matches("[data-imp-show]")) {
            const list = group("skipped").querySelector("[data-imp-list]");
            list.hidden = !list.hidden;
            target.textContent = list.hidden ? "Show" : "Hide";
            target.setAttribute("aria-expanded", list.hidden ? "false" : "true");
        } else if (!item) {
            return;
        } else if (target.matches("[data-imp-toggle]")) {
            toggle(item);
        } else if (target.matches("[data-imp-pick]")) {
            field(item, "expense_category").value = target.dataset.impPick;
            rentalFromCategory(item);
            sync(item);
        } else if (target.matches("[data-imp-chosen], [data-imp-other]")) {
            toggle(item, true);
            const select = item.querySelector(`[data-for~='${kindOf(item)}'] select`);
            if (select) select.focus();
        } else if (target.matches("[data-imp-skip]")) {
            skip(item);
        } else if (target.matches("[data-imp-anyway]")) {
            bringBack(item);
        } else if (target.matches("[data-imp-split]")) {
            split(item);
        }
        recheck();
    });

    form.addEventListener("change", (event) => {
        const item = event.target.closest("[data-imp-item]");
        if (!item) return;
        if (event.target.name && event.target.name.endsWith("-expense_category")) rentalFromCategory(item);
        sync(item);
        recheck();
    });

    form.addEventListener("input", (event) => {
        const item = event.target.closest("[data-imp-item]");
        if (!item) return;
        sync(item);
        if (event.target.name && event.target.name.endsWith("-amount")) splitNotes();
    });

    // A row still missing its category stops the import, and the page says which.
    form.addEventListener("submit", (event) => {
        const missing = items().filter((item) => !isSkipped(item) && !chosen(item).value);
        if (!missing.length) return;
        event.preventDefault();
        const names = missing.slice(0, 5).map((item) => field(item, "vendor_name").value || "a row");
        const more = missing.length > 5 ? ` and ${missing.length - 5} more` : "";
        problem(`${missing.length} row${missing.length === 1 ? "" : "s"} still need${missing.length === 1 ? "s" : ""} a category: ${names.join(", ")}${more}.`);
        missing.forEach((item) => item.classList.add("is-missing"));
        toggle(missing[0], true);
    });

    items().forEach((item) => { sync(item); rentalFromCategory(item); });
    splitNotes();
    counts();
})();
