"""A provider-owned baseline, keyed only by unambiguous native identities."""


def clone(node):
    # Keep native handles intact. The wire normalizer mutates node dictionaries.
    return dict(node, children=[clone(c) for c in node['children']])


class Branches:
    def __init__(self):
        self.paths = {}
        self.roots = []
        self.reused = self.count = 0
        self.sizes = {}

    def install(self, roots, valid):
        self.paths.clear()
        self.sizes.clear()
        self.roots = []
        if not valid:
            return roots

        def index(node, path):
            key = node['identity']
            if key is not None:
                self.paths[key] = None if key in self.paths else path
            size = 1
            for i, child in enumerate(node['children']):
                size += index(child, path+(i,))
            self.sizes[path] = size
            return size

        self.count = sum(index(root, (i,)) for i, root in enumerate(roots))
        self.roots = roots
        return [clone(n) for n in roots]

    def refresh(self, dirty, read):
        """Replace disjoint branches, or discard the attempt on any uncertainty."""
        self.reused = 0
        paths = [self.paths.get(key) for key in dirty]
        if not paths or any(not p or len(p) < 2 for p in paths):
            return None
        branches = set(paths)
        pending = [p for p in branches if not any(p[:n] in branches for n in range(2, len(p)))]
        # Copy the ancestry of edited branches only. Keep the committed
        # baseline intact if a later branch fails its identity check.
        roots = list(self.roots)
        for path in pending:
            siblings = roots
            for i in path[:-1]:
                node = siblings[i]
                siblings[i] = dict(node, children=list(node['children']))
                siblings = siblings[i]['children']
            old = siblings[path[-1]]
            new = read(old, len(path)-1, path[0])
            if not new or new['identity'] != old['identity']:
                return None
            siblings[path[-1]] = new
        self.reused = self.count-sum(self.sizes[path] for path in pending)
        return roots
