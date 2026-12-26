"""Read-only diagnostics over included assets and their effective crop pixels."""

from collections import Counter, defaultdict
from hashlib import sha256

from fastapi import HTTPException
from PIL import Image

from lora_studio.core import studio_core as core
from lora_studio.web import web_crops as crops
from lora_studio.web.web_labels import Labels, slots


def target(asset, crop=None):
    return {
        "source_id": asset.source_id,
        "item_id": asset.id,
        "crop_id": asset.crop_id if crop else None,
        "crop_version": crop.crop_version if crop else None,
    }


def fingerprint(image):
    small = image.resize((9, 8), Image.Resampling.LANCZOS)
    gray = small.convert("L").tobytes()
    bits = 0
    for i in range(72):
        if i % 9 != 8:
            bits = (bits << 1) | (gray[i] > gray[i + 1])
    # dHash alone can't distinguish uniform red from uniform blue.
    return (image.size, sha256(image.tobytes()).digest()), bits, small.tobytes()


def duplicates(records, report):
    groups = defaultdict(list)
    for ref, signature in records:
        groups[signature].append(ref)
    # At most five bit flips leave at least one of six bands intact.
    # Compare each candidate to its anchor, never chain distant matches.
    bands = defaultdict(list)
    clusters = {}
    for (_, bits, color), refs in groups.items():
        if len(refs) > 1:
            report("duplicate", "像素完全相同", refs, similarity=1)
        keys = [(shift, (bits >> shift) & 2047) for shift in range(0, 64, 11)]
        candidates = dict.fromkeys(anchor for key in keys for anchor in bands[key])
        for anchor in candidates:
            hash_bits, rgb = anchor
            distance = (bits ^ hash_bits).bit_count()
            if distance > 5:
                continue
            difference = sum(abs(a - b) for a, b in zip(color, rgb)) / len(rgb)
            if difference <= 18:
                score = 1 - max(distance / 64, difference / 255)
                clusters[anchor].append((refs[0], score))
                break
        else:
            anchor = bits, color
            clusters[anchor] = [(refs[0], 1)]
            for key in keys:
                bands[key].append(anchor)
    for matches in clusters.values():
        if len(matches) > 1:
            report(
                "near_duplicate",
                "构图与颜色相近，请与首图并排核对",
                [ref for ref, _ in matches],
                similarity=min(score for _, score in matches),
            )


def diagnose(project, data, rows, grouped):
    issues = []
    affected = set()
    active = [a for a in project.items if not a.excluded]
    sources = defaultdict(list)
    groups = {}
    members = defaultdict(set)
    first_in_group = {}
    cfg = data["config"]
    resolution = cfg.get("res", 512)

    def report(
        code,
        message,
        targets,
        *,
        level="warning",
        group_id=None,
        key=None,
        similarity=None,
    ):
        issues.append(
            {
                "code": code,
                "message": message,
                "targets": targets,
                "level": level,
                "group_id": group_id,
                "key": key,
                "similarity": similarity,
            }
        )
        affected.update(t["item_id"] for t in targets)

    def inspect(image, ref, threshold, records):
        w, h = image.size
        if min(w, h) < threshold:
            report("low_resolution", f"{w} × {h}，短边低于 {threshold} px", [ref])
        if max(w, h) > 3 * min(w, h):
            report("aspect", f"{w} × {h}，长短边比例超过 3:1", [ref])
        version = metadata[ref["source_id"]][1]
        records.append((ref | {"source_version": version}, fingerprint(image)))

    for a in active:
        sources[a.source_id].append(a)
        gid = "shared" if a.shared else a.group_id or "main"
        group = groups.setdefault(
            gid, {"id": gid, "name": a.group, "shared": a.shared, "crops": 0}
        )
        members[gid].add(a.source_id)
        first_in_group.setdefault(gid, a)
        group["crops"] += int(bool(a.crop_id))

    source_images, crop_images = [], []
    metadata = {}
    for sid, assets in sources.items():
        first = assets[0]
        try:
            image, token = crops.load_image(rows[first.id])
        except (HTTPException, SyntaxError):
            report(
                "unreadable",
                f"{first.filename} 无法读取",
                [target(first)],
                level="error",
            )
            affected.update(a.id for a in assets)
            continue
        metadata[sid] = (image.size, token)
        inspect(image, target(first), resolution, source_images)
        for asset in assets:
            if not asset.crop_id:
                report("pending", "尚未创建选区", [target(asset)])
                continue
            try:
                crop = crops.describe(
                    asset.id, rows[asset.id], image.size, token, resolution
                )
                box = crops.pixels(crop.effective_box, image.size)
            except (HTTPException, ValueError, TypeError):
                report(
                    "invalid_crop",
                    "选区已失效，请重新裁切",
                    [target(asset)],
                    level="error",
                )
                continue
            inspect(image.crop(box), target(asset, crop), crop.res, crop_images)
    duplicates(source_images, report)
    duplicates(crop_images, report)

    count = sum(g["crops"] for g in groups.values())
    largest = max((g["crops"] for g in groups.values() if not g["shared"]), default=0)
    for gid, g in groups.items():
        g.update(sources=len(members[gid]), ratio=g["crops"] / count if count else 0)
        if g["shared"] or not grouped or gid == "main":
            continue
        ref = target(first_in_group[gid])
        if g["crops"] < 5:
            report(
                "small_group",
                f"{g['name']} 仅有 {g['crops']} 个选区，建议至少 5 个",
                [ref],
                group_id=gid,
            )
        if g["crops"] * 3 < largest:
            report(
                "imbalance",
                f"{g['name']} 样本量不足最大组的三分之一",
                [ref],
                group_id=gid,
            )

    labels = Labels(project, data, rows, grouped, {}, metadata=metadata)
    for key, owners in labels.conflicts.items():
        report(
            "conflict",
            f"多组共用专属词 {key}",
            [],
            level="error",
            key=key,
            group_id=owners[0]["group"],
        )
    required = slots(labels.settings.mode)
    tags = Counter()
    missing = empty = global_hits = skin_hits = skins = 0
    for cid, (asset, crop) in labels.samples.items():
        review = labels.review(cid)
        ref = target(asset, crop)
        blank = [s for s in required if not review["texts"][s].strip()]
        empty += len(blank)
        if blank:
            missing += 1
            report("missing", "缺少标注 · " + "、".join(blank), [ref], level="error")
        elif any(s in review["errors"] for s in required):
            report("invalid_label", "标注无效，请检查训练档位", [ref], level="error")
        if "stale_crop" in review["review"]:
            report("stale_crop", "裁切已变化，请重新审阅", [ref], level="error")
        tags.update(
            sorted(
                {
                    t.casefold()
                    for s in required
                    for t in core.tokens(review["texts"][s])
                }
            )
        )
        # Coverage uses the effective training candidates, including injected prefixes.
        lines = [{t.casefold() for t in core.tokens(line)} for line in review["lines"]]
        if (
            lines
            and project.trigger
            and all(project.trigger.casefold() in line for line in lines)
        ):
            global_hits += 1
        if grouped and not asset.shared and (asset.group_id or asset.word):
            skins += 1
            if (
                lines
                and asset.word
                and all(asset.word.casefold() in line for line in lines)
            ):
                skin_hits += 1
    valid = len(labels.samples)
    errors = sum(i["level"] == "error" for i in issues)
    summary = {
        "errors": errors,
        "warnings": len(issues) - errors,
        "passed": len(active) - len(affected),
        "sources": len(sources),
        "crops": count,
        "missing": missing,
        "empty_ratio": empty / (valid * len(required)) if valid else 0,
        "global_coverage": global_hits / valid if valid else None,
        "skin_coverage": skin_hits / skins if skins else None,
        "conflicts": len(labels.conflicts),
    }
    return {
        "version": project.version,
        "summary": summary,
        "issues": issues,
        "groups": list(groups.values()),
        "tags": [{"tag": t, "count": n} for t, n in tags.most_common(30)],
    }
