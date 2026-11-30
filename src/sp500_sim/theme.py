"""Общая тема сайта и HTML-отчёта: стили и маленькие скрипты переключения светлой/тёмной темы."""

from __future__ import annotations

import json
from pathlib import Path

CSS = (Path(__file__).with_name("theme.css")).read_text(encoding="utf-8")
# Интерактивные графики и меню разделов; запасные картинки остаются на странице
CHARTS_JS = (Path(__file__).with_name("charts.js")).read_text(encoding="utf-8")

# Ставит сохранённую тему до отрисовки страницы, чтобы не было вспышки
HEAD_JS = """
(function () {
  try {
    var saved = localStorage.getItem("theme");
    if (saved) document.documentElement.dataset.theme = saved;
  } catch (e) {}
})();
"""

# Кнопка-переключатель: у неё id="theme-toggle"
TOGGLE_JS = """
(function () {
  var button = document.getElementById("theme-toggle");
  if (!button) return;
  var root = document.documentElement;
  function current() {
    return root.dataset.theme ||
      (window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  }
  var SUN = __SUN__;
  var MOON = __MOON__;
  function paint() { button.innerHTML = current() === "dark" ? SUN : MOON; }
  button.addEventListener("click", function () {
    var next = current() === "dark" ? "light" : "dark";
    root.dataset.theme = next;
    try { localStorage.setItem("theme", next); } catch (e) {}
    paint();
  });
  paint();
})();
"""

_ICON_OPEN = '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">'
_SUN_RAYS = (
    "M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4"
    "M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"
)
SUN_SVG = f'{_ICON_OPEN}<circle cx="12" cy="12" r="4"/><path d="{_SUN_RAYS}"/></svg>'
MOON_SVG = f'{_ICON_OPEN}<path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>'
TOGGLE_JS = TOGGLE_JS.replace("__SUN__", json.dumps(SUN_SVG)).replace(
    "__MOON__", json.dumps(MOON_SVG)
)

FAVICON = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%232563eb' "
    "stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E"
    "%3Cpolyline points='2,17 8,11 13,14 22,5'/%3E%3C/svg%3E"
)

LOGO_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="var(--accent)" stroke-width="2.4" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<polyline points="2,17 8,11 13,14 22,5"/><polyline points="16,5 22,5 22,11"/></svg>'
)
