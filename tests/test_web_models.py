import json
import tomllib
from pathlib import Path

import pytest
from test_web_labels import framed, post, state
from test_web_projects import change, ok, write
from test_web_training import errors, wait_for

from lora_studio.web.web_studio import create_app, serve


@pytest.mark.parametrize(
    "mid,task,script",
    [
        ("sdxl", "style", "sdxl"),
        ("pony", "clothing", "sdxl"),
        ("flux", "character", "flux"),
        ("anima", "object", "anima"),
        ("qwen", "character", "qwen_image"),
        ("krea2", "character", "krea2"),
        ("local-xl", "style", "sdxl"),
    ],
)
def test_package_and_rehearsal(tmp_path, mid, task, script):
    if mid == "local-xl":
        (tmp_path / "demo.json").write_text(
            json.dumps(
                dict(id=mid, name="Custom", template="sdxl", vram_mib=9216, rank=12)
            )
        )
    with serve(
        create_app(
            profile_dir=tmp_path,
            projects=tmp_path / "local projects",
            allow_dry_run=True,
            hardware_mock="16",
        )
    ) as host:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        data = state(labels)
        project = ok(change(api, data["project"], base_model=mid, task_type=task))
        url = labels.removesuffix("labels") + "training"
        assert state(url)["params"]
        data = state(labels)
        for row in data["rows"]:
            data = ok(
                post(
                    labels,
                    data,
                    "save",
                    edit=dict(
                        crop_id=row["crop_id"],
                        crop_version=row["crop_version"],
                        texts={"中": "blue sky"},
                    ),
                )
            )
        snap = state(url)
        assert snap["recommendation"]["count"] == 2
        if mid == "sdxl":
            assert snap["recommended"]["res"] == 1024
            assert snap["recommended"]["steps"] == 60
        body = dict(
            version=snap["version"],
            params=snap["recommended"] | dict(steps=1, every=1, caption_mode="中"),
        )
        assert (
            write(url, body | dict(version=project["version"]), "/export").status_code
            == 409
        )
        preview = ok(write(url, body, "/preview"))
        assert preview["preview"] and not Path(preview["output_dir"]).exists()
        package = ok(write(url, body, "/export"))
        assert not errors(package), package
        folder = Path(package["output_dir"])
        assert len(list((folder / "data").rglob("*.png"))) == 2
        dataset = tomllib.loads((folder / "dataset.toml").read_text())
        commands = json.loads((folder / "commands.json").read_bytes())
        assert any(arg.endswith(script + "_train_network.py") for arg in commands[-1])
        assert dataset["datasets"][0]["enable_bucket"]
        cfg = tomllib.loads((folder / "run.toml").read_text())
        assert cfg["max_train_steps"] == 1
        assert len(commands) == (3 if mid in ("krea2", "qwen") else 1)
        if len(commands) == 3:
            assert "cache_directory" in dataset["datasets"][0]
            assert cfg["fp8_scaled"] and cfg["fp8_base"]
            assert "cache_latents.py" in commands[0][1]
            assert "cache_text_encoder_outputs.py" in commands[1][1]
        if mid == "local-xl":
            assert cfg["network_dim"] == 12
        if mid == "flux":
            assert "t5xxl" in cfg and cfg["fp8_base"]
        if mid == "anima":
            assert "qwen3" in cfg
        real = ok(write(url, body | dict(dry_run=False), "/preflight"))
        assert "model" in errors(real) and not real["token"]
        plan = ok(write(url, body | dict(dry_run=True), "/preflight"))
        assert not errors(plan), plan
        ok(
            write(
                url,
                dict(version=plan["version"], token=plan["token"], acknowledge=True),
                "/start",
            )
        )
        run = wait_for(url, lambda r: r["status"] == "completed")
        assert (
            run["dry_run"]
            and run["model_id"] == mid
            and not run["checkpoints"][0]["weight"]
        )


def test_extensions(tmp_path):
    (tmp_path / "valid.toml").write_text(
        'id="local-test"\nname="Local"\ntemplate="flux"\nrank=4'
    )
    for i, patch in enumerate(
        [
            {"script": "train.py"},
            {"rank": True},
            {"template": "moss"},
            {"lr": 0},
            {"id": "sdxl"},
            {"vram_mib": 1},
            {"res": 513},
        ]
    ):
        (tmp_path / f"{i}.json").write_text(
            json.dumps(dict(id=f"bad{i}", name="Bad", template="sdxl") | patch)
        )
    with serve(create_app(profile_dir=tmp_path)) as host:
        result = state(host + "/api/registry/models")
        assert len(result["errors"]) == 7
        rows = {r["id"]: r for r in result["items"]}
        assert rows["local-test"]["defaults"]["rank"] == 4
        assert rows["moss"]["capabilities"]["train"]
        assert not rows["local-test"]["capabilities"]["train"]
        assert rows["sdxl"]["name"] == "SDXL"
        assert rows["sdxl"]["memory"]["tiers"]["12"] == 768
        assert not any(k.startswith("bad") for k in rows)


def test_moss_export_without_enabling_launch(tmp_path):
    with serve(create_app(projects=tmp_path / "projects")) as host:
        labels, *_ = framed(host + "/api/projects", tmp_path)
        data = state(labels)
        for row in data["rows"]:
            data = ok(
                post(
                    labels,
                    data,
                    "save",
                    edit=dict(
                        crop_id=row["crop_id"],
                        crop_version=row["crop_version"],
                        texts={"中": "red sky"},
                    ),
                )
            )
        url = labels.removesuffix("labels") + "training"
        snap = state(url)
        body = dict(version=snap["version"], params=snap["params"])
        preview = ok(write(url, body, "/preview"))
        assert preview["preview"] and not Path(preview["output_dir"]).exists()
        package = ok(write(url, body, "/export"))
        assert package["exported"]
        folder = Path(package["output_dir"])
        assert tomllib.loads((folder / "dataset.toml").read_text())["datasets"]
        assert "--network_module=networks.lora_generic" in json.loads(
            (folder / "command.json").read_bytes()
        )
        assert not state(url)["runs"]


def test_pressure_and_unsupported_settings(tmp_path):
    from lora_studio.web.hardware import simulated
    from lora_studio.web.models import recommend
    from lora_studio.web.workbench import builtin_models, builtin_tasks

    model = builtin_models(tmp_path)["sdxl"]
    task = builtin_tasks()["style"]
    assert [
        recommend(model, task, 3, simulated(k))[0]["res"]
        for k in ("busy12", "12", "16", "24")
    ] == [512, 768, 1024, 1024]
    with serve(
        create_app(projects=tmp_path / "projects", hardware_mock="busy12")
    ) as host:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        p = ok(change(api, state(labels)["project"], base_model="sdxl"))
        url = labels.removesuffix("labels") + "training"
        snap = state(url)
        assert snap["recommendation"]["level"] == "avoid"
        assert "swap" not in snap["params"]
        result = ok(
            write(
                url,
                dict(version=p["version"], params=snap["params"] | {"script": "other"}),
                "/export",
            )
        )
        assert not result["exported"] and "params" in errors(result)
        assert not state(url)["runs"]
        assert (
            state(host + "/api/registry/profile-schema")["additionalProperties"]
            is False
        )
        p = ok(change(api, p, base_model="flux"))
        assert state(url)["params"]["fp8_base"]
        ok(change(api, p, base_model="qwen"))
        snap = state(url)
        assert not any(key.startswith("cache_") for key in snap["params"])
        assert snap["params"]["rank"] == 8


def test_do_not_copy_old_model_files(tmp_path):
    with serve(create_app(projects=tmp_path / "projects")) as host:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        data = state(labels)
        ok(change(api, data["project"], base_model="flux"))
        data = state(labels)
        for row in data["rows"]:
            data = ok(
                post(
                    labels,
                    data,
                    "save",
                    edit=dict(
                        crop_id=row["crop_id"],
                        crop_version=row["crop_version"],
                        texts={"中": "red sky"},
                    ),
                )
            )
        url = labels.removesuffix("labels") + "training"
        snap = state(url)
        body = dict(version=snap["version"], params=snap["params"])
        preview = ok(write(url, body, "/preview"))
        assert preview["preview"] and not Path(preview["output_dir"]).exists()
        package = ok(write(url, body, "/export"))
        assert package["exported"]
        folder = Path(package["output_dir"])
        settings = json.loads((folder / "settings.json").read_bytes())
        assert "swap" not in settings and "workflow" not in settings
        assert not (folder / "command.json").exists()
        assert not state(url)["runs"]


@pytest.mark.parametrize(
    "baseline,res,level",
    [(8192, 1024, "trial"), (11264, 768, "trial"), (13312, 512, "trial"),
     (18432, 512, "avoid")],
)
def test_card_and_recommendation_match_final_assessment(tmp_path, baseline, res, level):
    (tmp_path / "local.json").write_text(json.dumps(
        dict(id="local", name="Local", template="sdxl", vram_mib=baseline)
    ))
    with serve(create_app(
        profile_dir=tmp_path, projects=tmp_path / "projects", hardware_mock="16"
    )) as host:
        api = host + "/api/projects"
        labels, *_ = framed(api, tmp_path)
        p = ok(change(api, state(labels)["project"], base_model="local", task_type="style"))
        snap = state(labels.removesuffix("labels") + "training")
        params, advice = snap["recommended"], snap["recommendation"]
        hardware = host + "/api/hardware"
        assessment = ok(write(hardware, dict(
            project_id=p["id"], model_id="local", params=params
        ), "/assess"))
        assert params["steps"] == 60
        if level == "trial":
            assert assessment["level"] == "ok", assessment
            assert assessment["required_mib"] <= advice["budget_mib"]
        else:
            assert assessment["level"] == "error"
        assert params["res"] == res and advice["level"] == level
        card = state(hardware + "/profile")["plans"]["local"]
        assert card["level"] == level
        assert card["required_mib"] == advice["required_mib"] == assessment["required_mib"]
        assert card["res"] == res and card["rank"] == params["rank"]
