"""Exercise the production build against a local synthetic project."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from test_web_labels import framed, post, state
from test_web_projects import change, create, ok

from lora_studio.web.web_studio import create_app, serve


def test_model_package(tmp_path):
    app = create_app(projects=tmp_path / "projects", allow_dry_run=True, hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        ok(change(api, state(labels)["project"], task_type="style"))
        data = state(labels)
        for row in data["rows"]:
            data = ok(post(labels, data, "save", edit=dict(
                crop_id=row["crop_id"], crop_version=row["crop_version"],
                texts={"中": "blue sky"},
            )))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        page.set_default_timeout(5000)
        page.goto(host)

        def click(text):
            page.get_by_text(text, exact=True).click()

        click("新建项目")
        page.locator(".models b", has_text="SDXL").click()
        expect(page.locator(".caption-tip")).to_contain_text("短标签")
        click("取消")
        click("放弃新建")
        click("Demo")
        page.get_by_role("button", name="训练与样张对比").click()
        click("更换基模型")
        page.locator(".models b", has_text="SDXL").click()
        click("确认更换")
        expect(page.locator(".training .caption-tip")).to_contain_text("短标签")
        steps = page.get_by_role("textbox", name="目标总步数")
        every = page.get_by_role("textbox", name="保存间隔")
        steps.fill("80")
        every.fill("10")
        output = page.get_by_label("输出目录", exact=True)
        output.fill(str(tmp_path))
        click("智能推荐参数")
        selected = page.get_by_role("checkbox", name="目标总步数")
        expect(selected).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="保存间隔")).not_to_be_checked()
        selected.check()
        click("应用推荐值")
        expect(steps).to_have_value("60")
        expect(every).to_have_value("10")
        click("撤销推荐")
        expect(steps).to_have_value("80")
        expect(every).to_have_value("10")
        expect(output).to_have_value(str(tmp_path))
        click("放弃参数修改")
        click("智能推荐参数")
        expect(steps).to_have_value("60")
        page.locator(".reason summary").click()
        expect(page.locator(".reason")).to_contain_text("1024 px")
        click("预览配置")
        expect(page.locator(".package")).to_contain_text("run.toml")
        assert not (tmp_path / "demo/runs/export").exists()
        click("确认导出")
        folder = Path(page.locator(".package code").inner_text())
        assert (folder / "run.toml").is_file()
        assert len(list((folder / "data").rglob("*.png"))) == 2
        click("返回配置")
        steps.fill("1")
        page.get_by_role("textbox", name="保存间隔").fill("1")
        click("运行预检")
        click("已了解风险，继续")
        click("开始演练")
        expect(page.get_by_text("已完成 ·").first).to_be_visible(timeout=15000)
        run = state(labels.removesuffix("labels") + "training")["runs"][0]
        assert run["model_id"] == "sdxl" and run["dry_run"]
        browser.close()


def test_custom_model_memory_fallback(tmp_path):
    (tmp_path / "local.json").write_text(
        '{"id":"local","name":"Local","template":"sdxl","vram_mib":13312}'
    )
    app = create_app(projects=tmp_path / "projects", profile_dir=tmp_path, hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        ok(change(api, state(labels)["project"], task_type="style"))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page()
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        page.get_by_role("button", name="训练与样张对比").click()
        page.get_by_text("更换基模型", exact=True).click()
        card = page.locator(".models label", has_text="Local")
        card.click()
        badge = card.inner_text()
        page.get_by_text("确认更换").click()
        expect(page.locator(".training h2").first).to_have_text("Local")
        page.get_by_role("textbox", name="训练尺寸").fill("768")
        page.get_by_text("智能推荐参数", exact=True).click()
        page.get_by_role("checkbox", name="训练尺寸").check()
        page.get_by_text("应用推荐值", exact=True).click()
        expect(page.locator(".training .advice")).to_have_attribute("data-level", "ok")
        expect(page.get_by_role("textbox", name="训练尺寸")).to_have_value("512")
        expect(page.locator(".reason")).to_contain_text("可试跑")
        assert "512 px" in badge and "可试跑" in badge
        browser.close()


def test_empty_project_and_duplicate_names(tmp_path):
    (tmp_path / "ink.json").write_text(
        '{"id":"ink-xl","name":"SDXL","template":"sdxl","rank":12}'
    )
    app = create_app(projects=tmp_path / "projects", profile_dir=tmp_path, hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        api = host + "/api/projects"
        ok(change(api, ok(create(api, tmp_path / "demo", "style")), base_model="sdxl"))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(host)

        def click(text):
            page.get_by_text(text, exact=True).click()

        click("新建项目")
        expect(page.locator(".models")).to_contain_text("SDXL · ink-xl")
        expect(page.locator(".models")).not_to_contain_text("演练")
        click("取消")
        click("Demo")
        page.get_by_role("button", name="训练与样张对比").click()
        expect(page.locator(".reason")).to_contain_text("默认预设 · 补齐样本后重新推荐")
        expect(page.locator(".training")).not_to_contain_text("可试跑")
        expect(page.get_by_text("导出配置包", exact=True)).to_be_disabled()
        preview = page.get_by_text("预览配置", exact=True)
        for escape in (True, False):
            preview.press("Enter")
            panel = page.locator(".package")
            expect(panel).to_contain_text("参与 0 · 排除 0")
            expect(panel).to_contain_text("sd-scripts")
            expect(panel).to_contain_text("目标父目录")
            expect(panel).to_contain_text("缺少")
            if escape:
                page.keyboard.press("Escape")
            else:
                click("返回配置")
            expect(preview).to_be_focused()
        steps = page.get_by_role("textbox", name="目标总步数")
        steps.fill("80")
        page.set_viewport_size({"width": 540, "height": 340})
        for confirm in (False, True):
            click("更换基模型")
            card = page.locator(".models label", has_text="ink-xl")
            card.click()
            info = page.locator(".switch-info")
            expect(info).to_contain_text("当前 SDXL · sdxl → SDXL · ink-xl")
            expect(info).to_contain_text("目标总步数")
            expect(info).to_be_in_viewport(ratio=1)
            if confirm:
                click("确认更换")
            else:
                click("取消")
                expect(steps).to_have_value("80")
        expect(page.locator(".training h2").first).to_have_text("SDXL · ink-xl")
        browser.close()


def test_stale_preview_cannot_export_after_external_model_change(tmp_path):
    app = create_app(projects=tmp_path / "projects", hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        ok(change(api, state(labels)["project"], base_model="sdxl", task_type="style"))
        data = state(labels)
        for row in data["rows"]:
            data = ok(post(labels, data, "save", edit=dict(
                crop_id=row["crop_id"], crop_version=row["crop_version"],
                texts={"中": "blue sky"},
            )))
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page()
        page.set_default_timeout(5000)
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        page.get_by_role("button", name="训练与样张对比").click()
        preview = page.get_by_text("预览配置", exact=True)
        preview.click()
        expect(page.locator(".package")).to_contain_text("sdxl_train_network.py")
        ok(change(api, state(labels)["project"], base_model="flux"))
        with page.expect_response("**/training/export") as response:
            page.get_by_text("确认导出").click()
        assert response.value.status == 409
        expect(page.locator(".training h2").first).to_have_text("FLUX.1")
        assert not (tmp_path / "demo/runs/export").exists()
        preview.click()
        expect(page.locator(".package")).to_contain_text("flux_train_network.py")
        page.get_by_text("确认导出").click()
        folder = Path(page.locator(".package code").inner_text())
        assert "flux_train_network.py" in (folder / "commands.json").read_text()
        browser.close()
