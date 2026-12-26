"""After npm run build, run from the repository root with Chromium installed:
PYTHONPATH=.:tests uv run --locked --with playwright python -m pytest frontend/tests
"""

import os

import pytest
import requests
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from test_web_crops import crop, put
from test_web_projects import create, ok, scan

from lora_studio.web.web_studio import create_app, serve


@pytest.fixture(scope="module")
def workspace(tmp_path_factory):
    root = tmp_path_factory.mktemp("diagnostics")
    source = root / "source"
    for group in ("A", "B"):
        (source / group).mkdir(parents=True)
        image = Image.new("RGB", (1024, 512), "blue")
        image.paste("red", (512, 0, 1024, 512))
        image.save(source / group / "same.png")
    with serve(create_app(projects=root / "projects", hardware_mock="busy12")) as host:
        api = host + "/api/projects"
        project = ok(scan(api, ok(create(api, root / "demo")), source))["project"]
        for item in project["items"]:
            path = f"/{project['id']}/sources/{item['source_id']}"
            frame = ok(requests.get(api + path, timeout=5))
            ok(put(api, path, frame, [crop(), crop(0.5)]))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
            )
            yield browser, host
            browser.close()


# The normal visibility check also passes for elements behind a sticky footer.
VISIBLE = """el => {
    const box = el.getBoundingClientRect()
    const frame = el.closest('label')?.querySelector('b') || el
    const top = frame.getBoundingClientRect().top
    const body = el.closest('.body')?.getBoundingClientRect()
    const style = getComputedStyle(el)
    const ring = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset)
    const bottom = el.closest('dialog')?.querySelector('footer').getBoundingClientRect().top
    return el.matches(':focus-visible') && ring > 0
        && top >= (body?.top ?? 0) && box.top - ring >= (body?.top ?? 0)
        && box.bottom + ring <= (bottom ?? innerHeight)
        && box.left >= ring && box.right + ring <= innerWidth
        && [el, frame].every(node => {
            const r = node.getBoundingClientRect()
            return node.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2))
        })
}"""


@pytest.mark.parametrize("width,height", [(540, 340), (640, 380), (720, 450)])
@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
@pytest.mark.parametrize("large_font", [False, True], ids=["zoom", "large-font"])
def test_keyboard_repair(workspace, width, height, motion, large_font):
    browser, host = workspace
    page = browser.new_page(reduced_motion=motion, device_scale_factor=2)
    page.goto(host)
    page.get_by_text("Demo", exact=True).click()
    page.get_by_role("button", name="数据集体检").click()
    page.locator(".finding").first.wait_for()
    if large_font:
        width, height = width * 2, height * 2
        page.add_style_tag(content="html { font-size: 32px !important }")
    page.set_viewport_size({"width": width, "height": height})
    press = page.keyboard.press
    compare = page.get_by_text("并排对比").first
    compare.press("Enter")
    expect(page.get_by_role("heading", name="并排对比")).to_be_focused()
    press("Tab")  # Close
    hidden = []
    for key, order in (("Tab", range(1, 5)), ("Shift+Tab", range(4, 0, -1))):
        for n in order:
            press(key)
            box = page.get_by_label(f"排除第 {n} 项")
            expect(box).to_be_focused()
            if not box.evaluate(VISIBLE):
                hidden.append((key, n))
            press("Space")
            expect(page.locator(".compare-impact")).to_contain_text(
                "将排除 1 项，保留 3 项"
            )
            expect(box).to_be_checked()
            if not box.evaluate(VISIBLE):
                hidden.append((key, n, "checked"))
            press("Space")
            expect(box).not_to_be_checked()
        if key == "Tab":
            press("Tab")  # Cancel
    assert not hidden
    press("Escape")
    expect(compare).to_be_focused()
    page.get_by_text("修复首项").press("Enter")
    editor = page.get_by_label("中档正文")
    expect(editor).to_be_focused()
    assert editor.evaluate(
        "el => el.clientWidth >= 12 * parseFloat(getComputedStyle(el).fontSize)"
    )
    assert editor.evaluate(VISIBLE)
    page.close()
