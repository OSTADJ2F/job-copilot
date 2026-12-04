"""The Preact panel's foundation (Task 17): the gallery mounts the panel against canned pushes, the shared components
work from the keyboard, and the colour tokens are readable in light and dark."""
import pytest


def test_gallery_mounts_and_records_commands(panel_page):
    p = panel_page("empty")
    assert p.locator("#app").count() == 1
    sent = p.evaluate("window.__sent")
    assert sent[0]["kind"] == "hello" and sent[0]["windowId"] == 1
    # the panel keeps the last push it was sent
    p.evaluate("window.__push({state: null, connected: false})")
    p.wait_for_function("document.querySelector('#app').dataset.connected === 'false'")


def focused(p):
    return p.evaluate("""() => { const e = document.activeElement;
      return e ? (e.getAttribute('aria-label') || e.closest('label')?.textContent || e.textContent || '').trim() : ''; }""")


def test_components_are_keyboard_reachable(panel_page):
    p = panel_page("empty", kit=True)
    seen = []
    for _ in range(5):
        p.keyboard.press("Tab")
        seen.append(focused(p))
    # in order, and the radio group is one stop (its chosen option)
    assert seen == ["Kit button", "Kit toggle", "Kit checkbox", "One", "Kit menu"]

    p.focus("#kit .btn-primary")
    p.keyboard.press("Enter")
    p.keyboard.press("Space")
    assert p.evaluate("window.__kit.clicks") == 2

    toggle = p.locator("#kit [role=switch]")
    toggle.focus()
    p.keyboard.press("Space")
    assert toggle.get_attribute("aria-checked") == "true"
    p.keyboard.press("Enter")
    assert toggle.get_attribute("aria-checked") == "false"

    box = p.locator("#kit input[type=checkbox]")
    box.focus()
    p.keyboard.press("Space")
    assert box.is_checked()

    p.locator("#kit [role=radio][aria-checked=true]").focus()
    p.keyboard.press("ArrowRight")
    assert p.locator("#kit [role=radio][aria-checked=true]").text_content() == "Two"
    assert focused(p) == "Two"

    trigger = p.locator("#kit [aria-haspopup=menu]")
    trigger.focus()
    p.keyboard.press("Enter")
    assert trigger.get_attribute("aria-expanded") == "true"
    assert focused(p) == "First"
    p.keyboard.press("ArrowDown")
    assert focused(p) == "Second"
    p.keyboard.press("Escape")
    assert p.locator("#kit [role=menu]").count() == 0
    assert p.evaluate("document.activeElement.getAttribute('aria-haspopup')") == "menu"
    trigger.focus()
    p.keyboard.press("Enter")
    p.keyboard.press("Enter")                                           # picks the first item and closes
    assert p.evaluate("window.__kit.picked") == ["First"] and p.locator("#kit [role=menu]").count() == 0


def luminance(hex_colour):
    h = hex_colour.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    def chan(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (chan(int(h[i:i + 2], 16)) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_tokens_contrast(panel_page, scheme):
    p = panel_page("empty")
    p.emulate_media(color_scheme=scheme)
    v = p.evaluate("""() => { const s = getComputedStyle(document.documentElement);
      return Object.fromEntries(['--bg', '--fg', '--muted', '--accent', '--accent-fg'].map((k) => [k, s.getPropertyValue(k)])); }""")
    assert contrast(v["--fg"], v["--bg"]) >= 4.5
    assert contrast(v["--muted"], v["--bg"]) >= 4.5
    assert contrast(v["--accent"], v["--bg"]) >= 4.5                   # accent as text (links)
    assert contrast(v["--accent-fg"], v["--accent"]) >= 4.5            # text on an accent button
    if scheme == "dark":
        assert luminance(v["--bg"]) < 0.1
    else:
        assert luminance(v["--bg"]) > 0.8
