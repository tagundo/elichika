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
