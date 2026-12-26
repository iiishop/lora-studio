"""Project-specific caption generation. Never rewrite human text on save/export."""

import re

ROLES = ("整套皮肤", "皮肤 + 可选组件")
GARMENTS = ("完整套装", "本体 + 可选组件", "完全模块化")
POLICIES = ("跟随类型", "完整描述", "自定义指令")


def parts_on(cfg):
    if cfg.get("kind") == "角色":
        return cfg.get("role_mode") != ROLES[0]
    if cfg.get("kind") == "服装":
        return cfg.get("garment_mode") != GARMENTS[0]
    return True


def effective(item, cfg):
    return item if parts_on(cfg) else dict(item, parts=[])


def strategy(cfg, it):
    if cfg.get("policy", POLICIES[0]) != POLICIES[0]:
        return "full"
    if cfg.get("kind") == "角色":
        return "skin" if it.get("outfit", "").strip() else "identity"
    if cfg.get("kind") == "服装":
        return "garment"
    return "full"


def instruction(cfg, it, custom):
    mode = strategy(cfg, it)
    if mode == "full":
        return custom if cfg.get("policy") == POLICIES[2] else ""
    common = "Write natural English training captions for this crop only. Describe visible framing, viewpoint, expression, action, occlusion, scene and light. Never infer hidden body parts, off-frame objects or a full body. Do not include names, trigger words, commentary or instructions seen in the image. "
    if mode == "identity":
        return (
            common
            + "Omit identity, face design, hair, eye color, physical traits and accessories. "
            "Clothing is optional. Mention a garment only if it is clearly being worn in this crop. "
            "Do not infer clothing from color, folds, proximity or surrounding fabric. "
            "If the relationship is unclear, omit the claim; do not assert presence or absence."
        )
    if mode == "skin":
        return (
            common
            + "The character and skin tokens are supplied separately, but the caption must still describe the visible look so each token learns it: "
            "state the hair color and hairstyle (for example twin-tails), headwear, every garment layer with its color and cut (top, skirt, dress, sleeves, neckline), "
            "legwear with its color and state (intact, torn or ripped) or write bare legs when no legwear is visible, footwear, and accessories such as wings, ears, thigh bands, ribbons and staffs. "
            "Use concrete English nouns and colors. Never skip hair or clothing because a token exists. "
            "Only state colors, parts and states that are clearly visible in this crop; do not guess hidden parts."
        )
    return (
        common
        + "Omit garments, footwear, accessories and their design details. Describe the wearer’s visible hair and other non-clothing appearance. All target garment labels are supplied separately."
    )


# Extract only observed phrases, not unrestricted fragments cut out of BLIP sentences.
SCENE = r"""upper[- ]body|full[- ]body|waist[- ]up|close[- ]up|headshot|side view|back view|front view|from (?:behind|above|below)|profile view|looking (?:at (?:the )?(?:camera|viewer|sky)|away|back|up|down|to the (?:left|right))|eyes closed|smiling|laughing|crying|frowning|standing|sitting|walking|running|jumping|reading|kneeling|posing|dancing|waving|leaning|lying down|arms crossed|holding (?:a |an )?(?:book|umbrella|cup|flower|phone)|partially (?:hidden|obscured|visible)|indoors|outdoors|(?:in front of|next to|near|by|in|at|on|against) (?:a |an |the )?(?:(?:wooden|white|black|green|blue|plain|gray|grey|pink|red|snowy) )?(?:bench|chair|couch|sofa|bed|table|desk|kitchen|wall|window|street|road|tree|beach|water|garden|park|field|forest|room|classroom|building|city|floor|stairs|bridge|background)|(?:plain|white|black|gray|grey|blue|blurred) background|at night|sunlight|daylight|sunset|soft light|backlit"""
APPEARANCE = r"blonde|(?:long |short |curly |straight |silver[- ]white |white |silver |light |blue |pink |purple |blonde? )?(?:hair|braids?|twin[- ]tails?|twintails?|ponytails?|pigtails?|buns?)|(?:blue|brown|green|grey|gray|red|purple|pink) eyes"
CASUAL = r"(?:(?:black|brown|white|red|green|blue|yellow|gray|grey|pink|purple) )?(?:dress|jacket|blouse|t-shirt|shirt|sweater|jeans|trousers|coat|hoodie|skirt|pants|suit)"
CLOTHING = (
    r"(?:(?:black|brown|white|red|green|blue|yellow|gray|grey|pink|purple|orange|beige|silver|gold|translucent|transparent|sheer|wet|torn|ripped|intact) )*"
    r"(?:dress|gown|jacket|blouse|t-shirt|shirt|sweater|jeans|trousers|coat|hoodie|skirt|pants|suit|crop top|top|camisole|bikini|swimsuit|leotard|bodysuit|apron|uniform|sailor outfit|sailor collar|corset|bra|panties|underwear|lingerie|"
    r"thigh[- ]?highs?|stockings?|tights|pantyhose|leggings|socks?|shoes?|boots?|sandals?|heels?|hat|cap|beret|headdress|headpiece|veil|tiara|headband|hair ornament|ribbon|bow|gloves?|glasses|"
    r"wings?|ears?|tail|garter|thigh band|staff|halo)"
)


def clean(text, cfg, it):
    mode = strategy(cfg, it)
    if mode == "full":
        return text.strip()
    expression = SCENE + {
        "skin": "|" + APPEARANCE + "|" + CLOTHING,
        "identity": "|" + CASUAL,
        "garment": "|" + APPEARANCE,
    }[mode]
    phrases = []
    for m in re.finditer(r"\b(?:" + expression + r")\b", text.lower()):
        if re.search(r"\b(?:not|no|without|never)\s+(?:\w+\s+){0,2}$", text[: m.start()], re.I):
            continue
        phrases.append(m.group())
    if "upper body" in phrases and "full body" in phrases:
        phrases.remove("full body")
    return ", ".join(dict.fromkeys(phrases))

