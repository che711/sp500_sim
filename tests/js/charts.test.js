"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const { JSDOM } = require("jsdom");

const CODE = fs.readFileSync(path.join(__dirname, "../../src/sp500_sim/charts.js"), "utf8");

function load(html) {
  const dom = new JSDOM(html || "<!doctype html><body></body>", { runScripts: "outside-only", pretendToBeVisual: true });
  const errors = [];
  dom.window.console.error = (...args) => errors.push(args.join(" "));
  dom.window.eval(CODE);
  return { window: dom.window, charts: dom.window.SimCharts, document: dom.window.document, errors };
}

const DAY0 = 18262; // 2020-01-01

function model(days = 900, extra = {}) {
  const dates = Array.from({ length: days }, (_, i) => DAY0 + i);
  const wave = (a, b) => dates.map((_, i) => Math.round((1000 + a * i + b * Math.sin(i / 17) * 40) * 100) / 100);
  return {
    dates,
    series: [
      { name: "Мой портфель", light: "#7d6fe0", dark: "#a99bff", values: wave(2, 3), cost: 1200 },
      { name: "Просто SPY", light: "#4a9fe0", dark: "#6cb6ff", values: wave(1.2, 5), cost: null },
      ...(extra.third ? [{ name: "Третья", light: "#e0709f", dark: "#ff8fb8", values: wave(0.5, 2), cost: null }] : []),
    ],
  };
}

function page(m) {
  return `<!doctype html><body>
    <script type="application/json" class="chart-data">${JSON.stringify(m)}</script>
    <div class="chart" data-chart="equity"><div class="chart-live"></div><div class="chart-fallback">fallback-eq</div></div>
    <div class="chart" data-chart="drawdown"><div class="chart-live"></div><div class="chart-fallback">fallback-dd</div></div>
  </body>`;
}

// ------------------------------------------------------------------ чистые функции

test("linearTicks gives round numbers inside the range", () => {
  const { charts } = load();
  assert.deepStrictEqual(Array.from(charts.linearTicks(0, 10, 6)), [0, 2, 4, 6, 8, 10]);
  assert.deepStrictEqual(Array.from(charts.linearTicks(-0.5, 0, 6)), [-0.5, -0.4, -0.3, -0.2, -0.1, 0]);
  const ticks = charts.linearTicks(0.93, 1.47, 6);
  assert.ok(ticks.length >= 3 && ticks.every((t) => t >= 0.93 && t <= 1.47));
});

test("logTicks picks decades on wide ranges and plain steps on narrow ones", () => {
  const { charts } = load();
  assert.deepStrictEqual(Array.from(charts.logTicks(0.5, 4)), [0.5, 1, 2]);
  assert.deepStrictEqual(Array.from(charts.logTicks(0.2, 60)), [0.3, 1, 3, 10, 30]);
  const narrow = charts.logTicks(0.7, 1.5);
  assert.ok(narrow.length >= 3 && narrow.every((t) => t >= 0.7 && t <= 1.5));
});

test("timeTicks switches from months to years as the span grows", () => {
  const { charts } = load();
  const short = charts.timeTicks(DAY0, DAY0 + 365, 8);
  assert.ok(short.length >= 2 && short.length <= 8);
  assert.ok(short.some((t) => /^(янв|фев|мар|апр|май|июн|июл|авг|сен|окт|ноя|дек|2020|2021)$/.test(t.label)));
  const long = charts.timeTicks(DAY0, DAY0 + 365 * 12, 8);
  assert.ok(long.length <= 8 && long.every((t) => /^\d{4}$/.test(t.label)));
  for (const ticks of [short, long]) {
    for (let i = 1; i < ticks.length; i++) assert.ok(ticks[i].day > ticks[i - 1].day);
  }
});

test("decimate keeps every point when there are few and the extremes when there are many", () => {
  const { charts } = load();
  const few = [1, 2, 3, 4, 5];
  assert.deepStrictEqual(Array.from(charts.decimate(few, 0, 4, 100)), [0, 1, 2, 3, 4]);

  const many = Array.from({ length: 10000 }, (_, i) => Math.sin(i / 50) * 10);
  many[4321] = 99; // пик, который нельзя потерять
  many[7777] = -99;
  const idx = charts.decimate(many, 0, 9999, 200);
  assert.ok(idx.length <= 2 * 200 + 4, `слишком много точек: ${idx.length}`);
  assert.ok(idx.includes(4321) && idx.includes(7777) && idx[0] === 0 && idx[idx.length - 1] === 9999);
  for (let i = 1; i < idx.length; i++) assert.ok(idx[i] > idx[i - 1]);
});

test("search helpers", () => {
  const { charts } = load();
  const dates = [10, 20, 30, 40];
  assert.strictEqual(charts.lowerBound(dates, 25), 2);
  assert.strictEqual(charts.nearestIndex(dates, 26, 0), 2);
  assert.strictEqual(charts.nearestIndex(dates, 24, 0), 1);
  assert.strictEqual(charts.nearestIndex(dates, 5, 0), 0);
  assert.strictEqual(charts.nearestIndex(dates, 99, 0), 3);
  assert.strictEqual(charts.nearestIndex(dates, 12, 2), 2); // левее окна не уходим
});

test("windowStart", () => {
  const { charts } = load();
  const dates = Array.from({ length: 365 * 4 }, (_, i) => DAY0 + i);
  assert.strictEqual(charts.windowStart(dates, null), 0);
  const i = charts.windowStart(dates, 1);
  assert.ok(Math.abs(dates[dates.length - 1] - dates[i] - 365.25) < 2);
  assert.strictEqual(charts.windowStart(dates, 10), 0); // период длиннее данных: всё
});

test("drawdownFrom counts from the window start", () => {
  const { charts } = load();
  assert.deepStrictEqual(Array.from(charts.drawdownFrom([100, 120, 60, 90], 0)), [0, 0, -0.5, -0.25]);
  // С начала окна прежний максимум забывается: 60 -> 90 уже новый максимум
  const part = charts.drawdownFrom([100, 120, 60, 90], 2);
  assert.strictEqual(part[2], 0);
  assert.strictEqual(part[3], 0);
  const down = charts.drawdownFrom([100, 120, 60, 54], 2);
  assert.ok(Math.abs(down[3] - -0.1) < 1e-12);
});

test("formatting", () => {
  const { charts } = load();
  assert.strictEqual(charts.fmtMult(1.5), "1.5×");
  assert.strictEqual(charts.fmtMult(2), "2×");
  assert.strictEqual(charts.fmtMult(0.7000000001), "0.7×");
  assert.strictEqual(charts.fmtPct(-0.1234), "-12.3%");
  assert.strictEqual(charts.fmtPct(-0.00001), "0.0%"); // без «-0.0%»
  assert.strictEqual(charts.fmtMoney(1234567.4), "1 234 567");
  assert.strictEqual(charts.fmtDate(DAY0), "2020-01-01");
});

// ---------------------------------------------------------------------- рисование

test("charts are built, shown and the static fallback is hidden by class", () => {
  const { charts, document } = load(page(model()));
  const views = charts.initCharts(document);
  assert.strictEqual(views.length, 2);
  for (const box of document.querySelectorAll(".chart")) {
    assert.ok(box.classList.contains("live"));
    assert.ok(box.querySelector(".chart-stage svg"));
  }
  const equity = document.querySelector('[data-chart="equity"]');
  assert.strictEqual(equity.querySelectorAll(".series-line:not(.cost-line)").length, 2);
  assert.strictEqual(equity.querySelectorAll(".cost-line").length, 1); // пунктир «вложено»
  const drawdown = document.querySelector('[data-chart="drawdown"]');
  assert.strictEqual(drawdown.querySelectorAll(".series-area").length, 2);
  assert.strictEqual(drawdown.querySelectorAll(".cost-line").length, 0);
});

test("lines carry both theme colours", () => {
  const { charts, document } = load(page(model()));
  charts.initCharts(document);
  const style = document.querySelector(".series-line").getAttribute("style");
  assert.match(style, /--c-light:#7d6fe0/);
  assert.match(style, /--c-dark:#a99bff/);
});

test("legend toggles a line, but the last one cannot be hidden", () => {
  const { charts, document } = load(page(model()));
  charts.initCharts(document);
  const equity = document.querySelector('[data-chart="equity"]');
  const lines = () => equity.querySelectorAll(".series-line:not(.cost-line)").length;
  const first = equity.querySelector('.legend-item[data-series="0"]');
  const second = equity.querySelector('.legend-item[data-series="1"]');
  first.click();
  assert.strictEqual(lines(), 1);
  assert.strictEqual(first.getAttribute("aria-pressed"), "false");
  // состояние общее: во втором графике та же линия скрыта
  const drawdown = document.querySelector('[data-chart="drawdown"]');
  assert.strictEqual(drawdown.querySelectorAll(".series-line").length, 1);
  second.click(); // единственная оставшаяся линия
  assert.strictEqual(lines(), 1);
  assert.strictEqual(second.getAttribute("aria-pressed"), "true");
  first.click();
  assert.strictEqual(lines(), 2);
});

test("cost line has its own switch", () => {
  const { charts, document } = load(page(model()));
  charts.initCharts(document);
  const equity = document.querySelector('[data-chart="equity"]');
  const button = equity.querySelector('.legend-item[data-series="cost"]');
  assert.ok(button);
  button.click();
  assert.strictEqual(equity.querySelectorAll(".cost-line").length, 0);
  button.click();
  assert.strictEqual(equity.querySelectorAll(".cost-line").length, 1);
});

test("no cost button when the first series has no cost", () => {
  const m = model();
  m.series[0].cost = null;
  const { charts, document } = load(page(m));
  charts.initCharts(document);
  assert.strictEqual(document.querySelectorAll('.legend-item[data-series="cost"]').length, 0);
  assert.strictEqual(document.querySelectorAll(".cost-line").length, 0);
});

test("period buttons change the visible window in both charts", () => {
  const { charts, document } = load(page(model(1500)));
  charts.initCharts(document);
  const equity = document.querySelector('[data-chart="equity"]');
  const labels = () => Array.from(equity.querySelectorAll("svg text.axis-label")).map((t) => t.textContent);
  const before = labels().join("|");
  equity.querySelector('[data-range="1"]').click();
  assert.notStrictEqual(labels().join("|"), before);
  const pressed = document.querySelectorAll('[data-range="1"][aria-pressed="true"]');
  assert.strictEqual(pressed.length, 2); // кнопка нажата в обоих графиках
  // в окне доходность считается от его начала: левый край линии = 1×
  const path = equity.querySelector(".series-line").getAttribute("d");
  assert.ok(path.startsWith("M"));
  equity.querySelector('[data-range="all"]').click();
  assert.strictEqual(labels().join("|"), before);
});

test("ranges longer than the data are disabled", () => {
  const { charts, document } = load(page(model(500))); // около 1.4 года
  charts.initCharts(document);
  const btn = (k) => document.querySelector(`[data-chart="equity"] [data-range="${k}"]`);
  assert.ok(!btn("1").hasAttribute("disabled"));
  assert.ok(btn("3").hasAttribute("disabled"));
  assert.ok(btn("10").hasAttribute("disabled"));
  assert.ok(!btn("all").hasAttribute("disabled"));
});

test("log switch changes the equity axis and exists only on the equity chart", () => {
  const { charts, document } = load(page(model(2500)));
  charts.initCharts(document);
  const equity = document.querySelector('[data-chart="equity"]');
  const labels = () => Array.from(equity.querySelectorAll("svg text.axis-label")).map((t) => t.textContent).join("|");
  const toggle = equity.querySelector(".toggle");
  assert.ok(toggle);
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "true"); // по умолчанию лог. шкала, как в статичном графике
  const logLabels = labels();
  toggle.click();
  assert.strictEqual(toggle.getAttribute("aria-pressed"), "false");
  assert.notStrictEqual(labels(), logLabels);
  assert.strictEqual(document.querySelectorAll('[data-chart="drawdown"] .toggle').length, 0);
});

test("hover shows a tooltip with the date and every visible series", () => {
  const { window, charts, document } = load(page(model()));
  charts.initCharts(document);
  const equity = document.querySelector('[data-chart="equity"]');
  const tip = equity.querySelector(".chart-tip");
  assert.ok(tip.hasAttribute("hidden"));
  const overlay = equity.querySelector(".overlay");
  overlay.dispatchEvent(new window.MouseEvent("mousemove", { clientX: 300 }));
  assert.ok(!tip.hasAttribute("hidden"));
  assert.match(tip.querySelector(".tip-date").textContent, /^20\d\d-\d\d-\d\d$/);
  assert.strictEqual(tip.querySelectorAll(".tip-row").length, 2);
  assert.match(tip.textContent, /×/);
  assert.strictEqual(equity.querySelector(".hover-line").getAttribute("visibility"), "visible");
  overlay.dispatchEvent(new window.MouseEvent("mouseleave"));
  assert.ok(tip.hasAttribute("hidden"));
});

test("drawdown tooltip shows percentages", () => {
  const { window, charts, document } = load(page(model()));
  charts.initCharts(document);
  const box = document.querySelector('[data-chart="drawdown"]');
  box.querySelector(".overlay").dispatchEvent(new window.MouseEvent("mousemove", { clientX: 400 }));
  assert.match(box.querySelector(".chart-tip").textContent, /-?\d+\.\d%/);
});

test("the tooltip follows the hidden series", () => {
  const { window, charts, document } = load(page(model()));
  charts.initCharts(document);
  document.querySelector('.legend-item[data-series="0"]').click();
  const equity = document.querySelector('[data-chart="equity"]');
  equity.querySelector(".overlay").dispatchEvent(new window.MouseEvent("mousemove", { clientX: 250 }));
  assert.strictEqual(equity.querySelectorAll(".tip-row").length, 1);
  assert.match(equity.querySelector(".tip-row").textContent, /SPY/);
});

test("series names are inserted as text, not as markup", () => {
  const m = model();
  m.series[0].name = "<img src=x onerror=alert(1)>";
  const { charts, document } = load(page(m));
  charts.initCharts(document);
  assert.strictEqual(document.querySelectorAll("img").length, 0);
  assert.ok(document.querySelector(".legend-item").textContent.includes("<img"));
});

test("works with three series and a short history", () => {
  const { charts, document } = load(page(model(40, { third: true })));
  const views = charts.initCharts(document);
  assert.strictEqual(views.length, 2);
  assert.strictEqual(document.querySelectorAll('[data-chart="equity"] .legend-item').length, 4);
});

// ------------------------------------------------------------- устойчивость к сбоям

test("broken data leaves the static fallback visible", () => {
  const html = `<!doctype html><body>
    <script type="application/json" class="chart-data">{не json</script>
    <div class="chart" data-chart="equity"><div class="chart-live"></div><div class="chart-fallback">x</div></div>
  </body>`;
  const { charts, document, errors } = load(html);
  assert.strictEqual(charts.initCharts(document).length, 0);
  assert.ok(!document.querySelector(".chart").classList.contains("live"));
  assert.ok(errors.length >= 1);
});

test("a chart that fails to draw does not become live", () => {
  const m = model();
  delete m.series[1].values; // повреждённые данные
  const { charts, document, errors } = load(page(m));
  charts.initCharts(document);
  assert.ok(!document.querySelector('[data-chart="equity"]').classList.contains("live"));
  assert.ok(errors.length >= 1);
});

test("no data script and no charts: nothing happens", () => {
  const { charts, document } = load();
  assert.strictEqual(charts.initCharts(document).length, 0);
  assert.doesNotThrow(() => charts.init());
});

test("initCharts is safe to call twice", () => {
  const { charts, document } = load(page(model()));
  charts.initCharts(document);
  charts.initCharts(document);
  assert.strictEqual(document.querySelectorAll('[data-chart="equity"] .chart-toolbar').length, 1);
});

// --------------------------------------------------------------------- меню разделов

test("section menu highlights the section on screen", () => {
  const html = `<!doctype html><body>
    <nav class="section-nav"><a href="#a">A</a><a href="#b">B</a></nav>
    <section id="a"></section><section id="b"></section></body>`;
  const { window, charts, document } = load(html);
  let callback;
  const watched = [];
  window.IntersectionObserver = class {
    constructor(cb) { callback = cb; }
    observe(node) { watched.push(node.id); }
  };
  charts.initSectionNav(document);
  assert.deepStrictEqual(watched, ["a", "b"]);
  callback([{ isIntersecting: true, target: document.getElementById("b") }]);
  assert.ok(document.querySelector('a[href="#b"]').classList.contains("active"));
  assert.ok(!document.querySelector('a[href="#a"]').classList.contains("active"));
  callback([{ isIntersecting: true, target: document.getElementById("a") }]);
  assert.ok(document.querySelector('a[href="#a"]').classList.contains("active"));
  assert.ok(!document.querySelector('a[href="#b"]').classList.contains("active"));
});

test("section menu without IntersectionObserver does nothing", () => {
  const html = `<!doctype html><body><nav class="section-nav"><a href="#a">A</a></nav><section id="a"></section></body>`;
  const { charts, document } = load(html);
  assert.doesNotThrow(() => charts.initSectionNav(document));
});
