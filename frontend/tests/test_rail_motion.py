"""The moving crop canvas must never capture clicks in the inspector."""
import os

import pytest
from playwright.sync_api import expect, sync_playwright
from test_web_labels import framed

from lora_studio.web.web_studio import create_app, serve


@pytest.mark.parametrize("width,height", [(1440, 900), (1280, 760)])
def test_inspector_during_rail_motion(tmp_path, width, height):
    app = create_app(projects=tmp_path / "projects", hardware_mock="16")
    with serve(app) as host, sync_playwright() as pw:
        framed(host + "/api/projects", tmp_path)
        browser = pw.chromium.launch(
            executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH")
        )
        page = browser.new_page(
            viewport={"width": width, "height": height}, reduced_motion="no-preference"
        )
        page.goto(host)
        page.get_by_text("Demo", exact=True).click()
        page.get_by_role("button", name="画布多选区裁切").click()
        expect(page.locator(".inspector .crop-list button")).to_have_count(2)
        expect(page.locator(".inspector .crop-preview")).to_be_visible()
        toggle = page.get_by_role("button", name="素材轨折叠")
        for action in ("collapse", "expand", "reverse"):
            toggle.evaluate("""(button, action) => {
                const side = document.querySelector('.inspector')
                const rail = document.querySelector('.sources')
                const targets = side.querySelectorAll('h2, .crop-list button, .crop-preview')
                window.railResult = new Promise(resolve => {
                    button.addEventListener('click', () => {
                        let frames = 0, duration = 0, missed = []
                        function sample() {
                            for (const el of targets) {
                                const r = el.getBoundingClientRect()
                                const hit = document.elementFromPoint(r.left + 8, r.top + r.height / 2)
                                if (!side.contains(hit)) missed.push([frames, el.tagName, hit?.tagName])
                            }
                            const motion = rail.getAnimations()[0]
                            if (motion) duration = motion.effect.getTiming().duration
                            frames++
                            if (action === 'reverse' && frames === 2) button.click()
                            else if (!motion || frames > 120) {
                                resolve({frames, duration, missed})
                                return
                            }
                            requestAnimationFrame(sample)
                        }
                        requestAnimationFrame(sample)
                    }, { once: true })
                })
            }""", action)
            toggle.click()
            result = page.evaluate("window.railResult")
            print(width, action, result)
            assert result["duration"] == 240 and result["frames"] > 1
            assert not result["missed"]
        expect(page.locator(".framing.slim")).to_have_count(0)
        toggle.press("Enter")
        expect(page.locator(".framing.slim")).to_have_count(1)
        assert page.locator(".sources").evaluate("el => !el.getAnimations().length")
        page.emulate_media(reduced_motion="reduce")
        toggle.click()
        expect(page.locator(".framing.slim")).to_have_count(0)
        assert page.locator(".sources").evaluate("el => !el.getAnimations().length")
        browser.close()
