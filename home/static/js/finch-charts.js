// One theme for every graph (FF-57). Rules: docs/ui/STYLE.md, Graphs. Needs js/vendor/chart-4.4.7.umd.min.js first.
//
//   FinchCharts.line(canvas, {labels, series: [{name, color, data}], small, zero})
//   FinchCharts.stackedBar(canvas, {labels, series, total})       total: the name of the sum, e.g. "Net worth"
//   FinchCharts.share(canvas, {labels, values, colors})          a doughnut, until FF-58 turns it into bars
//   FinchCharts.color.total / homes / investments / cash / debt / moneyIn / moneyOut
//
// Every graph gets markers, a pop-up for the nearest month (pointer, tap, or the arrow keys once the graph has focus)
// with the month, each amount and the change from the month before, short money labels and thin grey gridlines.
(function () {
  if (!window.Chart) return;
  var css = getComputedStyle(document.documentElement);
  function token(name, fallback) { return (css.getPropertyValue(name) || "").trim() || fallback; }

  var color = {
    total: token("--ui-graph-total", "#1d2a2f"),
    homes: token("--ui-graph-homes", "#3a6fb0"),
    investments: token("--ui-graph-investments", "#1f8a68"),
    cash: token("--ui-graph-cash", "#d99a1c"),
    debt: token("--ui-graph-debt", "#54646a"),
    moneyIn: token("--ui-go", "#1f6f5c"),
    moneyOut: token("--ui-soft", "#54646a"),
  };
  var ink = token("--ui-ink", "#1d2a2f"), soft = token("--ui-soft", "#54646a"), card = token("--ui-card", "#fdfefe");
  var grid = "#e3e9e6";

  // The pop-up sits above the highest point of the month, clear of every line; beside them when there is no room above.
  Chart.Tooltip.positioners.clear = function (elements) {
    if (!elements.length) return false;
    var x = elements[0].element.x, top = Math.min.apply(null, elements.map(function (e) { return e.element.y; }));
    // Chart.js places the pop-up before measuring it, so allow for its title, one line per part and the footer.
    var need = Math.max(this.height || 0, 64 + 19 * elements.length);
    if (top - need - 16 >= 0) return { x: x, y: top, xAlign: "center", yAlign: "bottom" };
    var bottom = Math.max.apply(null, elements.map(function (e) { return e.element.y; }));
    return { x: x, y: (top + bottom) / 2, xAlign: x > this.chart.width / 2 ? "right" : "left", yAlign: "center" };
  };

  Chart.defaults.font.family = token("--ui-font", "system-ui, sans-serif");
  Chart.defaults.font.size = 13;
  Chart.defaults.color = soft;
  Chart.defaults.animation = false;
  Chart.defaults.maintainAspectRatio = false;

  function money(v) {
    var n = Math.round(Math.abs(v)).toLocaleString("en-CA");
    return (v < 0 ? "\u2212$" : "$") + n;
  }
  function change(v) { return (v < 0 ? "\u2212" : "+") + money(Math.abs(v)); }
  function short(v) {
    var a = Math.abs(v), s = v < 0 ? "\u2212$" : "$";
    if (a >= 1e6) return s + +(a / 1e6).toFixed(a >= 1e7 ? 0 : 1) + "M";
    if (a >= 1e3) return s + +(a / 1e3).toFixed(a >= 1e4 || a % 1e3 === 0 ? 0 : 1) + "K";   // $1.5K, never $2K twice
    return s + Math.round(a);
  }
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  function months(labels) {   // "2026-06-01" -> "Jun 2026"; other labels stay as they are
    return (labels || []).map(function (l) {
      var m = /^(\d{4})-(\d{2})-\d{2}$/.exec(String(l).trim());
      return m ? MONTHS[+m[2] - 1] + " " + m[1] : l;
    });
  }
  function word(label) { return String(label).split(" ")[0]; }   // "Oct 2026" -> "Oct"

  function scales(opts) {
    return {
      x: { stacked: !!opts.stack, grid: { display: false }, border: { display: false },
           ticks: { maxRotation: 0, autoSkipPadding: 12 } },
      y: { stacked: !!opts.stack, beginAtZero: !!opts.zero || !!opts.stack, border: { display: false },
           grid: { color: grid }, ticks: { maxTicksLimit: opts.small ? 4 : 5, callback: short } },
    };
  }

  // The pop-up: the month, each part, the total when stacked, and the change from the month before.
  function tooltip(opts) {
    return {
      mode: "index", intersect: false, position: "clear", caretPadding: 12,
      backgroundColor: card, titleColor: ink, bodyColor: ink, footerColor: soft, borderColor: "#b9c6c0", borderWidth: 1,
      padding: 10, boxPadding: 4, usePointStyle: true, titleFont: { weight: "600" }, footerFont: { weight: "400" },
      itemSort: opts.stack ? function (a, b) { return b.datasetIndex - a.datasetIndex; } : undefined,
      filter: function (item) { return item.raw !== null && item.raw !== undefined; },
      callbacks: {
        label: function (c) {
          var text = c.dataset.label + ": " + money(c.parsed.y);
          if (opts.series.length > 1 && !opts.stack) {
            var before = c.dataIndex > 0 ? c.dataset.data[c.dataIndex - 1] : null;
            if (before !== null && before !== undefined) text += " (" + change(c.parsed.y - before) + ")";
          }
          return text;
        },
        labelColor: function (c) {
          var k = c.chart.config.type === "line" ? c.dataset.borderColor : c.dataset.backgroundColor;
          return { borderColor: k, backgroundColor: k };
        },
        footer: function (items) {
          if (!items.length) return "";
          var i = items[0].dataIndex, labels = items[0].chart.data.labels, lines = [];
          var at = function (j) {
            if (opts.stack) return opts.series.reduce(function (sum, s) { return sum + (+s.data[j] || 0); }, 0);
            return opts.series.length === 1 ? opts.series[0].data[j] : null;
          };
          var now = at(i), before = i > 0 ? at(i - 1) : null;
          if (opts.stack) lines.push((opts.total || "Total") + ": " + money(now));
          if (now !== null && now !== undefined && before !== null && before !== undefined) {
            lines.push("Change from " + word(labels[i - 1]) + ": " + change(now - before));
          }
          return lines;
        },
      },
    };
  }

  // Arrow keys move the pop-up month by month; Escape hides it.
  function keys(chart, canvas, label) {
    canvas.setAttribute("tabindex", "0");
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", label + ". Use the left and right arrow keys to read each month.");
    var at = -1;
    function show(i) {
      at = i;
      var active = chart.data.datasets.map(function (d, j) { return { datasetIndex: j, index: i }; })
        .filter(function (a) { var v = chart.data.datasets[a.datasetIndex].data[i]; return v !== null && v !== undefined; });
      chart.setActiveElements(active);
      chart.tooltip.setActiveElements(active, { x: 0, y: 0 });
      chart.update();
    }
    canvas.addEventListener("keydown", function (e) {
      var n = chart.data.labels.length, step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (step && n) { e.preventDefault(); show(Math.max(0, Math.min(n - 1, (at < 0 ? n : at) + step))); }
      if (e.key === "Escape") hide();
    });
    function hide() { at = -1; chart.setActiveElements([]); chart.tooltip.setActiveElements([], { x: 0, y: 0 }); chart.update(); }
    canvas.addEventListener("blur", hide);
  }

  function legend(opts) {
    return { display: opts.series.length > 1, position: "top", align: "start",
             labels: { usePointStyle: true, pointStyle: "circle", boxWidth: 8, boxHeight: 8, color: ink } };
  }

  function make(canvas, config, opts) {
    if (typeof canvas === "string") canvas = document.getElementById(canvas);
    if (!canvas) return null;
    config.data.labels = months(config.data.labels);
    var chart = new Chart(canvas, config);
    keys(chart, canvas, opts.label || (opts.series || []).map(function (s) { return s.name; }).join(", "));
    return chart;
  }

  // opts.dots: false for long ranges (the point you hover still shows). A series with dash: true is drawn dashed,
  // for what's expected rather than recorded.
  function line(canvas, opts) {
    var r = opts.dots === false ? 0 : opts.small ? 3 : 4.5;
    return make(canvas, {
      type: "line",
      data: {
        labels: opts.labels,
        datasets: opts.series.map(function (s) {
          return {
            label: s.name, data: s.data, borderColor: s.color, backgroundColor: s.color, borderWidth: 2,
            tension: 0, fill: false, spanGaps: true, pointRadius: r, pointHoverRadius: r ? r + 2.5 : 5,
            borderDash: s.dash ? [6, 5] : [],
            pointBorderColor: card, pointBorderWidth: opts.small ? 0 : 2, pointHoverBorderWidth: opts.small ? 0 : 2,
          };
        }),
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { legend: legend(opts), tooltip: tooltip(opts) },
        scales: scales(opts),
      },
    }, opts);
  }

  function stackedBar(canvas, opts) {
    opts.stack = true;
    var last = opts.series.length - 1;
    return make(canvas, {
      type: "bar",
      data: {
        labels: opts.labels,
        datasets: opts.series.map(function (s, j) {
          return {
            label: s.name, data: s.data, backgroundColor: s.color, hoverBackgroundColor: s.color, borderColor: card,
            hoverBorderColor: card, maxBarThickness: 24,
            borderWidth: j === last ? 0 : { top: 2 }, borderSkipped: false, borderRadius: j === last ? 4 : 0,
            categoryPercentage: 0.7, barPercentage: 0.9,
          };
        }),
      },
      options: {
        interaction: { mode: "index", intersect: false },
        plugins: { legend: legend(opts), tooltip: tooltip(opts) },
        scales: scales(opts),
      },
    }, opts);
  }

  function share(canvas, opts) {
    return make(canvas, {
      type: "doughnut",
      data: { labels: opts.labels, datasets: [{ data: opts.values, backgroundColor: opts.colors, borderColor: card, borderWidth: 2 }] },
      options: {
        maintainAspectRatio: true,
        plugins: {
          legend: { display: false },
          tooltip: Object.assign(tooltip({ series: [{}, {}] }), {
            mode: "nearest", intersect: true,
            callbacks: { label: function (c) { return c.label + ": " + money(c.parsed); } },
          }),
        },
      },
    }, { label: opts.label || opts.labels.join(", ") });
  }

  // One bar a month (FF-59) with level lines across it (an average dashed, a limit), named at the right.
  // opts: labels, data, name, color; picked (index, or -1) fades the other bars; lines: [{ value, name, color, dash }];
  // footer(i): extra lines for the pop-up; onPick(i): a click, a tap or Enter on a month.
  function bars(canvas, opts) {
    var faded = "#a9cbbf", lines = (opts.lines || []).filter(function (l) { return l.value !== null && l.value !== undefined; });
    var colors = opts.data.map(function (_, i) { return opts.picked >= 0 && i !== opts.picked ? faded : opts.color; });
    var levels = {
      id: "levels",
      afterDatasetsDraw: function (chart) {
        var ctx = chart.ctx, area = chart.chartArea, y = chart.scales.y;
        // Names sit beside their lines, pushed apart when two lines are close (an average near the limit)
        var named = lines.map(function (l) { return { l: l, at: y.getPixelForValue(l.value) }; })
          .sort(function (a, b) { return a.at - b.at; });
        named.forEach(function (n, i) { n.text = i ? Math.max(n.at, named[i - 1].text + 32) : n.at; });
        named.forEach(function (n) {
          var l = n.l, at = n.at;
          ctx.save();
          ctx.strokeStyle = l.color; ctx.lineWidth = 1.5; ctx.setLineDash(l.dash ? [6, 4] : []);
          ctx.beginPath(); ctx.moveTo(area.left, at); ctx.lineTo(area.right, at); ctx.stroke();
          ctx.setLineDash([]); ctx.fillStyle = soft; ctx.font = "12px " + Chart.defaults.font.family;
          ctx.fillText(l.name, area.right + 8, n.text - 3);
          ctx.fillText(money(l.value), area.right + 8, n.text + 12);
          ctx.restore();
        });
      },
    };
    var top = Math.max.apply(null, opts.data.concat(lines.map(function (l) { return l.value; })).concat([0]));
    var tip = tooltip({ series: [{ data: opts.data }] });
    tip.callbacks.footer = function (items) { return items.length && opts.footer ? opts.footer(items[0].dataIndex) : ""; };
    var pick = function (i) { if (opts.onPick && i >= 0 && i < opts.data.length) opts.onPick(i); };
    var chart = make(canvas, {
      type: "bar",
      data: { labels: opts.labels, datasets: [{ label: opts.name, data: opts.data, backgroundColor: colors,
        hoverBackgroundColor: colors, maxBarThickness: 28, borderRadius: 4, borderSkipped: "start",
        categoryPercentage: 0.7, barPercentage: 0.9 }] },
      options: {
        layout: { padding: { right: lines.length ? 70 : 0 } },
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { display: false }, tooltip: tip },
        scales: (function () {
          var s = scales({ zero: true });
          s.y.suggestedMax = top * 1.08;
          s.x.ticks.callback = function (v) { return word(this.getLabelForValue(v)); };
          return s;
        })(),
        onClick: function (e, els, c) { pick(Math.round(c.scales.x.getValueForPixel(e.x))); },
        onHover: function (e) { if (opts.onPick) e.native.target.style.cursor = "pointer"; },
      },
      plugins: [levels],
    }, { label: opts.label || opts.name, series: [{}] });
    if (chart) chart.canvas.addEventListener("keydown", function (e) {
      var active = chart.getActiveElements();
      if (e.key === "Enter" && active.length) { e.preventDefault(); pick(active[0].index); }
    });
    return chart;
  }

  window.FinchCharts = { line: line, stackedBar: stackedBar, bars: bars, share: share, color: color, money: money,
                         short: short };
})();
