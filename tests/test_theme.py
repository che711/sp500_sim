import re

from sp500_sim.theme import CHARTS_JS, CSS


def strip_comments(text):
    return re.sub(r"/\*.*?\*/", lambda m: " " * len(m.group()), text, flags=re.S)


def test_css_braces_are_balanced():
    """Лишняя } молча ломает правило после неё: браузер выбрасывает его без единой ошибки."""
    depth = 0
    for number, line in enumerate(strip_comments(CSS).splitlines(), 1):
        for char in line:
            depth += (char == "{") - (char == "}")
            assert depth >= 0, f"лишняя }} в theme.css, строка {number}"
    assert depth == 0, "не закрыта {"


def test_css_rules_use_known_variables():
    """Каждая var(--имя) где-то определена: опечатка в имени тихо отключает стиль."""
    css = strip_comments(CSS)
    defined = set(re.findall(r"(--[\w-]+)\s*:", css))
    # Эти задаёт сам элемент в style: цвета линии, насыщенность ячейки по годам, цвет строки
    defined |= {"--c-light", "--c-dark", "--heat", "--row-c"}
    used = set(re.findall(r"var\((--[\w-]+)", css))
    assert not used - defined, f"не определены: {sorted(used - defined)}"


def test_every_theme_defines_the_same_variables():
    """Светлая тема и обе записи тёмной определяют одни и те же цвета."""
    css = strip_comments(CSS)
    blocks = re.findall(
        r"(:root(?:\[data-theme=\"dark\"\]|:not\(\[data-theme=\"light\"\]\))?)\s*\{([^{}]*)\}", css
    )
    sets = {}
    for selector, body in blocks:
        names = set(re.findall(r"(--[\w-]+)\s*:", body))
        if len(names) > 15:  # только блоки с палитрой
            sets[selector] = names
    assert len(sets) == 3, sets.keys()
    light, *dark = (sets[k] for k in sorted(sets, key=len))
    shared = {"--radius"}  # одинаков в обеих темах, задан один раз в :root
    for names in dark:
        assert names == light - shared, f"расходятся: {sorted(names ^ (light - shared))}"


def test_chart_script_is_embedded_and_has_no_network_calls():
    assert "SimCharts" in CHARTS_JS
    for forbidden in ("fetch(", "XMLHttpRequest", "import(", "eval(", 'innerHTML = "<'):
        assert forbidden not in CHARTS_JS
