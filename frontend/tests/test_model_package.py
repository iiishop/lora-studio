"""Exercise the production build against a local synthetic project."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from test_web_labels import framed, post, state
from test_web_projects import change, ok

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
        steps.fill("3")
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
