"""Isolated CPU rehearsal. Emits simulated progress, never trainer weights."""

import json
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps


def main(folder, state):
    offset = 0
    if state:
        checkpoint = Path(state)
        saved = json.loads(checkpoint.read_bytes())
        offset = saved["step"]
        if (
            saved["run"] != checkpoint.parent.name
            or checkpoint.name != f"dry-{offset}.json"
        ):
            raise ValueError("Invalid rehearsal checkpoint")
    cfg = json.loads((folder / "settings.json").read_text(encoding="utf8"))
    assert cfg["dry_run"]
    count = cfg["steps"]
    items = json.loads((folder / "images.json").read_bytes())
    sources = {}
    for file in sorted((folder / "data").rglob("*.png")):
        # Match flow_exam.skins, including the empty key for the public subject.
        subject_id = (items[int(file.stem)]["outfit"] or "").strip()
        sources.setdefault(subject_id, file)
    side = cfg["side"]
    tick = max(1, count // 80)
    for step in range(1, count + 1):
        if step % tick and step % cfg["every"] and step != count:
            continue
        time.sleep(6 / min(80, count))
        absolute = offset + step
        if not step % cfg["every"] or step == count:
            for i, q in enumerate(cfg.get("exam_rows", [])):
                with Image.open(sources[q["subject_id"]]) as photo:
                    image = ImageOps.pad(photo.convert("RGB"), (side, side))
                draw = ImageDraw.Draw(image)
                draw.rectangle((0, 0, side, 34), fill="#24212e")
                draw.text(
                    (8, 8),
                    f"DRY RUN  /  {absolute}  /  {q['seed']}  /  {i + 1}",
                    fill="white",
                )
                image.save(folder / f"dry-{absolute}-{i}.png")
            file = folder / f"dry-{absolute}.json"
            file.with_suffix(".tmp").write_text(
                json.dumps(dict(run=folder.name, step=absolute))
            )
            file.with_suffix(".tmp").replace(file)
        print(f"steps: {step}/{count} loss={1 / (1 + absolute * 0.025):.5f}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
