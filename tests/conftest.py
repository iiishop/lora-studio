"""Opt-in, offline compatibility environment for the original desktop suite."""

from pathlib import Path

import pytest


def pytest_addoption(parser):
    parser.addoption(
        "--offline-training",
        action="store_true",
        help="Use temporary model paths and synthetic images for legacy tests",
    )


@pytest.fixture(scope="session")
def training_files(tmp_path_factory):
    import numpy as np
    from PIL import Image
    from safetensors.numpy import save_file

    root = tmp_path_factory.mktemp("training")
    image = root / "data/smoke/b_window_portrait.png"
    image.parent.mkdir(parents=True)
    Image.new("RGB", (512, 768), "blue").save(image)
    image.with_suffix(".txt").write_text("A blue rectangle.", encoding="utf8")
    for name in ("base", "other", "te", "vae", "tokenizer.json", "moss_image_train_network.py"):
        (root / name).touch()

    # Exercise weight_info's real metadata and shape checks without private weights.
    old = root / "checks/20261212-224453/studio_check.safetensors"
    old.parent.mkdir(parents=True)
    tensors = {}
    for layer in range(42):
        for part in ("q", "k", "v", "o", "ffn_down", "ffn_up_gate"):
            prefix = f"lora_unet_layers_{layer}_proj_{part}."
            width = 8192 if part == "ffn_down" else 3072
            height = 16384 if part == "ffn_up_gate" else 3072
            tensors[prefix + "lora_down.weight"] = np.zeros((4, width), dtype="f2")
            tensors[prefix + "lora_up.weight"] = np.zeros((height, 4), dtype="f2")
            tensors[prefix + "alpha"] = np.array(1.0, dtype="f4")
    save_file(
        tensors,
        old,
        metadata={
            "ss_base_model_version": "moss_image",
            "ss_network_module": "networks.lora_generic",
            "ss_network_dim": "4",
            "ss_network_alpha": "1",
            "ss_sd_model_name": "base",
        },
    )
    return root


@pytest.fixture(autouse=True)
def offline_training(request, monkeypatch):
    if not request.config.getoption("--offline-training") or request.path.name == "test_web.py":
        return
    import sys

    from lora_studio.core import studio_core as core

    if request.node.nodeid == "tests/test_studio.py::Studio::test_local":
        pytest.skip("Requires local BLIP weights and vocabulary")
    if request.node.nodeid == "tests/test_multicap.py::Multi::test_native":
        pytest.skip("Requires external MOSS sd-scripts and its training environment")
    root = request.getfixturevalue("training_files")
    for name in ("ROOT", "TOK", "SD"):
        monkeypatch.setattr(core, name, root)
    monkeypatch.setattr(core, "PY", Path(sys.executable))
    monkeypatch.setattr(core, "TE", root / "te")
    monkeypatch.setattr(core, "VAE", root / "vae")
    monkeypatch.setattr(
        core, "BASES", {"MiaoMiao Harem V1.1": root / "base", "Kromoss": root / "other"}
    )
