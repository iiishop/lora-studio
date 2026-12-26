"""Production React, loopback API and a disposable two-crop project."""
import os

from playwright.sync_api import expect, sync_playwright
from test_web_labels import framed, state

from lora_studio.web.web_studio import create_app, serve


def test_review_flow(tmp_path):
    app = create_app(projects=tmp_path / "projects", hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        labels, *_ = framed(host + "/api/projects", tmp_path)
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page(viewport={"width": 1080, "height": 680})
        page.set_default_timeout(5000)
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        page.get_by_role("button", name="正式打标审阅").click()
        editor = page.get_by_label("中档正文")
        editor.fill("blue sky")
        page.get_by_text("保存并下一项").click()
        expect(editor).to_have_value("")
        expect(editor).to_be_focused()
        editor.fill("blue sky")
        editor.press("Control+Enter")
        expect(page.get_by_label("状态筛选")).to_be_focused()

        def click(text):
            page.get_by_text(text, exact=True).click()

        click("批量操作")
        page.get_by_label("查找", exact=True).fill("blue ")
        click("预览改词")
        expect(page.get_by_text("删除命中内容", exact=False)).to_be_visible()
        page.get_by_role("checkbox", name="包含").last.uncheck()
        click("应用到 1 框 · 1 处")
        expect(page.get_by_text("已改 1 框", exact=False)).to_be_visible()

        def texts():
            return [r["texts"]["中"] for r in state(labels)["rows"]]

        assert texts() == ["sky", "blue sky"]
        click("批量操作")
        click("撤回上次")
        click("预览改词")
        click("应用到 1 框 · 1 处")
        expect(page.get_by_role("dialog")).to_have_count(0)
        expect(editor).to_be_enabled()
        click("批量操作")
        assert texts() == ["blue sky", "blue sky"]
        click("加前后缀")
        page.get_by_label("前缀", exact=True).fill("a, ")
        page.get_by_label("后缀", exact=True).fill(", b")
        click("预览改词")
        click("应用到 2 框 · 4 处")
        expect(page.get_by_text("已改 2 框", exact=False)).to_be_visible()
        assert texts() == ["a, blue sky, b"] * 2

        page.emulate_media(reduced_motion="reduce")
        main = page.locator("main")
        main.press("?")
        expect(page.get_by_role("dialog")).to_be_visible()
        assert page.evaluate("document.getAnimations().length") == 0
        page.keyboard.press("Escape")
        expect(main).to_be_focused()
        main.press("g")
        page.keyboard.press("3")
        canvas = page.get_by_role("application")
        expect(canvas).to_be_visible()
        canvas.press("1")
        expect(page.locator(".tools output")).to_have_text("100%")
        canvas.press("0")
        expect(page.locator(".tools output")).not_to_have_text("100%")
        browser.close()


def test_rehearsal_return(tmp_path):
    from test_web_projects import ok, write
    from test_web_training import wait_for

    app = create_app(projects=tmp_path / "projects", allow_dry_run=True, hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        labels, *_ = framed(host + "/api/projects", tmp_path)
        data = state(labels)
        ok(write(labels, dict(version=data["project"]["version"], edits=[
            dict(crop_id=r["crop_id"], crop_version=r["crop_version"], texts={"中": "sky"})
            for r in data["rows"]
        ]), "/save"))
        url = labels.removesuffix("labels") + "training"
        snap = state(url)
        plan = ok(write(url, dict(
            version=snap["version"], params=snap["params"] | dict(steps=80, every=5),
            dry_run=True,
        ), "/preflight"))
        run = ok(write(url, dict(
            version=plan["version"], token=plan["token"], acknowledge=True,
        ), "/start"))
        wait_for(url, lambda r: len(r["checkpoints"]) >= 2)
        ok(write(url, dict(run_id=run["run_id"]), "/stop"))
        stopped = wait_for(url, lambda r: r["status"] == "stopped")
        latest = max(c["step"] for c in stopped["checkpoints"] if c["resumable"])
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        train = page.get_by_role("button", name="训练与样张对比")
        train.click()
        load = page.get_by_text(f"载入 {latest} 步断点")
        expect(load).to_be_visible()
        page.reload()
        expect(load).to_be_visible()
        page.get_by_text("版本与样张", exact=True).click()
        page.get_by_text("交换左右").click()
        selects = page.locator(".compare-tools select, .sample-side select")
        expect(selects).to_have_count(3)
        choices = selects.evaluate_all("els => els.map(el => el.value)")
        page.get_by_role("button", name="左侧 A放大").click()
        page.get_by_role("button", name="正式打标审阅").click()
        editor = page.get_by_label("中档正文")
        editor.fill("sky, cloud")
        page.get_by_text("保存当前", exact=False).click()
        expect(page.get_by_text("保存当前", exact=False)).to_be_disabled()
        expect(page.locator(".top small.ok")).to_have_text("已保存")
        train.click()
        expect(selects).to_have_count(3)
        assert selects.evaluate_all("els => els.map(el => el.value)") == choices
        expect(page.get_by_text("125%", exact=True)).to_have_count(2)
        page.get_by_text("训练配置", exact=True).click()
        load.click()
        expect(page.get_by_text("重新预检", exact=True)).to_be_enabled()
        assert len(state(url)["runs"]) == 1
        browser.close()
