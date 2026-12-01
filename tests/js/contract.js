"use strict";
// Проверка стыка Python и JS: настоящий отчёт (его собрал Python) загружается в jsdom,
// скрипты на странице выполняются, и графики строятся из данных этого отчёта.
// Запуск: node contract.js путь/к/report.html
const fs = require("node:fs");
const assert = require("node:assert");
const { JSDOM } = require("jsdom");

const file = process.argv[2];
const html = fs.readFileSync(file, "utf8");
const errors = [];
const dom = new JSDOM(html, {
  url: "http://localhost/",
  runScripts: "dangerously",
  pretendToBeVisual: true,
  beforeParse(window) {
    window.console.error = (...a) => errors.push(a.join(" "));
    // В jsdom нет matchMedia (в настоящих браузерах он есть)
    window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} });
  },
});
const { document, MouseEvent } = dom.window;

function main() {
const data = JSON.parse(document.querySelector("script.chart-data").textContent);
const n = data.series.length;

assert.deepStrictEqual(errors, [], "в консоли страницы ошибки: " + errors.join("; "));
const charts = document.querySelectorAll(".chart[data-chart]");
assert.strictEqual(charts.length, 2, "ожидалось два графика");
for (const box of charts) {
  assert.ok(box.classList.contains("live"), "график не стал интерактивным: " + box.dataset.chart);
  assert.ok(box.querySelector(".chart-fallback"), "запасные картинки пропали из страницы");
}
const equity = document.querySelector('[data-chart="equity"]');
assert.strictEqual(equity.querySelectorAll(".series-line:not(.cost-line)").length, n);
assert.strictEqual(equity.querySelectorAll(".legend-item").length, n + (data.series[0].cost ? 1 : 0));
assert.strictEqual(equity.querySelectorAll(".cost-line").length, data.series[0].cost ? 1 : 0);

// Линия не потеряла форму: у каждой в пути много точек, а координаты конечные числа
for (const line of equity.querySelectorAll(".series-line:not(.cost-line)")) {
  const d = line.getAttribute("d");
  assert.ok(d.startsWith("M") && !d.includes("NaN") && !d.includes("Infinity"), "путь линии испорчен");
  assert.ok(d.split("L").length > 20, "в линии слишком мало точек");
}

// Наведение и клик работают на настоящих данных
equity.querySelector(".overlay").dispatchEvent(new MouseEvent("mousemove", { clientX: 320 }));
const tip = equity.querySelector(".chart-tip");
assert.ok(!tip.hasAttribute("hidden"));
assert.strictEqual(tip.querySelectorAll(".tip-row").length, n);
assert.match(tip.querySelector(".tip-date").textContent, /^\d{4}-\d{2}-\d{2}$/);

const firstRange = equity.querySelector('[data-range="3"]');
if (firstRange && !firstRange.hasAttribute("disabled")) {
  firstRange.click();
  assert.ok(!equity.querySelector(".series-line").getAttribute("d").includes("NaN"));
}

// Тема переключается без ошибок и меняет значок кнопки
const toggle = document.getElementById("theme-toggle");
const before = toggle.innerHTML;
assert.ok(before.includes("<svg"), "у переключателя темы нет значка");
toggle.click();
assert.notStrictEqual(toggle.innerHTML, before);

assert.deepStrictEqual(errors, [], "после действий в консоли ошибки: " + errors.join("; "));
console.log("OK " + n);
}

// Скрипты на странице запускаются после её полной загрузки, поэтому ждём события load
if (dom.window.document.readyState === "complete") main();
else dom.window.addEventListener("load", () => { try { main(); } catch (e) { console.error(e); process.exit(1); } });
