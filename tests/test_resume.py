import json
import tempfile
import unittest
from pathlib import Path

from lora_studio.core import studio_core as core


def make_state(root, step=3000, rank=32, alpha=32.0, base="MiaoMiao Harem V1.1", name="janus"):
    state = root / f"{name}-step{step:08d}-state"
    state.mkdir(parents=True)
    (state / "train_state.json").write_text(
        json.dumps({"current_epoch": 18, "current_step": step}), encoding="utf8"
    )
    for f in ("model.safetensors", "optimizer.bin", "scheduler.bin"):
        (state / f).write_bytes(b"x")
    cfg = core.preset("角色", 1)
    cfg.update(name=name, base=base, rank=rank, alpha=alpha)
    core.save(root / "settings.json", cfg)
    return state


class Resume(unittest.TestCase):
    def cfg(self, state, **kw):
        item = core.ingest(core.ROOT / "data/smoke/b_window_portrait.png", "角色")
        cfg = core.preset("角色", 1)
        cfg.update(
            name="janus",
            base="MiaoMiao Harem V1.1",
            steps=600,
            every=600,
            trigger="mytoken",
            prompt="A ship.",
            preview=True,
            resume=state.as_posix() if state else "",
            **kw,
        )
        return item, cfg

    def test_state_info(self):
        with tempfile.TemporaryDirectory() as d:
            state = make_state(Path(d))
            info = core.state_info(state)
            self.assertEqual(info["step"], 3000)
            self.assertEqual((info["base"], info["rank"], info["alpha"]), ("MiaoMiao Harem V1.1", 32, 32.0))
            (state / "optimizer.bin").unlink()
            with self.assertRaises(ValueError):
                core.state_info(state)
            with self.assertRaises(ValueError):
                core.state_info(Path(d) / "nope")

    def test_prepare_resume(self):
        with tempfile.TemporaryDirectory() as d:
            state = make_state(Path(d))
            item, cfg = self.cfg(state)
            cmd = core.prepare(Path(d) / "trial", [item], cfg)
            self.assertIn(f"--resume={Path(state)}", cmd)
            self.assertIn("--max_train_steps=600", cmd)
            self.assertIn("--initial_step=0", cmd)
            self.assertIn("--save_last_n_steps_state=600", cmd)
            self.assertIn("--save_state", cmd)
            self.assertIn("--save_state_on_train_end", cmd)
            self.assertFalse(any(x.startswith("--network_weights") for x in cmd))
            saved = json.loads((Path(d) / "trial/settings.json").read_text(encoding="utf8"))
            self.assertEqual(saved["resume_base"], 3000)

    def test_chain_step_counter(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)
            state=make_state(path,step=1560)
            cfg=json.loads((path/'settings.json').read_text('utf8'))
            cfg.update(resume_base=1440, steps=1560)
            core.save(path/'settings.json',cfg)
            self.assertEqual(core.state_info(state)['step'],3000)
            self.assertEqual(core.state_info(state)['local_step'],1560)

    def test_prepare_resume_guard(self):
        with tempfile.TemporaryDirectory() as d:
            state = make_state(Path(d))
            item, cfg = self.cfg(state, rank=8)
            with self.assertRaises(ValueError):
                core.prepare(Path(d) / "trial", [item], cfg)
            item, cfg = self.cfg(state, weights=str(Path(d) / "x.safetensors"))
            with self.assertRaises(ValueError):
                core.validate(cfg)

    def test_prepare_keeps_state(self):
        with tempfile.TemporaryDirectory() as d:
            item, cfg = self.cfg(None)
            cmd = core.prepare(Path(d) / "trial", [item], cfg)
            self.assertIn("--save_state", cmd)
            self.assertIn("--save_state_on_train_end", cmd)
            self.assertIn("--save_last_n_steps_state=600", cmd)
            self.assertFalse(any(x.startswith("--resume") for x in cmd))


if __name__ == "__main__":
    unittest.main()
