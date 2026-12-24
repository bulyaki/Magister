"""Normalize AX points, UIA screen pixels and GTK logical units exactly once."""


def ax_transform(rect, displays):
    # NSScreen frames use bottom-left coordinates. AX starts at the top
    # left of the primary display. Keep negative desktop origins signed.
    x, y, w, h = rect
    scale, best = None, 0
    for left, bottom, width, height, factor in displays:
        top = displays[0][3]-bottom-height
        dx = max(0, min(x+w, left+width)-max(x, left))
        dy = max(0, min(y+h, top+height)-max(y, top))
        if dx*dy > best:
            best, scale = dx*dy, factor
    return dict(origin=[x, y], scale=scale)


def local_box(rect, origin, factor):
    x, y, w, h = rect
    return [(x-origin[0])*factor, (y-origin[1])*factor, w*factor, h*factor]


def uia_transform(bounds, dpi):
    return dict(origin=[bounds.left, bounds.top], scale=dpi/96)


def uia_box(rect, transform):
    # A per-monitor aware UIA client already receives physical pixels.
    return local_box((rect.left, rect.top, rect.right-rect.left, rect.bottom-rect.top),
                     transform['origin'], 1)


def clip(box, width, height):
    x, y, w, h = box
    # Round the shared edge once, including for fractional desktop scales.
    right, bottom = min(width, round(x+w)), min(height, round(y+h))
    x, y = max(0, round(x)), max(0, round(y))
    if right > x and bottom > y:
        return [x, y, right-x, bottom-y]
