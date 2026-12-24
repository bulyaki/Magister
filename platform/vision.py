"""Local CPU inference. No implicit downloads or remote inference."""
from copy import deepcopy
import hashlib
import time
from pathlib import Path
import tesserocr as tess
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


def region(box, score, name=None):
    node = dict(role='region', box=list(box), sources=['vision'], confidence=round(score, 3),
                inferred=['box', 'role', 'parent'], children=[])
    if name:
        node.update(name=name, role='text')
        node['sources'].append('ocr')
        node['inferred'].append('name')
    return node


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
            # Sparse OCR can misread bars and icon strokes as short words.
            # Avoid promoting low-confidence lines to live controls.
            rows = [row for row in rows if row['confidence'] >= .5 and not bar_graph(raster, row)]
        if raster is not image:
            for row in rows:
                x, y, w, h = row['box']
                sx, sy = image.width/raster.width, image.height/raster.height
                row['box'] = [round(x*sx), round(y*sy), round((x+w)*sx)-round(x*sx),
                              round((y+h)*sy)-round(y*sy)]
        read = time.perf_counter()
        simple = flat_panels(image, rows) if adaptive else None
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
        for row in rows:
            b = row['box']
            container = next((n for n in boxes if overlap(n['box'], b) >= .8*area(b)), None)
            if container and 'name' not in container and area(container['box']) <= 12*area(b):
                container.update(name=row['name'], role='button', sources=['vision', 'ocr'],
                                 confidence=min(container['confidence'], row['confidence']))
                container['inferred'].append('name')
            elif container:
                container['children'].append(row)
            else:
                if gray is None:
                    gray = image.convert('L')
                panel = enclosing_panel(gray, b)
                if panel:
                    row.update(box=panel, role='button', confidence=min(.5, row['confidence']))
                nodes.append(row)
        for i, n in enumerate(boxes):
            b = n['box']
            parent = next((p for p in boxes[i+1:] if area(p['box']) > 1.3*area(b)
                           and overlap(p['box'], b) >= .95*area(b)), None)
            (parent['children'] if parent else nodes).append(n)
        # Reading order by horizontal band, then by left edge.
        nodes.sort(key=lambda n: (n['box'][1]//12, n['box'][0]))
        return nodes, dict(detection=detection, ocr=(read-start)*1000,
                           grouping=(time.perf_counter()-detected)*1000)
