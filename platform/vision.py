"""Local CPU inference. No implicit downloads or remote inference."""
from copy import deepcopy
import hashlib
import time
from pathlib import Path
from PIL import Image

from model_loader import MODELS, detector, ocr


def load(path):
    from PIL import ImageOps
    if not Path(path).is_file() or Path(path).stat().st_size > 64000000:
        raise RuntimeError('IMAGE_FILE_LIMIT')
    with Image.open(path, formats=['PNG', 'JPEG']) as f:
        if f.width*f.height > 20000000 or max(f.size) > 32768 or getattr(f, 'n_frames', 1) != 1:
            raise RuntimeError('IMAGE_SIZE_LIMIT')
        return ImageOps.exif_transpose(f).convert('RGB')


def overlap(a, b):
    x, y, w, h = a
    u, v, r, s = b
    return max(0, min(x+w, u+r)-max(x, u))*max(0, min(y+h, v+s)-max(y, v))


def area(b):
    return b[2]*b[3]


def owner(boxes, rect):
    # The detector returns the smallest regions first.
    threshold = .8*area(rect)
    return next((n for n in boxes if overlap(n['box'], rect) >= threshold), None)


def region(box, score, name=None):
    node = dict(role='region', box=list(box), sources=['vision'], confidence=round(score, 3),
                inferred=['box', 'role', 'parent'], children=[])
    if name:
        node.update(name=name, role='text')
        node['sources'].append('ocr')
        node['inferred'].append('name')
    return node


def glyph_box(image, line, box, background):
    """A detector proposal hugging the letters on a continuous background."""
    if ' ' not in line['name']:
        return False
    x, y, w, h = line['box']
    if box:
        a, b, r, s = box['box']
        if max(abs(x-a), abs(y-b), abs(x+w-a-r), abs(y+h-b-s)) > .25*h:
            return False
    # A distinct border or backplate remains a hard grouping boundary.
    if x < 3 or y < 2 or x+w+3 > image.width or y+h+2 > image.height:
        return False
    edges = [(x-3, y-2, x+w+3, y-1), (x-3, y+h+1, x+w+3, y+h+2),
             (x-3, y, x-2, y+h), (x+w+2, y, x+w+3, y+h)]
    return all(abs(value-tone) <= 12 for edge in edges
               for pair, tone in zip(image.crop(edge).getextrema(), background) for value in pair)


def group_lines(image, rows, boxes, reread):
    """Infer short wrapped labels, retaining the exact OCR lines as children."""
    if len(rows) < 2:
        return rows
    grouped = []
    absorbed = set()
    for row in sorted(rows, key=lambda n: n['box'][1]):
        u, v, width, height = row['box']
        # Reading order interleaves columns. Look for the nearest overlapping
        # line above this one and never skip an intervening line in its column.
        # Limit the scan on text-dense pages, keeping ambiguous rows separate.
        for index in range(len(grouped)-1, max(-1, len(grouped)-33), -1):
            previous = grouped[index]
            last = previous['children'][-1] if previous['children'] else previous
            x, y, w, h = last['box']
            if x < u+width and u < x+w:
                break
        else:
            grouped.append(row)
            continue
        ending = previous['name'][-1]
        uppercase = row['name'][0].isupper()
        check_colon = uppercase and ending.isalnum() and not previous['children']
        continuation = row['name'][0].islower() or (ending == ':' and uppercase) or check_colon
        if (not (ending.isalnum() or ending in ',:')
                or not continuation
                or min(previous['confidence'], row['confidence']) < .5
                or len(previous['name'])+1+len(row['name'])+int(check_colon) > 160
                or len(previous['children']) >= 4):
            grouped.append(row)
            continue
        gap = v-y-h
        size = max(h, height)
        aligned = min(abs(x-u), abs(x+w/2-u-width/2)) <= .35*size
        if not aligned or size > 256 or min(h, height) < .65*size or not 1 <= gap <= .75*size:
            grouped.append(row)
            continue
        above, below = owner(boxes, last['box']), owner(boxes, row['box'])
        if above is not below:
            bg = image.getpixel((x, y+h))
            if (check_colon or not glyph_box(image, last, above, bg)
                    or not glyph_box(image, row, below, bg)):
                grouped.append(row)
                continue
        # Glyphs can extend beyond OCR bounds. Allow a few ink columns
        # but require a continuous blank band and reject rules and borders.
        strip = image.crop((min(x, u), y+h, max(x+w, u+width), v))
        if gap == 1:
            # At small sizes a third line can be only a pixel below a
            # descender. A one-pixel rule is also flat, so require most of
            # this gap to match the background on both adjacent scanlines.
            if not previous['children']:
                grouped.append(row)
                continue
            pixels = image.load()
            clear = sum(all(abs(a-b) <= 12 for j in (v-2, v)
                            for a, b in zip(pixels[i, v-1], pixels[i, j]))
                        for i in range(min(x, u), max(x+w, u+width)))
            if clear < .75*strip.width:
                grouped.append(row)
                continue
        elif any(hi-lo > 12 for lo, hi in strip.getextrema()):
            from PIL import ImageChops
            bg = Image.new('RGB', strip.size, strip.getpixel((0, gap//2)))
            diff = ImageChops.difference(strip, bg).convert('L')
            mask = diff.point([0]*13+[255]*243)
            columns, bands = mask.getprojection()
            if sum(columns) > .25*strip.width or bytes((gap+1)//2) not in bytes(bands):
                grouped.append(row)
                continue
        if check_colon:
            # Never attach a title-case label based on spacing alone.
            refined = reread(previous, True)
            if not refined or refined['name'] != previous['name']+':':
                grouped.append(row)
                continue
            previous = refined
        if (row['confidence'] < .95 and row['name'][0].islower()
                and any(word[0].isupper() for word in row['name'].split())):
            refined = reread(row, False)
            if (refined and refined['confidence'] > row['confidence']
                    and len(refined['name']) == len(row['name'])
                    and refined['name'].casefold() == row['name'].casefold()):
                row = refined
        if above is not below:
            absorbed.update(id(n) for n in (above, below) if n)
        left, top, span, _ = previous['box']
        box = [min(left, u), top, max(left+span, u+width)-min(left, u), v+height-top]
        label = region(box, min(.85, previous['confidence'], row['confidence']),
                       previous['name']+' '+row['name'])
        label['children'] = (previous['children'] or [previous])+[row]
        grouped.pop(index)
        grouped.append(label)
    if absorbed:
        boxes[:] = [n for n in boxes if id(n) not in absorbed]
    # Keep the original detector assignment order if no lines were joined.
    return grouped if len(grouped) < len(rows) else rows


def enclosing_panel(gray, row):
    """Find the flat rectangular backplate of a text line from edge runs."""
    x, y, w, h = row
    if x < 4 or y < 4 or x+w+4 >= gray.width or y+h+4 >= gray.height:
        return None
    pixels = gray.load()
    px, py = x-3, y-3
    tone = pixels[px, py]
    left = right = px
    top = bottom = py
    while left and px-left < 2048 and abs(pixels[left-1, py]-tone) <= 4:
        left -= 1
    while right+1 < gray.width and right-px < 2048 and abs(pixels[right+1, py]-tone) <= 4:
        right += 1
    while top and py-top < 512 and abs(pixels[px, top-1]-tone) <= 4:
        top -= 1
    while bottom+1 < gray.height and bottom-py < 512 and abs(pixels[px, bottom+1]-tone) <= 4:
        bottom += 1
    if not (0 < left and 0 < top and x+w < right < gray.width-1 and y+h < bottom < gray.height-1):
        return None
    box = [left, top, right-left+1, bottom-top+1]
    if area(box) <= 12*area(row) and all(abs(pixels[u,v]-tone) <= 4 for u in (left, right)
                                       for v in (top, bottom)):
        return box
    return None


def flat_panels(image, rows):
    """Accept a cheap segmentation only when it explains the entire RGB frame."""
    if not rows or len(rows) > 64 or image.width*image.height > 4000000:
        return None
    # Enclosing panels cannot touch the outside edge. Unequal corner
    # colours already disprove a uniform background.
    corner = image.getpixel((0, 0))
    if any(abs(a-b) > 4 for a,b in zip(corner, image.getpixel((0, image.height-1)))):
        return None
    gray = image.convert('L')
    background = Image.new('RGB', image.size, corner)
    panels = []
    for row in rows:
        box = enclosing_panel(gray, row['box'])
        if not box or any(overlap(box, other) for other in panels):
            return None
        panels.append(box)
        x, y, w, h = box
        background.paste(image.getpixel((x, y)), (x, y, x+w, y+h))
        # Ignore only the glyphs plus their antialiasing fringe. An extra
        # icon, border or unlabeled region requires the full detector.
        a, b, c, d = row['box']
        text = (max(a-2, x), max(b-2, y), min(a+c+2, x+w), min(b+d+2, y+h))
        background.paste(image.crop(text), text)
    from PIL import ImageChops
    if any(hi > 4 for _, hi in ImageChops.difference(image, background).getextrema()):
        return None
    for row, box in zip(rows, panels):
        row.update(box=box, role='button', confidence=min(.5, row['confidence']))
    return rows


def decoration(image, row):
    """Reject short readings on continuous panel edges or segmented chart rings."""
    x, y, w, h = row['box']
    if len(row['name'].replace(' ', '')) > 2:
        return False
    if not 8 <= h <= 256 or w > 2*h:
        return False
    colors = image.crop((x, y, x+w, y+h)).getcolors(3)
    if not colors:
        return False
    if len(colors) <= 2:
        # A narrow letter can itself be a straight line. Require the strokes
        # to continue past both ends of the OCR box, as at a rounded corner.
        if not (0 < x and x+w < image.width and 0 < y and y+h < image.height):
            return False
        pixels = image.load()
        ink = pixels[x, y+h//2]
        # At high DPI the sides and the turn at each corner can both
        # span several physical pixels.
        if row['name'] == '|' and w <= h*.4 and h >= 20 and all(
                pixels[u, v] == ink for u in (x, x+w-1) for v in range(y+2, y+h-2)):
            return all(any(pixels[d, v] == ink
                           for d in range(max(0, u-3), min(image.width, u+4)))
                       for u in (x, x+w-1) for v in (y-1, y+h))
        if (w == 1 or (w > 2 and (2*h, ink) in colors)) and all(
                pixels[u, v] == ink for u in (x, x+w-1) for v in range(y, y+h)):
            return all(any(pixels[u+d, v] == ink for d in (-1, 0, 1))
                       for u in (x, x+w-1) for v in (y-1, y+h))
        return False

    # A segmented ring can be read as one glyph or several partial arcs.
    # Reconstruct its extent from both flat ink colours and require a clear
    # centre with ink around the circumference.
    if h < 32 or w < h//2:
        return False
    from math import cos, sin, tau
    first, second, background = [c for _, c in sorted(colors)]
    difference = [a-b for a, b in zip(first, second)]
    if max(difference) - min(difference) < 24:  # shades of a monochrome glyph
        return False
    margin = max(w, h)
    context = image.crop((max(0, x-margin), max(0, y-margin),
                          min(image.width, x+w+margin), min(image.height, y+h+margin)))
    palette = Image.new('RGB', (3, 1))
    palette.putdata([first, second, background])
    a, b, bg = palette.convert('L').tobytes()
    if len({a, b, bg}) != 3:
        return False
    mask = context.convert('L').point([255 if i in (a, b) else 0 for i in range(256)])
    bounds = mask.getbbox()
    if not bounds:
        return False
    left, top, right, bottom = bounds
    rx, ry = (right-left-1)/2, (bottom-top-1)/2
    if not .9*ry <= rx <= 1.1*ry or rx < 15:
        return False
    cx, cy = left+rx, top+ry

    def samples(radius):
        return [context.getpixel((round(cx+rx*radius*cos(i*tau/16)),
                                  round(cy+ry*radius*sin(i*tau/16)))) for i in range(16)]

    outer = samples(.9)
    a, b = outer.count(first), outer.count(second)
    return min(a, b) >= 2 and a+b >= 14 and samples(.5).count(background) == 16


def bar_graph(image, row):
    # Sparse OCR sometimes groups solid bars into a word. Only discard a
    # weak line if its non-background columns are filled from one baseline
    # in several colours and at least three distinct heights.
    x, y, w, h = row['box']
    if row['confidence'] >= .8 or h < 32 or w*h > 250000:
        return False
    crop = image.crop((x, y, x+w, y+h))
    colors = crop.getcolors(16)
    if not colors or len(colors) < 4:
        return False
    background = max(colors)[1]
    ink, heights, baselines = set(), set(), set()
    pixels = crop.load()
    for i in range(w):
        column = [j for j in range(h) if pixels[i, j] != background]
        if column:
            if column[-1]-column[0]+1 != len(column):
                return False
            color = pixels[i, column[0]]
            if any(pixels[i, j] != color for j in column):
                return False
            ink.add(color)
            heights.add(len(column))
            baselines.add(column[-1])
    return len(ink) >= 3 and len(heights) >= 3 and len(baselines) == 1


def caption_crop(gray, box):
    """Isolate one short caption inside a detector-proposed flat control."""
    x, y, w, h = box
    if not 12 <= h <= 180 or not 1.25*h < w <= min(15*h, 720):
        return None
    pixels = gray.load()
    cx, cy = x+w//2, y+h//2

    def span(u, v, dx, dy, limit):
        # Measure in both directions until the first edge or colour change.
        tone = pixels[u, v]
        def extent(step):
            for i in range(1, limit+1):
                a, b = u+i*step*dx, v+i*step*dy
                if not (0 <= a < gray.width and 0 <= b < gray.height) or abs(pixels[a, b]-tone) > 4:
                    return i-1
            return limit
        before = extent(-1)
        return before+1+extent(1), -before, tone

    # Thin controls often have detector boxes several pixels too tall. Probe
    # the margins on both sides of the text, then just inside the top/bottom.
    height, dy, tone = max(span(cx+i*w//20, cy, 0, 1, h) for i in (-6, -5, -4, 4, 5, 6))
    if not max(8, .3*h) <= height <= 1.2*h:
        return None
    top = cy+dy
    width, dx, bg = max(span(cx, top+i*(height-1)//8, 1, 0, w) for i in (1, 7))
    if not .62*w <= width <= 1.2*w or abs(bg-tone) > 4:
        return None
    left = cx+dx
    # Normalize both polarities, drop the rounded border and give Tesseract
    # a white margin around the glyphs. Keep coordinates in original pixels.
    crop = gray.crop((left+2, top+1, left+width-2, top+height-1))
    ink = crop.point([max(0, abs(v-bg)-8) for v in range(256)])
    rect = ink.point(lambda v: 255 if v > 36 else 0).getbbox()
    if not rect or ink.getextrema()[1] < 48:
        return None
    u, v, r, b = rect
    if r-u < 5 or b-v < 5 or r-u > (b-v)*20:
        return None
    from PIL import ImageOps
    text = ImageOps.invert(ImageOps.autocontrast(ink.crop(rect)))
    factor = max(1, min(4, 24/text.height))
    if factor > 1:
        text = text.resize((round(text.width*factor), round(text.height*factor)), Image.Resampling.BICUBIC)
    return [left, top, width, height], ImageOps.expand(text, 10, fill=255)


class Engine:
    def __init__(self, loading=None):
        if loading:
            self.pending_ocr, self.pending, self.pool = loading
            self.ocr = None
        else:
            self.pending_ocr = self.pending = self.pool = None
            self.ocr = ocr()
        self.session = self.method = None
        self.last_frame = None

    def detect(self, image, adaptive=False):
        if self.session is None:
            self.session = self.pending.result() if self.pending else detector()
            self.pending = None
        if not self.session:
            return []
        width, height = image.size
        # Bound large live detector tensors separately from OCR. Static
        # images and small surfaces retain the full 640-pixel model input.
        edge = getattr(self.session, 'live_edge', 640) if adaptive and max(image.size) >= 1024 else 640
        scale = edge/max(image.size)
        w, h = [max(1, round(v*scale)) for v in image.size]
        cw, ch = [max(160, (v+31)//32*32) for v in (w, h)]
        left, top = (cw-w)//2, (ch-h)//2
        luma = sum(image.resize((48, 48)).convert('L').tobytes())/(48*48)
        gamma = .6 + .4*max(0, min(1, (luma-70)/30))
        resized = image.resize((w, h), Image.Resampling.BILINEAR)
        if hasattr(self.session, 'predict'):
            predictions = self.session.predict(resized, cw, ch, gamma)
        else:
            import numpy as np
            pixels = np.asarray(resized, dtype=np.float32)/255
            canvas = np.full((ch, cw, 3), 114/255, np.float32)
            canvas[top:top+h, left:left+w] = pixels if gamma == 1 else pixels**gamma
            logits, boxes = self.session.run(['logits', 'pred_boxes'],
                                              {'pixel_values': canvas.transpose(2, 0, 1)[None]})
            scores = 1/(1+np.exp(-np.clip(logits[0, :, 0], -50, 50)))
            predictions = ((float(scores[i]), boxes[0, i]) for i in scores.argsort()[::-1] if scores[i] >= .45)
        found = []
        for score, bounds in predictions:
            x, y, bw, bh = map(float, bounds)
            x0, y0 = max(0, round(((x-bw/2)*cw-left)/scale)), max(0, round(((y-bh/2)*ch-top)/scale))
            x1, y1 = min(width, round(((x+bw/2)*cw-left)/scale)), min(height, round(((y+bh/2)*ch-top)/scale))
            box = [x0, y0, x1-x0, y1-y0]
            if min(box[2:]) > 1 and not any(overlap(box, b['box']) > .8*max(area(box), area(b['box'])) for b in found):
                found.append(region(box, score))
        return sorted(found, key=lambda b: area(b['box']))

    def text(self, image):
        # Pass the raster directly. Pillow's encoded file path is unnecessary
        # for an in-memory screenshot.
        gray = image.convert('L')
        buf = gray.tobytes()
        if hasattr(self.ocr, 'read_lines'):
            return self.ocr.read_lines(buf, gray.width, gray.height, region)
        import tesserocr as tess
        self.ocr.SetImageBytes(buf, gray.width, gray.height, 1, gray.width)
        self.ocr.Recognize()
        it = self.ocr.GetIterator()
        rows = []
        level = tess.RIL.TEXTLINE
        while it and not it.Empty(tess.RIL.WORD):
            line = it.GetUTF8Text(level).strip()
            score = it.Confidence(level)/100
            x, y, r, b = it.BoundingBox(level)
            if line and score >= .3 and r > x and b > y:
                rows.append(region([x, y, r-x, b-y], score, line))
            if len(rows) > 4096:
                raise RuntimeError('TREE_LIMIT')
            if not it.Next(level):
                break
        self.ocr.Clear()
        return rows

    def split_toolbar(self, image, boxes, rows):
        """Confirm a fused line against the interiors of distinct controls."""
        from PIL import ImageOps

        def caption(text):
            # Ignore stray border marks, but keep decimal points, operators
            # and other punctuation that can change a control's meaning.
            return ''.join(text.casefold().split()).strip('[]‘’|').replace('|', '')

        candidates = []
        panels = sorted(n['box'] for n in boxes[:64])
        for i, row in enumerate(rows):
            border = '|' in row['name']
            if not (border or row['confidence'] < .75) or not any(c.isalnum() for c in row['name']):
                continue
            x, y, w, h = row['box']
            controls = [(u, v, a, b) for u, v, a, b in panels
                        if 12 <= b <= 180 and 1.35*b <= a <= 720
                        and v <= y+h/2 < v+b and h <= 1.2*b
                        and (x <= u+a/2 < x+w if border else u <= x+w/2 < u+a)]
            if not controls or (not border and len(controls) != 1):
                continue
            if any(a[0]+a[2] > b[0]+.1*b[2] for a, b in zip(controls, controls[1:])):
                continue
            candidates.append((i, controls))
        if not any(len(c) > 1 for _, c in candidates):
            return rows
        budget = 12
        mode = self.ocr.GetPageSegMode()
        self.ocr.SetPageSegMode(7)
        try:
            # Working backwards keeps the original row indices valid.
            for i, controls in reversed(candidates):
                if len(controls) > budget:
                    continue
                parts = []
                for x, y, w, h in controls:
                    pad = round(h*.16)
                    crop = image.crop((x+pad, y+pad, x+w-pad, y+h-pad)).convert('L')
                    if crop.getpixel((0, 0)) < 128:
                        crop = ImageOps.invert(crop)
                    budget -= 1
                    lines = self.text(ImageOps.expand(crop, 8, fill=crop.getpixel((0, 0))))
                    if (len(lines) != 1 or lines[0]['confidence'] < .8
                            or not any(c.isalnum() for c in lines[0]['name'])):
                        break
                    line = lines[0]
                    line['box'][0] += x+pad-8
                    line['box'][1] += y+pad-8
                    parts.append(line)
                else:
                    # Never discard words or substitute unrelated nearby text.
                    original = rows[i]['name']
                    # A bottom edge can look like a standalone underscore.
                    # Require a closing border and a blank margin beyond the
                    # reread glyphs, including the area below their baseline.
                    if (len(parts) == 1 and original.endswith('|') and original.rstrip('| ').endswith(' _')
                            and rows[i]['confidence'] < .75 and parts[0]['confidence'] >= .9
                            and not parts[0]['name'].endswith('_')):
                        left, _, width, _ = parts[0]['box']
                        right = x+w-pad
                        if right-left-width >= h/3:
                            margin = image.crop((left+width, y+pad, right, y+h-1)).convert('L')
                            low, high = margin.getextrema()
                            if high-low <= 20:
                                original = original.rstrip('| ')[:-2]
                    # Some sparse reads turn each leading border into a
                    # standalone "!". Require the entire repeated pattern,
                    # including the closing bar, before ignoring those marks.
                    bordered = ' '.join('! '+p['name'] for p in parts)+' |'
                    if (''.join(caption(p['name']) for p in parts) == caption(original)
                            or (len(parts) >= 2 and original.casefold().split() == bordered.casefold().split())):
                        rows[i:i+1] = parts
        finally:
            self.ocr.SetPageSegMode(mode)
        return rows

    def recover_captions(self, gray, boxes, rows, nodes):
        # Only replace a weak, merged page line if separate, higher-confidence
        # captions confirm at least two controls inside it.
        merged = {}
        panels = []
        previous = self.ocr.GetPageSegMode()
        self.ocr.SetPageSegMode(7)  # PSM_SINGLE_LINE in both Tesseract bindings
        try:
            for node in boxes[:64]:
                if 'name' in node or node['children']:
                    continue
                candidate = caption_crop(gray, node['box'])
                if candidate is None:
                    continue
                panel, crop = candidate
                if any(overlap(panel, other) >= .5*min(area(panel), area(other)) for other in panels):
                    continue
                conflicts = [r for r in rows if overlap(panel, r['box']) >= .5*min(area(panel), area(r['box']))]
                if conflicts:
                    if len(conflicts) != 1:
                        continue
                    row = conflicts[0]
                    if (row['confidence'] >= .5 or row['box'][2] < 2*panel[2]
                            or row['role'] != 'text' or row not in nodes):
                        continue
                lines = self.text(crop)
                if len(lines) != 1 or lines[0]['confidence'] < .6:
                    continue
                line = lines[0]
                if sum(c.isalnum() for c in line['name']) < 2:
                    continue
                panels.append(panel)
                key = id(conflicts[0]) if conflicts else None
                merged.setdefault(key, []).append((node, panel, line))
        finally:
            self.ocr.SetPageSegMode(previous)
        for key, captions in merged.items():
            if key is not None:
                if len(captions) < 2:
                    continue
                nodes[:] = [n for n in nodes if id(n) != key]
            for node, panel, line in captions:
                node.update(box=panel, name=line['name'], role='button', sources=['vision', 'ocr'],
                            confidence=min(node['confidence'], line['confidence']))
                node['inferred'].append('name')

    def inspect(self, image, *, adaptive=False, scale=1, cache=True):
        if not adaptive or not cache:
            return self.infer(image, adaptive, scale)
        # Always capture again. Only reuse model output for the exact same
        # raster and scale in this worker. Do not retain the source image.
        start = time.perf_counter()
        key = (image.size, image.mode, scale, hashlib.sha256(image.tobytes()).digest())
        if self.last_frame and self.last_frame[0] == key:
            _, self.method, saved = self.last_frame
            nodes = deepcopy(saved)
            return nodes, dict(frameReuse=(time.perf_counter()-start)*1000)
        checked = time.perf_counter()
        nodes, metrics = self.infer(image, adaptive, scale)
        # Normalization attaches IDs and removes local fields, so the cached
        # detections must never share mutable state with a snapshot.
        self.last_frame = key, self.method, deepcopy(nodes)
        metrics['frameCheck'] = (checked-start)*1000
        return nodes, metrics

    def infer(self, image, adaptive, scale):
        start = time.perf_counter()

        def timed_detect():
            began = time.perf_counter()
            boxes = self.detect(image, adaptive)
            return boxes, (time.perf_counter()-began)*1000

        future = None
        if adaptive and image.resize((48, 32), Image.Resampling.NEAREST).getcolors(8) is None:
            # This is a scheduling hint only. Flat segmentation must still
            # account for every pixel, independent of this sample.
            # Reuse the loader pool. Whichever model finishes first frees a
            # thread, so a ready detector never waits for OCR initialization.
            if self.pool is None:
                from concurrent.futures import ThreadPoolExecutor
                self.pool = ThreadPoolExecutor(max_workers=1)
            future = self.pool.submit(timed_detect)
        # Work in logical pixels for high-density screens. Keep the detector
        # input and all reported rectangles in the original pixel space.
        raster = image
        if adaptive and 1 < scale <= 4:
            raster = image.resize(tuple(max(1, round(v/scale)) for v in image.size),
                                  Image.Resampling.BILINEAR)
        if self.pending_ocr is not None:
            self.ocr = self.pending_ocr.result()
            self.pending_ocr = None
        rows = self.text(raster)
        if not rows:
            rows = self.text(raster.convert('L').point(lambda v: v if v < 190 else 255))
        if adaptive:
            # Borders can lower a whole line's score. Retain such readings
            # only as hints for corroboration inside a detected toolbar.
            rows = [row for row in rows if (row['confidence'] >= .5 or '|' in row['name'])
                    and not bar_graph(raster, row)]
        rows = [row for row in rows if not decoration(raster, row)]
        if raster is not image:
            for row in rows:
                x, y, w, h = row['box']
                sx, sy = image.width/raster.width, image.height/raster.height
                row['box'] = [round(x*sx), round(y*sy), round((x+w)*sx)-round(x*sx),
                              round((y+h)*sy)-round(y*sy)]
        read = time.perf_counter()
        simple = flat_panels(image, [r for r in rows if r['confidence'] >= .5]) if adaptive else None
        if future:
            # Join before returning even if the segmentation was sufficient.
            boxes, detection = future.result()
        if simple:
            self.method = 'flat_panels'
            return simple, dict(detection=0, ocr=(read-start)*1000,
                                grouping=(time.perf_counter()-read)*1000)
        if not future:
            boxes, detection = timed_detect()
        self.method = 'onnx' if self.session else 'geometry_only'
        detected = time.perf_counter()
        nodes = []
        gray = None
        retries = 0
        recovery = 0

        def reread(line, punctuation):
            # A sparse page pass can truncate trailing punctuation or confuse
            # case. Retry only short, ambiguous wrapped lines within a cap.
            nonlocal retries, recovery
            x, y, w, h = line['box']
            right = x+w+round(h/2)
            if (retries >= 4 or not 8 <= h <= 96 or w > 50*h or x < 2 or y < 1
                    or right > image.width or y+h >= image.height):
                return None
            crop = image.crop((x-2, y-1, right, y+h+1)).convert('L')
            bg = crop.getpixel((0, 0))
            if punctuation:
                margin = crop.crop((w+3, 1, crop.width, h+1))
                ink = margin.point(lambda v: 255 if abs(v-bg) >= 30 else 0).getbbox()
                if not ink:
                    return None
                w += 1+ink[2]
            from PIL import ImageOps
            began = time.perf_counter()
            retries += 1
            if bg < 128:
                crop = ImageOps.invert(crop)
                bg = 255-bg
            crop = crop.resize((round(crop.width*22/crop.height), 22), Image.Resampling.BILINEAR)
            mode = self.ocr.GetPageSegMode()
            self.ocr.SetPageSegMode(7)
            try:
                lines = self.text(ImageOps.expand(crop, 10, fill=bg))
            finally:
                self.ocr.SetPageSegMode(mode)
                recovery += time.perf_counter()-began
            if len(lines) == 1 and lines[0]['confidence'] >= .9:
                return region([x, y, w, h], lines[0]['confidence'], lines[0]['name'])

        if len(boxes) >= 2 and any('|' in row['name'] for row in rows):
            began = time.perf_counter()
            rows = self.split_toolbar(image, boxes, rows)
            recovery += time.perf_counter()-began
        if adaptive:
            # Only corroborated crops can replace a weak page reading.
            rows = [row for row in rows if row['confidence'] >= .5]
        rows = group_lines(image, rows, boxes, reread)
        for row in rows:
            b = row['box']
            container = owner(boxes, b)
            if container and 'name' not in container and area(container['box']) <= 12*area(b):
                container.update(name=row['name'], role='button', sources=['vision', 'ocr'],
                                 confidence=min(container['confidence'], row['confidence']))
                container['inferred'].append('name')
                container['children'].extend(row['children'])
            elif container:
                container['children'].append(row)
            else:
                if gray is None:
                    gray = image.convert('L')
                panel = enclosing_panel(gray, b)
                if panel:
                    row.update(box=panel, role='button', confidence=min(.5, row['confidence']))
                nodes.append(row)
        if len(boxes) >= 4 and len(rows)*2 < len(boxes):
            began = time.perf_counter()
            self.recover_captions(gray if gray is not None else image.convert('L'), boxes, rows, nodes)
            recovery += time.perf_counter()-began
            boxes.sort(key=lambda n: area(n['box']))
        for i, n in enumerate(boxes):
            b = n['box']
            parent = next((p for p in boxes[i+1:] if area(p['box']) > 1.3*area(b)
                           and overlap(p['box'], b) >= .95*area(b)), None)
            (parent['children'] if parent else nodes).append(n)
        # Reading order by horizontal band, then by left edge.
        nodes.sort(key=lambda n: (n['box'][1]//12, n['box'][0]))
        return nodes, dict(detection=detection, ocr=(read-start+recovery)*1000,
                           grouping=(time.perf_counter()-detected-recovery)*1000)
