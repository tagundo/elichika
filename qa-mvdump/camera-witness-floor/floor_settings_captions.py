"""Exact same-PNG fallback for the missing captions in stock GL18.7 Floor QA."""
from hashlib import sha256
from io import BytesIO
import math
import re

from PIL import Image, UnidentifiedImageError
from subprocess import CalledProcessError, TimeoutExpired

from native_download_flow import _light_options, _phrase_matches, _usable, analyze


SIZE = 720, 1280
SURFACE = {'left': 0, 'top': 0, 'right': SIZE[0], 'bottom': SIZE[1]}
HEADER = 245, 445, 476, 487
CANCEL = 191, 789, 266, 820
OK = 463, 789, 518, 820
PINK_OK = 443, 783, 536, 826
# Exact current text is re-read in either stock layout. The first layout is
# clipped below the Light row, and the second is after native scroll input.
ROWS = (
    ((182, 635, 430, 656), (182, 735, 430, 758)),
    ((182, 610, 430, 630), (182, 707, 430, 732)),
)
# In both observed chooser positions the regular Light caption begins
# 98 pixels below Full. Use this only to find text in the current PNG.
FULL_ANCHOR = 182, 600, 430, 665
LIGHT_CAPTION_DELTA = 98
ACTION_STATES = {
    'settings-radio-clipped': 'scroll-download',
    'settings-full-selected': 'choose-light',
    'settings-light-exclusively-selected': 'confirm-light',
}


def _inside(word, crop):
    left, top, right, bottom = word['bounds']
    return crop[0] <= left < right <= crop[2] and crop[1] <= top < bottom <= crop[3]


def _close(left, right):
    return len(left) == len(right) == 4 and all(abs(a - b) <= 3 for a, b in zip(left, right))


def _words(image, box, ocr_words, mode='normal', *, scale=4):
    try:
        raw, _ = ocr_words(image, crop=box, scale=scale, psm=7, mode=mode)
    except (CalledProcessError, TimeoutExpired):
        return []
    words = _usable(raw, *SIZE)
    return sorted(words, key=lambda row: row['bounds'][0]) if all(_inside(word, box) for word in words) else []


def _sized(words, kind):
    if len(words) != 4:
        return False
    name, download, size, unit = (row['text'].casefold() for row in words)
    return (name == kind and download == 'download' and re.fullmatch(r'\(\d+(?:\.\d+)?', size) is not None and
            unit == 'mb)' and len(_phrase_matches(words, kind, 'Download')) == 1)


def _word_matches(words, text):
    return [word for word in words if word['text'].casefold() == text]


def _replace_only_missing(words, current, cropped, crop):
    if current:
        return words
    return [word for word in words if not _inside(word, crop)] + cropped


def _relative_light(image, metadata, words, buttons, header, full, cancel, ok, ocr_words):
    if not all((_inside(full, FULL_ANCHOR), _inside(cancel, CANCEL), _inside(ok, OK))):
        return None, False
    left, top, _, _ = full['bounds']
    crop = (math.floor(left) - 11, math.floor(top) + LIGHT_CAPTION_DELTA - 8,
            FULL_ANCHOR[2], math.ceil(top) + LIGHT_CAPTION_DELTA + 23)
    if crop[3] >= min(cancel['bounds'][1], ok['bounds'][1]):
        return None, False
    if any(_inside(word, crop) and 'auto-delete' in word['text'].casefold() for word in words):
        return None, True
    # One bounded alternative is also helpful when resolution or token
    # segmentation differs. Neither OCR result can bypass the stock analyzer.
    for scale in (6, 4):
        cropped = _words(image, crop, ocr_words, scale=scale)
        if any('auto-delete' in word['text'].casefold() for word in cropped):
            return None, True
        if not _sized(cropped, 'light') or not cropped[2]['text'].isascii():
            continue
        _, light = _light_options(cropped)
        if light is None or abs(light['bounds'][0] - left) > 3 or abs(light['bounds'][1] - top - LIGHT_CAPTION_DELTA) > 4:
            continue
        updated = _replace_only_missing(words, None, cropped, crop) + header
        result = analyze(image, {**metadata, 'words': updated, 'button_words': buttons}, 'settings')
        if _action(result):
            result['observations']['floor_relative_light_recovery'] = True
            return result, False
    return None, False


def _action(result):
    action = result.get('action')
    return action and ACTION_STATES.get(result['state']) == action.get('kind')


def recover_caption_context(png, metadata, ocr_words, pink_rectangles):
    """Require exact recorded chooser context and let the stock analyzer plan input."""
    if (not isinstance(png, bytes) or len(png) > 4 * 1024 * 1024 or
            metadata.get('surface') != SURFACE or metadata.get('screenshot_sha256') != sha256(png).hexdigest()):
        return None
    words, buttons = metadata.get('words'), metadata.get('button_words')
    if not isinstance(words, list) or not isinstance(buttons, list):
        return None
    words, buttons = _usable(words, *SIZE), _usable(buttons, *SIZE)
    full = _phrase_matches(words, 'Full', 'Download')
    light_options, light = _light_options(words)
    cancel, ok = _word_matches(words, 'cancel'), _word_matches(buttons, 'ok')
    if max(len(full), len(cancel), len(ok)) > 1 or light_options and light is None:
        return None
    if full and light and cancel and ok:
        return None

    try:
        image = Image.open(BytesIO(png))
    except (UnidentifiedImageError, OSError):
        return None
    with image as image:
        if image.size != SIZE or image.format != 'PNG':
            return None
        header = _words(image, HEADER, ocr_words)
        if [word['text'].casefold() for word in header] != ['data', 'download', 'settings']:
            return None
        if sum(_close(box, PINK_OK) for box in pink_rectangles(image)) != 1:
            return None
        if full and cancel and ok and not light_options:
            recovered, conflict = _relative_light(image, metadata, words, buttons, header,
                                                   full[0], cancel[0], ok[0], ocr_words)
            if conflict:
                return None
            if recovered is not None:
                recovered['observations']['floor_exact_caption_recovery'] = True
                return recovered
        cancel_crop = _words(image, CANCEL, ocr_words)
        ok_crop = _words(image, OK, ocr_words, mode='pink')
        if ([word['text'].casefold() for word in cancel_crop] != ['cancel'] or
                [word['text'].casefold() for word in ok_crop] != ['ok']):
            return None

        layouts = []
        for full_box, light_box in ROWS:
            full_crop = _words(image, full_box, ocr_words)
            light_crop = _words(image, light_box, ocr_words)
            if _sized(full_crop, 'full') and _sized(light_crop, 'light') and _light_options(light_crop)[1]:
                layouts.append((full_box, light_box, full_crop, light_crop))
        if len(layouts) != 1:
            return None
        full_box, light_box, full_crop, light_crop = layouts[0]
        full_bounds = _phrase_matches(full_crop, 'Full', 'Download')[0]['bounds']
        light_bounds = _light_options(light_crop)[1]['bounds']
        for original, recovered in ((full[0] if full else None, full_bounds), (light, light_bounds),
                                     (cancel[0] if cancel else None, cancel_crop[0]['bounds']),
                                     (ok[0] if ok else None, ok_crop[0]['bounds'])):
            if original is not None and not _close(original['bounds'], recovered):
                return None
        updated = _replace_only_missing(words, full, full_crop, full_box) + header
        updated = _replace_only_missing(updated, light, light_crop, light_box)
        updated = _replace_only_missing(updated, cancel, cancel_crop, CANCEL)
        updated_buttons = _replace_only_missing(buttons, ok, ok_crop, OK)
        result = analyze(image, {**metadata, 'words': updated, 'button_words': updated_buttons}, 'settings')
        if not _action(result):
            return None
        result['observations']['floor_exact_caption_recovery'] = True
        return result
