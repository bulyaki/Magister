"""Choose the smallest useful observation inside one validated window."""
from copy import deepcopy
import hashlib
import re
import time

from geometry import clip


def plan(nodes, size, need=None):
    """None means native. An empty list means full visual inference."""
    width, height = size
    useful = False
    regions = []
    for node in nodes:
        if node.get('visible') is False or node.get('sensitive'):
            continue
        label = (node.get('name') or '').strip()
        role = node['role']
        if need and label == need:
            need = None
        if role == 'window':
            continue
        placeholder = re.fullmatch(r'(?:row|item|cell)\s*#?\d+', label, re.I)
        if label and not placeholder and role not in ('group', 'unknown'):
            useful = True
        box = node.get('box')
        if not box or node.get('children'):
            continue
        # Unnamed icon buttons and decorative text are common. A missing
        # named lookup can still escalate to the whole authorised window.
        if placeholder or (not label and box[2] >= 48 and
                           role in ('button', 'menuItem', 'checkBox', 'listItem')):
            rect = clip(box, width, height)
            if rect and rect not in regions:
                regions.append(rect)
                if len(regions) > 12:
                    return []
    if sum(w*h for _, _, w, h in regions) > width*height*.4:
        return []
    if regions:
        return regions
    return None if useful and not need else []


def read_regions(engine, image, regions, cache):
    """Cache OCR by exact masked pixels. Never reuse a whole animated window."""
    start = time.perf_counter()
    found, saved = [], {}
    hits = 0
    for x, y, w, h in regions:
        crop = image.crop((x, y, x+w, y+h))
        key = (x, y, w, h, crop.mode, hashlib.sha256(crop.tobytes()).digest())
        if key in cache:
            rows = deepcopy(cache[key])
            hits += 1
        else:
            rows = engine.text(crop)
            for node in rows:
                node['box'][0] += x
                node['box'][1] += y
        saved[key] = deepcopy(rows)
        found.extend(rows)
    cache.clear()
    cache.update(saved)
    return found, dict(ocr=(time.perf_counter()-start)*1000, regions=len(regions),
                       reusedRegions=hits, regionPixels=sum(w*h for _, _, w, h in regions))
