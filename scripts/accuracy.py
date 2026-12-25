"""Measure live detector and OCR accuracy on local, independently drawn controls.

Run python scripts/accuracy.py >accuracy.json. Optional --bridge accepts a
trusted detector.so from the matching release build. No display is required.
"""
import argparse
from collections import Counter
from importlib.metadata import version
from importlib.util import find_spec
import json
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont
import tesserocr

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'platform'))
import model_loader
import native_detector
import vision


# Each row defines columns, rows, control width and height, text size and gap.
LAYOUTS = {
    'regular': (4, 3, 208, 56, 23, 48),
    'small': (8, 4, 82, 26, 13, 43),
    'dense': (8, 5, 125, 36, 17, 8),
}
WORDS = 'Mute Reset Back Open Zoom Undo Redo Next Load Stop Play Copy Paste Edit Print Send'.split()
FONT = {'darwin': '/System/Library/Fonts/Supplemental/Arial.ttf',
        'win32': 'C:/Windows/Fonts/arial.ttf'}.get(
            sys.platform, '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf')


def scenes():
    for dark in (False, True):
        theme = 'dark' if dark else 'light'
        background, panel, ink, rim = (
            ('#181920', '#353747', '#f1f6ff', '#9196aa') if dark else
            ('#f4f6fa', '#ffffff', '#182541', '#7888a5'))
        for layout in (*LAYOUTS, 'mixed', 'decoys'):
            width, height = (1920, 1080) if layout == 'mixed' else (1280, 720)
            image = Image.new('RGB', (width, height), background)
            draw = ImageDraw.Draw(image)
            # Static decoration is intentionally present even in the negative
            # scenes. It is never a control and contributes no expected text.
            draw.rectangle((0, 0, width-1, 13), fill='#4074be')
            draw.line((32, height-166, width-32, height-166), fill=rim, width=2)
            for i, bar in enumerate((63, 24, 47, 58, 31, 76, 13, 53)):
                draw.rectangle((46+i*28, height-40-bar, 63+i*28, height-41),
                               fill=('#327abc', '#35969a', '#dd9154')[i%3])
            arc = (width-248, height-142, width-140, height-34)
            draw.arc(arc, 0, 247, fill='#4c80ae', width=13)
            draw.arc(arc, 252, 352, fill='#59a894', width=13)
            truth = []
            fonts = {}

            def button(x, y, w, h, size):
                if size not in fonts:
                    fonts[size] = ImageFont.truetype(FONT, size)
                label = WORDS[len(truth)%len(WORDS)]  # repeated captions require location
                draw.rounded_rectangle((x, y, x+w-1, y+h-1), radius=5,
                                       fill=panel, outline=rim, width=1)
                draw.text((x+w//2, y+h//2), label, fill=ink, font=fonts[size], anchor='mm')
                truth.append(((x, y, w, h), label))

            if layout == 'mixed':
                sizes = [(52, 18, 11), (84, 28, 14), (130, 38, 18), (222, 56, 23)]
                for row, centre in enumerate((64, 146, 503, 766)):
                    x = (20, 121, 262, 93)[row]
                    for col in range(12):
                        w, h, size = sizes[(row+col)%len(sizes)]
                        button(x, centre-h//2, w, h, size)
                        x += w+15
            elif layout in LAYOUTS:
                cols, rows, w, h, size, gap = LAYOUTS[layout]
                x0 = (width-cols*w-(cols-1)*gap)//2
                y0 = (height-166-rows*h-(rows-1)*gap)//2
                for i in range(rows*cols):
                    button(x0+(i%cols)*(w+gap), y0+(i//cols)*(h+gap), w, h, size)
            yield f'{theme}_{layout}', image, truth


def iou(a, b):
    x, y, w, h = a
    u, v, s, t = b
    intersection = max(0, min(x+w, u+s)-max(x, u))*max(0, min(y+h, v+t)-max(y, v))
    return intersection/(w*h+s*t-intersection)


def matches(truth, predictions, metric):
    """Maximum cardinality matching. A duplicate is an extra prediction."""
    links = []
    for expected, name in truth:
        x, y, w, h = expected
        candidates = []
        for j, (box, label) in enumerate(predictions):
            if metric != 'detector' and name != label:
                continue
            score = iou(expected, box)
            if metric == 'ocr':
                u, v, s, t = box
                if not (x <= u+s/2 < x+w and y <= v+t/2 < y+h):
                    continue
            elif score < .5:
                continue
            candidates.append((score, j))
        links.append(sorted(candidates, reverse=True))
    assigned = {}

    def assign(i, visited):
        for _, j in links[i]:
            if j in visited:
                continue
            visited.add(j)
            if j not in assigned or assign(assigned[j], visited):
                assigned[j] = i
                return True
        return False

    hits = sum(assign(i, set()) for i in range(len(truth)))
    return Counter(tp=hits, fp=len(predictions)-hits, fn=len(truth)-hits)


def summary(counts):
    tp, fp, fn = counts['tp'], counts['fp'], counts['fn']
    return dict(tp=tp, fp=fp, fn=fn,
                precision=round(tp/(tp+fp), 5) if tp+fp else None,
                recall=round(tp/(tp+fn), 5) if tp+fn else None)


class InputProbe:
    """Check the actual tensor dimensions in either production CPU path."""
    def __init__(self, session, edge):
        self.session = session
        self.live_edge = edge
        if hasattr(session, 'predict'):
            self.predict = self.native

    def native(self, image, cw, ch, gamma):
        self.tensor = (cw, ch)
        return self.session.predict(image, cw, ch, gamma)

    def run(self, outputs, inputs):
        self.tensor = inputs['pixel_values'].shape[:1:-1]
        return self.session.run(outputs, inputs)


class Measurement(vision.Engine):
    def detect(self, image, adaptive=False):
        boxes = super().detect(image, adaptive)
        # Preserve detector boxes before optional OCR expansion or grouping.
        self.boxes = [(tuple(n['box']), None) for n in boxes]
        return boxes


def walk(nodes):
    for node in nodes:
        yield node
        yield from walk(node['children'])


def evaluate(session, edge):
    engine = Measurement()
    engine.session = probe = InputProbe(session, edge)
    totals = {name: Counter() for name in ('detector', 'ocr', 'button')}
    results = {}
    for name, image, truth in scenes():
        probe.tensor = None
        nodes, _ = engine.inspect(image, adaptive=True, cache=False)
        assert engine.method == 'onnx' and probe.tensor and max(probe.tensor) == edge
        labels = [n for n in walk(nodes) if 'ocr' in n['sources']]
        outputs = {'detector': engine.boxes,
                   'ocr': [(n['box'], n['name']) for n in labels],
                   'button': [(n['box'], n['name']) for n in labels if n['role'] == 'button']}
        row = dict(controls=len(truth), imageWH=image.size, tensorWH=probe.tensor)
        for metric, predictions in outputs.items():
            counts = matches(truth, predictions, metric)
            totals[metric].update(counts)
            row[metric] = summary(counts)
        results[name] = row
    return dict(scenes=results, aggregate={k: summary(v) for k,v in totals.items()})


def static_mixed(session):
    # Image inspection retains lower-confidence page lines. Check that one
    # merged line cannot hide a whole row of independently detected controls.
    engine = vision.Engine()
    engine.session = session
    mode = engine.ocr.GetPageSegMode()
    results = {}
    for name, image, truth in scenes():
        if not name.endswith('_mixed'):
            continue
        nodes, _ = engine.inspect(image, cache=False)
        assert engine.ocr.GetPageSegMode() == mode
        labels = [(n['box'], n['name']) for n in walk(nodes) if 'ocr' in n['sources']]
        results[name] = summary(matches(truth, labels, 'ocr'))
    return results


def multiline(session):
    """Two wrapped labels and two independent labels separated by a rule."""
    engine = vision.Engine()
    engine.session = session
    results = {}
    for scale in (1, 2):
        image = Image.new('RGB', (480*scale, 320*scale), '#f4f6fa')
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(FONT, 20*scale)
        for y, first, second in ((30, 'Render', 'preview'), (123, 'Export', 'selection'),
                                 (216, 'Project', 'settings')):
            for top, text in ((y, first), (y+23, second)):
                draw.text((50*scale, top*scale), text, font=font, fill='#182541', anchor='lt')
        draw.line((30*scale, 143*scale, 200*scale, 143*scale), fill='#7888a5', width=scale)
        tree, _ = engine.inspect(image, cache=False)
        labels = [n for n in walk(tree) if 'ocr' in n['sources']]
        names = Counter(n['name'] for n in labels)
        groups = [n['name'] for n in labels
                  if n['name'] == ' '.join(c.get('name', '') for c in n['children'])]
        results[scale] = dict(matched=sum(groups.count(s) == 1 for s in ('Render preview', 'Project settings')),
                              acrossRule=names['Export selection'],
                              separate=sum(names[s] == 1 for s in ('Export', 'selection')))
    return results


def columns(session):
    """Interleaved columns, punctuation, a rule and independent menu actions."""
    engine = vision.Engine()
    engine.session = session
    mode = engine.ocr.GetPageSegMode()
    captions = [(50, 30, ('Select an', 'output file', 'to continue.')),
                (415, 30, ('Save the', 'current project', 'before closing')),
                (50, 148, ('Destination:', 'Project Files')),
                (415, 148, ('When ready,', 'press start.'))]
    independent = [(50, 255, ('Export', 'selection')), (415, 255, ('Copy', 'Paste'))]
    results = {}
    for theme, paper, ink in [('light', '#f4f6fa', '#182541'), ('dark', '#181920', '#f1f6ff')]:
        for scale in (1, 2):
            image = Image.new('RGB', (780*scale, 360*scale), paper)
            draw = ImageDraw.Draw(image)
            font = ImageFont.truetype(FONT, 20*scale)
            for x, y, lines in captions+independent:
                for i, line in enumerate(lines):
                    draw.text((x*scale, (y+23*i)*scale), line, font=font, fill=ink, anchor='lt')
            draw.line((30*scale, 275*scale, 250*scale, 275*scale), fill='#7888a5', width=scale)
            tree, _ = engine.inspect(image, cache=False)
            assert engine.ocr.GetPageSegMode() == mode
            labels = [n for n in walk(tree) if 'ocr' in n['sources']]
            names = Counter(n['name'] for n in labels)
            # Verify the parent and the original lines in their respective
            # locations. A right caption assigned to the left column fails.
            def located(node, x, y, lines):
                children = node['children']
                if len(children) != len(lines):
                    return False
                for i, child in enumerate(children):
                    u, v, w, h = child['box']
                    if ('ocr' not in child['sources'] or not x <= (u+w/2)/scale < x+300
                            or not y+23*i <= (v+h/2)/scale < y+23*(i+1)):
                        return False
                return node['name'] == ' '.join(c['name'] for c in children)

            # Distinguish a correctly assembled block from an exact reading.
            # A dropped colon or changed capital still counts as an OCR miss.
            grouped = []
            hits = []
            for x, y, lines in captions:
                candidates = [n for n in labels if located(n, x, y, lines)]
                grouped.append(len(candidates) == 1)
                hits.append(len(candidates) == 1 and
                            tuple(c['name'] for c in candidates[0]['children']) == lines)
            actions = {s for _, _, pair in independent for s in pair}
            separate = sum(names[s] == 1 for s in actions)
            joined = sum(any(c.get('name') in actions for c in n['children']) for n in labels)
            results[f'{theme}_{scale}x'] = dict(matched=sum(hits), expected=len(captions),
                                                threeLine=sum(hits[:2]), punctuation=sum(hits[2:]),
                                                grouped=sum(grouped), punctuationGroups=sum(grouped[2:]),
                                                separate=separate, falseJoins=joined)
    return results


def toolbar_scene(dark, scale, blank):
    """Stacked gradient toolbars with varying type sizes and repeated actions."""
    palette = (('#191c24', 61, '#f9faff', '#8791a3') if dark else
               ('#e6eaf1', 239, '#18314f', '#77859a'))
    bg, shade, ink, edge = palette
    image = Image.new('RGB', (1024*scale, 480*scale), bg)
    draw = ImageDraw.Draw(image)
    truth = []
    bands = [(59, 35, 17, ('Open file', 'Save as', 'Close', 'Reset', 'Import', 'Export', 'Share')),
             (100, 30, 14, ('Cut', 'Copy', 'Paste', 'Delete', 'Undo', 'Redo', 'Reset')),
             (136, 40, 19, ('Show grid', 'Snap', 'Align', 'Zoom in', 'Zoom out', 'Preview', 'Fit page'))]
    for top, height, size, labels in bands:
        font = ImageFont.truetype(FONT, size*scale)
        y, w, h = top*scale, 128*scale, height*scale
        for k, label in enumerate(labels):
            x = (46+134*k)*scale
            draw.rounded_rectangle((x, y, x+w-1, y+h-1), radius=4*scale, outline=edge, width=scale)
            for dy in range(1, h-1):
                tone = shade+10-round(20*dy/h)
                pad = max(scale, 4*scale-min(dy, h-1-dy))
                draw.line((x+pad, y+dy, x+w-1-pad, y+dy), fill=(tone-3, tone, tone+6))
            if not blank:
                draw.text((x+w//2, y+h//2), label, font=font, fill=ink, anchor='mm')
                truth.append(((x, y, w, h), label))
    return image, truth


def toolbars(session):
    engine = vision.Engine()
    engine.session = InputProbe(session, 640)
    mode = engine.ocr.GetPageSegMode()
    totals = Counter()
    results = {}
    for theme in ('light', 'dark'):
        for scale in (1, 2):
            for blank in (False, True):
                image, truth = toolbar_scene(theme == 'dark', scale, blank)
                tree, _ = engine.inspect(image, adaptive=True, cache=False)
                assert engine.ocr.GetPageSegMode() == mode
                labels = [(n['box'], n['name']) for n in walk(tree) if 'ocr' in n['sources']]
                counts = matches(truth, labels, 'ocr')
                totals.update(counts)
                key = f'{theme}_{scale}x' + ('_blank' if blank else '')
                results[key] = summary(counts)
    return dict(aggregate=summary(totals), scenes=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bridge', type=Path, help='trusted release detector.so on macOS or Linux')
    args = parser.parse_args()
    if args.bridge:
        base = Path(find_spec('onnxruntime').origin).parent/'capi'
        filename = 'libonnxruntime.1.32.0.dylib' if sys.platform == 'darwin' else 'libonnxruntime.so.1.32.0'
        model = model_loader.verified('nano.onnx', model_loader.NANO)
        session = native_detector.Detector((args.bridge.resolve(), base/filename), model)
    else:
        session = model_loader.detector()
    if session is None:
        raise SystemExit('Aether v6 Nano is required')
    report = dict(platform=sys.platform, font=Path(FONT).name,
                  runtime=version('onnxruntime'), tesseract=tesserocr.tesseract_version().splitlines()[0],
                  backend='native' if hasattr(session, 'predict') else 'python',
                  detector='IoU >= 0.5', ocr='exact caption and predicted centre inside control',
                  button='inferred button with exact caption and IoU >= 0.5',
                  staticMixedOCR=static_mixed(session),
                  multilineOCR=multiline(session),
                  columnOCR=columns(session),
                  toolbarOCR=toolbars(session),
                  results={edge: evaluate(session, edge) for edge in (512, 640)})
    print(json.dumps(report, indent=2))
    for scene, score in report['toolbarOCR']['scenes'].items():
        if scene.endswith('_blank'):
            assert score['fp'] == 0, (scene, score)
        else:
            assert score['recall'] >= .9 and score['precision'] >= .9, (scene, score)
    for scale, score in report['multilineOCR'].items():
        assert score['matched'] == 2 and score['separate'] == 2 and not score['acrossRule'], (scale, score)
    # Allow one font-dependent miss across both scales and both themes.
    columns_report = report['columnOCR']
    assert sum(s['expected']-s['matched'] for s in columns_report.values()) <= 1, columns_report
    for scene, score in columns_report.items():
        assert score['threeLine'] and score['punctuationGroups'], (scene, score)
        assert score['separate'] == 4 and not score['falseJoins'], (scene, score)
    for theme, score in report['staticMixedOCR'].items():
        assert score['recall'] >= 2/3 and score['precision'] >= .8, (theme, score)
    for result in report['results'].values():
        # Borders on populated panels were a bigger source of spurious text
        # than the empty scenes. Guard both while retaining localized recall.
        ocr = result['aggregate']['ocr']
        assert ocr['precision'] >= .85 and ocr['recall'] >= .85, ocr
        regular = result['scenes']['light_regular']
        assert regular['detector']['tp'] and regular['button']['tp']
        assert regular['ocr']['tp'] >= regular['controls']*2/3
        # Previously the full-page pass recovered no mixed-size captions.
        # Check both polarities separately so one cannot hide a regression.
        for theme in ('light', 'dark'):
            decoys = result['scenes'][theme+'_decoys']['ocr']
            assert decoys['fp'] == 0, (theme, decoys)
            mixed = result['scenes'][theme+'_mixed']
            for metric in ('ocr', 'button'):
                score = mixed[metric]
                assert score['tp'] >= mixed['controls']*2/3, (theme, metric, score)
                assert score['precision'] >= .8, (theme, metric, score)


if __name__ == '__main__':
    main()
