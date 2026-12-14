/* Интерактивные графики отчёта и меню разделов. Данные лежат в <script class="chart-data">,
   а готовые статичные картинки остаются запасным вариантом: если здесь что-то сломается,
   пользователь увидит их. Скрипт не ходит в сеть и не использует чужих библиотек. */
(function (root) {
  "use strict";

  var DAY_MS = 86400000;
  var NS = "http://www.w3.org/2000/svg";
  var MONTHS = ["янв", "фев", "мар", "апр", "май", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
  var RANGES = [
    { key: "1", label: "1Г", years: 1 },
    { key: "3", label: "3Г", years: 3 },
    { key: "5", label: "5Г", years: 5 },
    { key: "10", label: "10Г", years: 10 },
    { key: "all", label: "Всё", years: null }
  ];

  /* ---------------------------------------------------------------- чистые функции */

  function fmtDate(day) {
    return new Date(day * DAY_MS).toISOString().slice(0, 10);
  }

  function fmtMoney(value) {
    return String(Math.round(value)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  }

  function fmtMult(value) {
    return String(Number(value.toPrecision(3))) + "×";
  }

  function fmtPct(fraction) {
    var v = Math.round(fraction * 1000) / 10;
    return (v === 0 ? 0 : v).toFixed(1) + "%";
  }

  function niceNumber(value, round) {
    var exp = Math.floor(Math.log10(value));
    var f = value / Math.pow(10, exp);
    var nf;
    if (round) nf = f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10;
    else nf = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10;
    return nf * Math.pow(10, exp);
  }

  function linearTicks(min, max, count) {
    if (!(max > min)) return [min];
    var step = niceNumber(niceNumber(max - min, false) / (count - 1), true);
    var first = Math.ceil(min / step - 1e-9);
    var out = [];
    for (var i = 0; first * step + i * step <= max + step * 1e-9; i++) {
      out.push(Number(((first + i) * step).toPrecision(12)));
    }
    return out;
  }

  function logTicks(min, max) {
    var ratio = max / min;
    if (ratio < 3) return linearTicks(min, max, 6);
    var mults = ratio > 300 ? [1] : ratio > 30 ? [1, 3] : [1, 2, 5];
    var out = [];
    for (var k = Math.floor(Math.log10(min)); k <= Math.ceil(Math.log10(max)); k++) {
      for (var j = 0; j < mults.length; j++) {
        var v = Number((mults[j] * Math.pow(10, k)).toPrecision(12));
        if (v >= min * 0.999999 && v <= max * 1.000001) out.push(v);
      }
    }
    return out;
  }

  function timeTicks(minDay, maxDay, maxTicks) {
    var d0 = new Date(minDay * DAY_MS);
    var d1 = new Date(maxDay * DAY_MS);
    var plans = [["d", 7], ["d", 14], ["m", 1], ["m", 3], ["m", 6], ["y", 1], ["y", 2], ["y", 5], ["y", 10], ["y", 20]];

    function make(plan) {
      var unit = plan[0];
      var step = plan[1];
      var out = [];
      if (unit === "d") {
        for (var d = minDay; d <= maxDay; d += step) out.push({ day: d, label: fmtDate(d).slice(5) });
        return out;
      }
      if (unit === "m") {
        var idx = d0.getUTCFullYear() * 12 + d0.getUTCMonth();
        idx = Math.ceil(idx / step) * step;
        for (;; idx += step) {
          var y = Math.floor(idx / 12);
          var m = idx % 12;
          var day = Date.UTC(y, m, 1) / DAY_MS;
          if (day > maxDay) break;
          if (day >= minDay) out.push({ day: day, label: m === 0 ? String(y) : MONTHS[m] });
        }
        return out;
      }
      for (var yr = Math.ceil(d0.getUTCFullYear() / step) * step; yr <= d1.getUTCFullYear(); yr += step) {
        var dy = Date.UTC(yr, 0, 1) / DAY_MS;
        if (dy >= minDay && dy <= maxDay) out.push({ day: dy, label: String(yr) });
      }
      return out;
    }

    for (var i = 0; i < plans.length; i++) {
      var ticks = make(plans[i]);
      if (ticks.length >= 2 && ticks.length <= maxTicks) return ticks;
    }
    return [{ day: minDay, label: fmtDate(minDay) }, { day: maxDay, label: fmtDate(maxDay) }];
  }

  /* Индексы точек для рисования: если точек больше, чем пикселей, в каждом столбце
     пикселей оставляются самая низкая и самая высокая, чтобы не потерять пики. */
  function decimate(values, i0, i1, width) {
    var count = i1 - i0 + 1;
    var out = [];
    if (count <= width * 2) {
      for (var i = i0; i <= i1; i++) out.push(i);
      return out;
    }
    var size = count / width;
    out.push(i0);
    for (var b = 0; b < width; b++) {
      var from = i0 + Math.floor(b * size);
      var to = Math.min(i1, i0 + Math.floor((b + 1) * size) - 1);
      var lo = from;
      var hi = from;
      for (var k = from; k <= to; k++) {
        if (values[k] < values[lo]) lo = k;
        if (values[k] > values[hi]) hi = k;
      }
      if (lo < hi) out.push(lo, hi);
      else if (hi < lo) out.push(hi, lo);
      else out.push(lo);
    }
    out.push(i1);
    var seen = {};
    return out.filter(function (idx) {
      if (seen[idx]) return false;
      seen[idx] = true;
      return true;
    });
  }

  function lowerBound(sorted, target) {
    var lo = 0;
    var hi = sorted.length;
    while (lo < hi) {
      var mid = (lo + hi) >> 1;
      if (sorted[mid] < target) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  function nearestIndex(sorted, target, from) {
    var i = Math.max(from, Math.min(sorted.length - 1, lowerBound(sorted, target)));
    if (i > from && Math.abs(sorted[i - 1] - target) <= Math.abs(sorted[i] - target)) return i - 1;
    return i;
  }

  /* Первый индекс окна: «Всё» - с начала, иначе последние N лет. */
  function windowStart(dates, years) {
    if (!years) return 0;
    var from = dates[dates.length - 1] - years * 365.25;
    var i = lowerBound(dates, from);
    return i >= dates.length - 1 ? 0 : i;
  }

  /* Просадка от прежнего максимума, считая с начала окна. */
  function drawdownFrom(values, i0) {
    var out = new Array(values.length);
    var peak = values[i0];
    for (var i = i0; i < values.length; i++) {
      if (values[i] > peak) peak = values[i];
      out[i] = values[i] / peak - 1;
    }
    return out;
  }

  /* ---------------------------------------------------------------------- рисование */

  function el(doc, tag, attrs, svg) {
    var node = svg ? doc.createElementNS(NS, tag) : doc.createElement(tag);
    for (var key in attrs) {
      if (attrs[key] === null || attrs[key] === undefined) continue;
      if (key === "text") node.textContent = attrs[key];
      else node.setAttribute(key, attrs[key]);
    }
    return node;
  }

  function colorStyle(series) {
    return "--c-light:" + series.light + ";--c-dark:" + series.dark;
  }

  function ChartView(container, model, state) {
    this.container = container;
    this.model = model;
    this.state = state;
    this.kind = container.getAttribute("data-chart");
    this.doc = container.ownerDocument;
    this.live = container.querySelector(".chart-live");
    this.build();
  }

  ChartView.prototype.build = function () {
    var self = this;
    var doc = this.doc;
    var model = this.model;
    this.live.innerHTML = "";

    var bar = el(doc, "div", { "class": "chart-toolbar" });
    var ranges = el(doc, "div", { "class": "seg", role: "group", "aria-label": "Период" });
    this.rangeButtons = RANGES.map(function (r) {
      var span = (model.dates[model.dates.length - 1] - model.dates[0]) / 365.25;
      var button = el(doc, "button", { type: "button", "data-range": r.key, text: r.label });
      if (r.years && r.years >= span) button.setAttribute("disabled", "");
      button.addEventListener("click", function () {
        self.state.set({ range: r.key });
      });
      ranges.appendChild(button);
      return button;
    });
    bar.appendChild(ranges);
    if (this.kind === "equity") {
      this.logButton = el(doc, "button", { type: "button", "class": "toggle", text: "Лог. шкала" });
      this.logButton.addEventListener("click", function () {
        self.state.set({ log: !self.state.log });
      });
      bar.appendChild(this.logButton);
    }
    this.live.appendChild(bar);

    var legend = el(doc, "div", { "class": "chart-legend" });
    this.legendButtons = model.series.map(function (series, index) {
      var button = el(doc, "button", { type: "button", "class": "legend-item", "data-series": String(index) });
      button.appendChild(el(doc, "span", { "class": series.market ? "swatch dashed" : "swatch", style: colorStyle(series) }));
      button.appendChild(el(doc, "span", { text: series.name }));
      button.addEventListener("click", function () {
        self.state.toggle(index);
      });
      legend.appendChild(button);
      return button;
    });
    this.costButton = null;
    if (this.kind === "equity" && model.series[0] && model.series[0].cost) {
      this.costButton = el(doc, "button", { type: "button", "class": "legend-item", "data-series": "cost" });
      this.costButton.appendChild(el(doc, "span", { "class": "swatch dashed", style: colorStyle(model.series[0]) }));
      this.costButton.appendChild(el(doc, "span", { text: model.series[0].name + ": вложено" }));
      this.costButton.addEventListener("click", function () {
        self.state.toggle("cost");
      });
      legend.appendChild(this.costButton);
    }
    this.live.appendChild(legend);

    this.stage = el(doc, "div", { "class": "chart-stage" });
    this.live.appendChild(this.stage);
    this.tip = el(doc, "div", { "class": "chart-tip", hidden: "" });
    this.stage.appendChild(this.tip);
  };

  ChartView.prototype.syncControls = function () {
    var state = this.state;
    this.rangeButtons.forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.getAttribute("data-range") === state.range));
    });
    if (this.logButton) this.logButton.setAttribute("aria-pressed", String(state.log));
    this.legendButtons.forEach(function (b, i) {
      b.setAttribute("aria-pressed", String(!state.hidden[i]));
    });
    if (this.costButton) this.costButton.setAttribute("aria-pressed", String(!state.hidden.cost));
  };

  ChartView.prototype.render = function () {
    var model = this.model;
    var state = this.state;
    var doc = this.doc;
    var dates = model.dates;
    var last = dates.length - 1;
    var years = null;
    for (var r = 0; r < RANGES.length; r++) if (RANGES[r].key === state.range) years = RANGES[r].years;
    var i0 = windowStart(dates, years);
    var d0 = dates[i0];
    var d1 = dates[last];

    var width = Math.max(300, Math.floor(this.stage.clientWidth || this.container.clientWidth || 820));
    var height = width < 560 ? 290 : 370;
    var m = { l: 58, r: 16, t: 12, b: 30 };
    var plotW = width - m.l - m.r;
    var plotH = height - m.t - m.b;
    var isEquity = this.kind === "equity";
    var useLog = isEquity && state.log;

    // Данные окна: доход относительно начала окна или просадка от максимума
    var visible = [];
    var lo = Infinity;
    var hi = -Infinity;
    model.series.forEach(function (series, index) {
      if (state.hidden[index]) return;
      var ys;
      if (isEquity) {
        ys = new Array(series.values.length);
        for (var i = i0; i <= last; i++) ys[i] = series.values[i] / series.values[i0];
      } else {
        ys = drawdownFrom(series.values, i0);
      }
      for (var k = i0; k <= last; k++) {
        if (ys[k] < lo) lo = ys[k];
        if (ys[k] > hi) hi = ys[k];
      }
      visible.push({ series: series, index: index, ys: ys });
    });
    var costLevel = null;
    var first = model.series[0];
    if (isEquity && first && first.cost && !state.hidden.cost) {
      costLevel = first.cost / first.values[i0];
      lo = Math.min(lo, costLevel);
      hi = Math.max(hi, costLevel);
    }
    if (!visible.length) {
      lo = isEquity ? 0.9 : -0.1;
      hi = isEquity ? 1.1 : 0;
    }
    if (!isEquity) hi = 0;
    var vmin;
    var vmax;
    if (useLog) {
      vmin = lo / 1.06;
      vmax = hi * 1.06;
    } else if (isEquity) {
      var pad = (hi - lo || 0.1) * 0.06;
      vmin = lo - pad;
      vmax = hi + pad;
    } else {
      vmin = Math.min(lo * 1.1, -0.01);
      vmax = 0;
    }
    function fy(v) {
      return useLog ? Math.log(v) : v;
    }
    var span = fy(vmax) - fy(vmin) || 1;
    function sx(day) {
      return m.l + ((day - d0) / (d1 - d0 || 1)) * plotW;
    }
    function sy(v) {
      return m.t + (1 - (fy(v) - fy(vmin)) / span) * plotH;
    }

    var svg = el(doc, "svg", { width: width, height: height, viewBox: "0 0 " + width + " " + height, role: "img",
      "aria-label": isEquity ? "График капитала" : "График просадки" }, true);

    // Сетка и подписи осей
    var yTicks = isEquity ? (useLog ? logTicks(vmin, vmax) : linearTicks(vmin, vmax, 6)) : linearTicks(vmin, 0, 6);
    yTicks.forEach(function (v) {
      if (v < vmin - 1e-9 || v > vmax + 1e-9) return;
      var y = sy(v);
      svg.appendChild(el(doc, "line", { "class": "grid", x1: m.l, x2: width - m.r, y1: y, y2: y }, true));
      svg.appendChild(el(doc, "text", { "class": "axis-label", x: m.l - 8, y: y + 4, "text-anchor": "end",
        text: isEquity ? fmtMult(v) : fmtPct(v) }, true));
    });
    timeTicks(d0, d1, Math.max(3, Math.floor(plotW / 90))).forEach(function (t) {
      var x = sx(t.day);
      svg.appendChild(el(doc, "line", { "class": "grid grid-x", x1: x, x2: x, y1: m.t, y2: m.t + plotH }, true));
      svg.appendChild(el(doc, "text", { "class": "axis-label", x: x, y: height - 8, "text-anchor": "middle",
        text: t.label }, true));
    });

    // Линии
    function pathOf(ys) {
      var idx = decimate(ys, i0, last, plotW);
      return idx.map(function (i, n) {
        return (n ? "L" : "M") + sx(dates[i]).toFixed(1) + " " + sy(ys[i]).toFixed(1);
      }).join("");
    }
    visible.forEach(function (v) {
      var d = pathOf(v.ys);
      if (!isEquity && !v.series.market) {  // у линии рынка заливки нет: она для сравнения
        svg.appendChild(el(doc, "path", { "class": "series-area", style: colorStyle(v.series),
          d: d + "L" + sx(d1).toFixed(1) + " " + sy(0).toFixed(1) + "L" + sx(d0).toFixed(1) + " " + sy(0).toFixed(1) + "Z" }, true));
      }
      svg.appendChild(el(doc, "path", { "class": v.series.market ? "series-line market-line" : "series-line",
        style: colorStyle(v.series), d: d }, true));
    });
    if (costLevel !== null) {
      var yc = sy(costLevel);
      svg.appendChild(el(doc, "line", { "class": "series-line cost-line", style: colorStyle(first),
        x1: m.l, x2: width - m.r, y1: yc, y2: yc }, true));
    }

    // Наведение
    var hoverLine = el(doc, "line", { "class": "hover-line", y1: m.t, y2: m.t + plotH, x1: 0, x2: 0, visibility: "hidden" }, true);
    svg.appendChild(hoverLine);
    var dots = visible.map(function (v) {
      var dot = el(doc, "circle", { "class": "hover-dot", r: 4, style: colorStyle(v.series), visibility: "hidden" }, true);
      svg.appendChild(dot);
      return dot;
    });
    var overlay = el(doc, "rect", { "class": "overlay", x: m.l, y: m.t, width: plotW, height: plotH, fill: "transparent" }, true);
    svg.appendChild(overlay);

    var tip = this.tip;
    var stage = this.stage;
    function hide() {
      hoverLine.setAttribute("visibility", "hidden");
      dots.forEach(function (d) { d.setAttribute("visibility", "hidden"); });
      tip.setAttribute("hidden", "");
    }
    function show(clientX) {
      var box = svg.getBoundingClientRect();
      var scale = box.width ? box.width / width : 1;
      var px = (clientX - box.left) / scale;
      var day = d0 + ((px - m.l) / plotW) * (d1 - d0);
      var i = nearestIndex(dates, day, i0);
      var x = sx(dates[i]);
      hoverLine.setAttribute("x1", x);
      hoverLine.setAttribute("x2", x);
      hoverLine.setAttribute("visibility", "visible");
      var rows = [];
      visible.forEach(function (v, n) {
        dots[n].setAttribute("cx", x);
        dots[n].setAttribute("cy", sy(v.ys[i]));
        dots[n].setAttribute("visibility", "visible");
        rows.push({ series: v.series, text: isEquity
          ? fmtMult(v.ys[i]) + " · " + fmtMoney(v.series.values[i])
          : fmtPct(v.ys[i]) });
      });
      tip.innerHTML = "";
      tip.appendChild(el(doc, "div", { "class": "tip-date", text: fmtDate(dates[i]) }));
      rows.forEach(function (row) {
        var line = el(doc, "div", { "class": "tip-row" });
        line.appendChild(el(doc, "span", { "class": "swatch", style: colorStyle(row.series) }));
        line.appendChild(el(doc, "span", { "class": "tip-name", text: row.series.name }));
        line.appendChild(el(doc, "b", { text: row.text }));
        tip.appendChild(line);
      });
      tip.removeAttribute("hidden");
      var shown = x * scale;
      var tipWidth = tip.offsetWidth || 170;
      var left = shown + 14;
      if (left + tipWidth > (stage.clientWidth || width) - 4) left = shown - tipWidth - 14;
      tip.style.left = Math.max(4, left) + "px";
      tip.style.top = "14px";
    }
    overlay.addEventListener("mousemove", function (e) { show(e.clientX); });
    overlay.addEventListener("mouseleave", hide);
    overlay.addEventListener("touchstart", function (e) { show(e.touches[0].clientX); }, { passive: true });
    overlay.addEventListener("touchmove", function (e) { show(e.touches[0].clientX); }, { passive: true });
    overlay.addEventListener("touchend", hide);

    this.stage.querySelectorAll("svg").forEach(function (old) { old.remove(); });
    this.stage.insertBefore(svg, this.tip);
    this.svg = svg;
    this.syncControls();
  };

  /* ----------------------------------------------------------------------- запуск */

  function parseModel(doc) {
    var script = doc.querySelector("script.chart-data");
    if (!script) return null;
    var model = JSON.parse(script.textContent);
    if (!model.dates || !model.dates.length || !model.series || !model.series.length) return null;
    return model;
  }

  function initCharts(doc) {
    var model;
    try {
      model = parseModel(doc);
    } catch (error) {
      if (root.console) root.console.error("sp500-sim: не удалось прочитать данные графиков", error);
      return [];
    }
    if (!model) return [];
    var views = [];
    var state = {
      range: "all",
      log: true,
      hidden: {},
      set: function (patch) {
        for (var key in patch) this[key] = patch[key];
        redraw();
      },
      toggle: function (key) {
        var visibleNow = model.series.filter(function (s, i) { return !state.hidden[i]; }).length;
        if (key !== "cost" && !state.hidden[key] && visibleNow <= 1) return;  // хотя бы одна линия остаётся
        state.hidden[key] = !state.hidden[key];
        redraw();
      }
    };
    function redraw() {
      views.forEach(function (view) { view.render(); });
    }
    var containers = doc.querySelectorAll(".chart[data-chart]");
    for (var i = 0; i < containers.length; i++) {
      var container = containers[i];
      if (container.getAttribute("data-ready")) continue;
      try {
        var view = new ChartView(container, model, state);
        views.push(view);
      } catch (error) {
        if (root.console) root.console.error("sp500-sim: график не построен", error);
      }
    }
    // Показываем интерактивные графики только после того, как они нарисовались без ошибок
    views.slice().forEach(function (view) {
      try {
        view.render();
        view.container.classList.add("live");
        view.container.setAttribute("data-ready", "1");
      } catch (error) {
        views.splice(views.indexOf(view), 1);
        if (root.console) root.console.error("sp500-sim: график не нарисован", error);
      }
    });
    if (views.length && root.addEventListener) {
      var timer = null;
      var resize = function () {
        if (timer) root.clearTimeout(timer);
        timer = root.setTimeout(redraw, 120);
      };
      root.addEventListener("resize", resize);
    }
    return views;
  }

  /* Меню разделов: подсвечивает тот раздел, который сейчас на экране. */
  function initSectionNav(doc) {
    var nav = doc.querySelector(".section-nav");
    if (!nav || !root.IntersectionObserver) return;
    var links = {};
    nav.querySelectorAll("a[href^='#']").forEach(function (a) {
      links[a.getAttribute("href").slice(1)] = a;
    });
    var observer = new root.IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        Object.keys(links).forEach(function (id) { links[id].classList.remove("active"); });
        var link = links[entry.target.id];
        if (link) {
          link.classList.add("active");
          if (link.scrollIntoView && nav.scrollWidth > nav.clientWidth) {
            link.scrollIntoView({ block: "nearest", inline: "center" });
          }
        }
      });
    }, { rootMargin: "-25% 0px -65% 0px" });
    Object.keys(links).forEach(function (id) {
      var section = doc.getElementById(id);
      if (section) observer.observe(section);
    });
  }

  function init() {
    var doc = root.document;
    if (!doc) return;
    initCharts(doc);
    initSectionNav(doc);
  }

  var api = {
    fmtDate: fmtDate, fmtMoney: fmtMoney, fmtMult: fmtMult, fmtPct: fmtPct,
    linearTicks: linearTicks, logTicks: logTicks, timeTicks: timeTicks, decimate: decimate,
    lowerBound: lowerBound, nearestIndex: nearestIndex, windowStart: windowStart,
    drawdownFrom: drawdownFrom, initCharts: initCharts, initSectionNav: initSectionNav, init: init
  };
  root.SimCharts = api;

  if (root.document) {
    if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", init);
    else init();
  }
})(typeof window !== "undefined" ? window : this);
