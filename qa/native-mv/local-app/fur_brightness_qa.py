"""Measure display brightness on the common original-engine front-bell fur."""

from statistics import fmean, median

from PIL import Image


def compare_front_fur(frames, directory, lip):
    """Use the same stable pixels attributable to the fur in both captures."""
    cx, cy, rx, ry = lip
    crop = (int(cx - 1.22 * rx), int(cy - .65 * ry), int(cx + 1.22 * rx) + 1, int(cy + 1.22 * ry) + 1)

    def pixels(witness):
        with Image.open(directory / witness['name']) as image:
            return image.crop(crop).convert('RGB').getdata()

    def delta(a, b):
        return max(abs(x-y) for x, y in zip(a, b, strict=True))

    def luma(pixel):
        r, g, b = pixel
        return .2126*r + .7152*g + .0722*b

    images = []
    for frame in frames:
        states = frame['furVisibility']
        images.extend(pixels(image) for image in (frame, states['hidden'], states['restored']))

    before_luma, after_luma = [], []
    before_visible = after_visible = union = solid_count = changed_solid = 0
    width = crop[2] - crop[0]
    for index, (old, old_off, old_restored, new, new_off, new_restored) in enumerate(zip(*images, strict=True)):
        y, x = divmod(index, width)
        x, y = (x + crop[0] + .5 - cx) / rx, (y + crop[1] + .5 - cy) / ry
        distance = x*x + y*y
        if distance <= .58**2:
            solid_count += 1
            changed_solid += delta(old_off, new_off) > 3
        # The lower and side strips lie in front of the rear fur ring.
        if y < -.15 or not .92**2 <= distance <= 1.19**2 or delta(old_off, new_off) > 3:
            continue
        old_visible = delta(old, old_restored) <= 3 and min(delta(old, old_off), delta(old_restored, old_off)) >= 8
        new_visible = delta(new, new_restored) <= 3 and min(delta(new, new_off), delta(new_restored, new_off)) >= 8
        before_visible += old_visible
        after_visible += new_visible
        union += old_visible or new_visible
        if old_visible and new_visible:
            before_luma.append((luma(old) + luma(old_restored)) / 2)
            after_luma.append((luma(new) + luma(new_restored)) / 2)

    count = len(before_luma)
    differences = [new-old for old, new in zip(before_luma, after_luma, strict=True)]
    return {
        'crop': list(crop), 'commonFurPixels': count, 'baselineFurPixels': before_visible,
        'candidateFurPixels': after_visible, 'sharedFurFraction': count / max(1, union),
        'baselineMeanLuma': fmean(before_luma) if count else None,
        'candidateMeanLuma': fmean(after_luma) if count else None,
        'medianLumaGain': median(differences) if count else None,
        'brighterFraction': sum(value > 0 for value in differences) / count if count else None,
        'solidControlPixels': solid_count, 'solidControlChangedPixels': changed_solid,
        'solidControlMatchFraction': 1 - changed_solid / max(1, solid_count),
    }
