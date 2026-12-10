"""Use another OCR resolution on the same native download settings frame."""


def _footer_button(metadata, cancel):
    if cancel is None:
        return None
    _, top, right, bottom = cancel["bounds"]
    center_y = (top + bottom) / 2
    boxes = {tuple(transform["crop"]) for transform in metadata.get("ocr_transforms", ())
             if transform.get("mode") == "pink" and transform.get("psm") == 7
             and transform["crop"][0] > right and transform["crop"][1] < center_y < transform["crop"][3]}
    return boxes.pop() if len(boxes) == 1 else None


def _same_caption(previous, current):
    return (current is not None and previous["text"].casefold() == current["text"].casefold()
            and all(abs(a - b) <= 3 for a, b in zip(previous["bounds"], current["bounds"])))


def recover_settings_captions(image, metadata, original, read_ocr, analyze):
    """Re-run the original state machine with measured captions from this PNG."""
    words, transform = read_ocr(image, scale=2, psm=11)
    reread = {**metadata, "words": words}
    result = analyze(image, reread, "settings")
    transforms = [transform]
    captions = result["observations"]
    if captions["ok_caption"] is None:
        button = _footer_button(metadata, captions["cancel_caption"])
        if button is not None:
            buttons, transform = read_ocr(image, crop=button, scale=4, mode="pink", psm=7)
            transforms.append(transform)
            # The exact-OK guard still considers every previously detected pink label.
            reread["button_words"] = [*metadata.get("button_words", ()), *buttons]
            result = analyze(image, reread, "settings")
            captions = result["observations"]

    previous = original["observations"]
    for name in ("full_caption", "light_caption", "ok_caption", "cancel_caption"):
        if previous[name] is not None and not _same_caption(previous[name], captions[name]):
            return original
    for option in previous["light_options"]:
        if not any(_same_caption(option, current) and option["variant"] in ("unclassified", current["variant"])
                   for current in captions["light_options"]):
            return original
    captions["settings_caption_ocr_transforms"] = [*previous.get("settings_caption_ocr_transforms", ()), *transforms]
    return result


def recover_scroll(observed, first_scroll):
    """Offer one reverse swipe when the exact regular Light row traveled too far."""
    current = observed["observations"]
    previous = first_scroll["observations"]
    if (first_scroll["state"] != "settings-radio-clipped" or observed["action"] is not None
            or current["surface"] != previous["surface"]
            or current["full_caption"] is not None or current["light_caption"] is None):
        return observed
    for caption in ("ok_caption", "cancel_caption"):
        if not _same_caption(previous[caption], current[caption]):
            return observed

    prior = previous["light_caption"]
    light = current["light_caption"]
    size = [word["text"].casefold() for word in light["suffix_words"][:2]]
    if (size != [word["text"].casefold() for word in prior["suffix_words"][:2]]
            or any(abs(prior["bounds"][i] - light["bounds"][i]) > 3 for i in (0, 2))):
        return observed
    left, top, right, bottom = light["bounds"]
    action = first_scroll["action"]
    requested = action["start"][1] - action["end"][1]
    traveled = (prior["bounds"][1] + prior["bounds"][3] - top - bottom) / 2
    if requested <= 0 or traveled < max(2 * requested, requested + 2 * (bottom - top)):
        return observed

    # Use the measured response to the previous gesture to bound the correction.
    distance = round(requested * (traveled - requested) / traveled)
    start = [int((left + right) / 2), int((top + bottom) / 2)]
    end = [start[0], start[1] + distance]
    footer = min(current["ok_caption"]["bounds"][1], current["cancel_caption"]["bounds"][1])
    if distance <= 0 or end[1] >= footer - (bottom - top):
        return observed
    return {**observed, "action": {"kind": "scroll-download", "caption": "Recover clipped Full Download",
                                   "bounds": light["bounds"], "confidence": light["confidence"],
                                   "start": start, "end": end, "duration_ms": 650}}
