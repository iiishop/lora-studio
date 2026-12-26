"""Cross-station navigation and real plan boundaries on a populated two-group project."""
import os

import pytest
from playwright.sync_api import expect, sync_playwright
from test_web_labels import caption_edit, grouped_url, ok, post, state, vision

from lora_studio.web.web_studio import create_app, serve


@pytest.fixture
def review(tmp_path, vision):
    app = create_app(projects=tmp_path / "projects", hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        url = grouped_url(host + "/api/projects", tmp_path)
        data = ok(post(url, state(url), "save", endpoint=vision.form))
        edits = [caption_edit(row, 中="sky") for row in data["rows"]]
        ok(post(url, data, "save", edits=edits))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page(viewport={"width": 1080, "height": 680})
        page.set_default_timeout(5000)
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        yield page, url
        browser.close()
        assert not vision.calls


@pytest.mark.parametrize("key", ["click", "j", "ArrowDown", "Control+Enter"])
def test_group_overwrite_requires_fresh_consent(review, key):
    page, url = review
    b = state(url)["rows"][1]
    page.get_by_role("button", name="正式打标审阅").click()
    rows = page.locator(".sample-choice button")
    rows.first.click()
    page.locator(".label-side summary").click()
    page.get_by_label("生成范围", exact=True).select_option("group")
    check = page.get_by_label("覆盖已有", exact=True)
    check.check()
    if key == "click":
        rows.last.click()
    elif key == "Control+Enter":
        page.get_by_label("中档正文").press(key)
    else:
        rows.first.press(key)
    expect(rows.last).to_have_attribute("aria-pressed", "true")
    for overwrite in (False, True):
        if overwrite:
            check.check()
        with page.expect_response("**/labels/plan") as response:
            page.get_by_text("核对打标范围", exact=True).click()
        plan = response.value
        assert plan.status == 200
        request = plan.request.post_data_json
        assert request["scope"] == "group" and request["group"] == b["group"]
        assert request["overwrite"] is overwrite
        targets = plan.json()["targets"]
        assert [(t["crop_id"], t["slot"], t["overwrite"]) for t in targets] == (
            [(b["crop_id"], "中", True)] if overwrite else []
        )


@pytest.mark.parametrize("key", ["click", "Control+Enter"])
def test_receipt_is_for_saved_crop_and_focus_for_next(review, key):
    page, url = review
    page.get_by_role("button", name="正式打标审阅").click()
    page.evaluate("document.documentElement.style.fontSize = '32px'")
    field = page.get_by_label("中档正文")
    field.fill("cloud")
    with page.expect_response("**/labels/save") as response:
        if key == "click":
            page.get_by_text("保存并下一项").click()
        else:
            field.press(key)
    assert response.value.status == 200
    expect(field).to_be_focused()
    expect(field).to_have_value("sky")
    expect(page.locator(".save-receipt")).to_have_text("已保存 A · 框 1 · 中档")
    assert [r["texts"]["中"] for r in state(url)["rows"]] == ["cloud", "sky"]
    assert page.locator(".review-entry").evaluate("""entry =>
        [...entry.querySelectorAll('button, textarea, small')].every(e => {
            const r = e.getBoundingClientRect()
            return e.contains(document.elementFromPoint(r.right - 10, r.bottom - 10))
        })""")
    page.keyboard.type(" blue")
    expect(field).to_have_value("sky blue")
    with page.expect_response("**/labels/save") as response:
        page.get_by_text("保存当前", exact=False).first.click()
    assert response.value.status == 200
    assert state(url)["rows"][1]["texts"]["中"] == "sky blue"


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_station_chain_after_pointer(review, motion):
    page, _ = review
    page.emulate_media(reduced_motion=motion)
    tabs = page.locator("nav button:has(.station)")
    tabs.nth(2).click()
    page.get_by_role("button", name="适应窗口 F").click()
    for n in [5, 4, 2, 3, 4]:
        if n == 3:
            page.locator(".tile button").first.click()
        page.keyboard.press("g")
        page.keyboard.press(str(n))
        expect(tabs.nth(n - 1)).to_have_attribute("aria-current", "step")
        expect(page.locator("main")).to_be_focused()
    page.keyboard.press("?")
    expect(page.locator("dialog")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("main")).to_be_focused()


def test_large_text_canvas(review):
    page, _ = review
    page.get_by_role("button", name="画布多选区裁切").click()
    canvas = page.get_by_role("application")
    page.evaluate("document.documentElement.style.fontSize = '32px'")
    # Wait for the hardware advice before measuring: it can wrap the top bar.
    expect(page.locator(".hardware")).to_contain_text("推荐训练")
    for width, height in [(1440, 900), (1280, 760), (1080, 680)]:
        page.set_viewport_size({"width": width, "height": height})
        canvas.press("0")
        expect(page.locator(".canvas-foot small").nth(1)).to_contain_text("框 1 · J / K")
        assert canvas.bounding_box()["height"] >= height * 0.39
        assert page.locator(".region span").first.evaluate(
            "e => e.offsetHeight <= 2 * parseFloat(getComputedStyle(e).fontSize)"
        )
        expect(page.locator(".open-inspector")).to_be_visible()
        before = canvas.bounding_box()
        toggle = page.get_by_role("button", name="素材轨折叠")
        toggle.click()
        expect(page.locator(".framing.reveal")).to_be_visible()
        assert canvas.bounding_box() == before
        toggle.click()
        expect(page.locator(".framing.reveal")).to_have_count(0)
        assert canvas.bounding_box() == before
        toggle.click()
        other = page.locator(".source[aria-current=false]")
        label = other.get_attribute("aria-label")
        other.click()
        expect(page.locator(".source[aria-current=true]")).to_have_attribute("aria-label", label)
        expect(page.locator(".framing.reveal")).to_have_count(0)
        expect(page.locator(".region span").first).to_be_visible()
        assert canvas.bounding_box() == before
