"""Measure display brightness on the original-engine fur and solid bell."""

from statistics import fmean, median

from PIL import Image


def compare_front_fur(frames, directory, lip):
    """Use matching fur pixels and a separate solid-only strip in both poses."""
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

    def summary(before, after):
        differences = [new-old for old, new in zip(before, after, strict=True)]
        count = len(differences)
        return {
            'pixels': count,
            'baselineMeanLuma': fmean(before) if count else None,
            'candidateMeanLuma': fmean(after) if count else None,
            'medianLumaGain': median(differences) if count else None,
            'brighterFraction': sum(value > 0 for value in differences) / count if count else None,
        }

    images = []
    for frame in frames:
        states = frame['furVisibility']
        images.extend(pixels(image) for image in (frame, states['hidden'], states['restored']))

    before_luma, after_luma = [], []
    before_solid, after_solid = [], []
    before_visible = after_visible = union = 0
    width = crop[2] - crop[0]
    for index, (old, old_off, old_restored, new, new_off, new_restored) in enumerate(zip(*images, strict=True)):
        y, x = divmod(index, width)
        x, y = (x + crop[0] + .5 - cx) / rx, (y + crop[1] + .5 - cy) / ry
        distance = x*x + y*y
        # The separate inner cone strip stays clear of the rear rim and center horn.
        if y >= .1 and .5**2 <= distance <= .8**2:
            if max(delta(old, old_off), delta(old_off, old_restored),
                   delta(new, new_off), delta(new_off, new_restored)) <= 3:
                before_solid.append(luma(old_off))
                after_solid.append(luma(new_off))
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

    fur, solid = summary(before_luma, after_luma), summary(before_solid, after_solid)
    contrast = {}
    if fur['pixels'] and solid['pixels']:
        contrast = {arm:fur[f'{arm}MeanLuma'] - solid[f'{arm}MeanLuma'] for arm in ('baseline', 'candidate')}
        contrast['change'] = contrast['candidate'] - contrast['baseline']
    return {
        'crop': list(crop), 'baselineFurPixels': before_visible, 'candidateFurPixels': after_visible,
        'sharedFurFraction': fur['pixels'] / max(1, union),
        'fur': fur, 'solid': solid, 'furMinusSolidMeanLuma': contrast,
    }
