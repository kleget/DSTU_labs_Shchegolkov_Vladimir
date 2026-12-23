"""Разметка дерева для PNG и интерактивного просмотра в браузере."""

from dataclasses import dataclass
from html import escape
from io import StringIO
from pathlib import Path
from textwrap import fill

import matplotlib.pyplot as plt
from matplotlib import rc_context
from matplotlib.figure import Figure
import numpy as np

DEFAULT_DISPLAY_DEPTH = 4


@dataclass
class Tree:
    counts: tuple
    classes: tuple
    prediction: str
    entropy: float
    rule: str = ""
    ratio: float = None
    children: tuple = ()

    @property
    def depth(self):
        return 1 + max(child.depth for _, child in self.children) if self.children else 0

    @property
    def leaves(self):
        return sum(child.leaves for _, child in self.children) if self.children else 1


def from_c45(root):
    classes = tuple(sorted(root.class_counts))

    def convert(node):
        counts = tuple(node.class_counts.get(label, 0) for label in classes)
        probabilities = np.array([n for n in counts if n]) / node.samples
        entropy = -sum(probabilities * np.log2(probabilities))
        if node.value is not None:
            return Tree(counts, classes, node.value, entropy)
        if node.feature_type == 'categorical':
            rule = node.feature
            children = node.children.items()
        else:
            rule = f'{node.feature} ≤ {node.threshold:.10g}'
            children = (('≤', node.left), ('>', node.right))
        branches = tuple((str(label), convert(child)) for label, child in children)
        prediction = max(node.class_counts, key=node.class_counts.get)
        return Tree(counts, classes, prediction, entropy, rule, node.gain_ratio, branches)

    return convert(root)


def from_sklearn(model, features):
    tree = model.tree_
    classes = tuple(model.classes_)

    def convert(index):
        values = tree.value[index, 0]
        counts = tuple(np.rint(values / values.sum() * tree.n_node_samples[index]).astype(int))
        prediction = classes[int(values.argmax())]
        left, right = tree.children_left[index], tree.children_right[index]
        if left == right:
            return Tree(counts, classes, prediction, tree.impurity[index])
        rule = f"{features[tree.feature[index]]} ≤ {tree.threshold[index]:.10g}"
        return Tree(counts, classes, prediction, tree.impurity[index], rule,
                    children=(("≤", convert(left)), (">", convert(right))))

    return convert(0)


def plot(tree, title, display_depth=None, scale=1.0, window=False):
    """Фиксированные интервалы между узлами в дюймах сохраняются при экспорте."""
    column_width, level_height = 3.2, 1.65
    nodes, x_positions = [], []
    columns = 0

    def layout(node, depth, parent=None, edge=""):
        nonlocal columns
        collapsed = bool(node.children and display_depth is not None and depth >= display_depth)
        index = len(nodes)
        nodes.append((node, depth, parent, edge, collapsed))
        x_positions.append(0)
        if collapsed or not node.children:
            x_positions[index] = column_width * columns
            columns += 1
        else:
            children = [layout(child, depth + 1, index, label) for label, child in node.children]
            x_positions[index] = (children[0] + children[-1]) / 2
        return x_positions[index]

    layout(tree, 0)
    width = max(7.5, column_width * columns)
    last_y = -max(level for _, level, _, _, _ in nodes) * level_height
    height = 2.45 - last_y
    size = (width * scale, height * scale)
    fig = plt.figure(figsize=size) if window and max(size) <= 23 else Figure(figsize=size)
    axis = fig.add_axes((0, 0, 1, 1))
    middle = (columns - 1) * column_width / 2
    axis.set_xlim(middle - width / 2, middle + width / 2)
    axis.set_ylim(last_y - 0.8, 1.65)
    axis.set_axis_off()
    axis.text(x_positions[0], 1.45, f"{title}\nГлубина {tree.depth} · листьев {tree.leaves}",
              ha="center", va="top", fontsize=11 * scale)

    colors = ("#fae2cf", "#deeffb", "#d9f0e2", "#eee1f6")
    for index, (node, depth, parent, edge, collapsed) in enumerate(nodes):
        x, y = x_positions[index], -depth * level_height
        if parent is not None:
            px, py = x_positions[parent], y + level_height
            axis.plot([px, x], [py, y], color="#61748a", linewidth=1.1 * scale, zorder=1)
            axis.text((x + px) / 2, (y + py) / 2, edge, fontsize=8.5 * scale, ha="center",
                      va="center", color="#3c4653", bbox={"fc": "white", "ec": "none", "pad": 1.4})
        color = "#edf2f7"
        if node.children:
            heading = fill(node.rule, width=30, break_long_words=False, break_on_hyphens=False)
        else:
            heading = f"→ {node.prediction}"
            color = colors[node.classes.index(node.prediction) % len(colors)]
        class_counts = [f"{label} {count}" for label, count in zip(node.classes, node.counts)]
        count_lines = [" · ".join(class_counts[i:i + 2]) for i in range(0, len(class_counts), 2)]
        if collapsed:
            footer = [f"Свёрнуто · листьев {node.leaves}"]
        elif node.children:
            ratio = "" if node.ratio is None else f" · Gain Ratio {node.ratio:.3f}"
            footer = [f"H {node.entropy:.3f}{ratio}"]
        else:
            footer = []
        text = "\n".join([heading, f"n = {sum(node.counts)}", *count_lines, *footer])
        axis.text(x, y, text, fontsize=9 * scale, ha="center", va="center", zorder=4,
                  gid="tree-root" if index == 0 else None,
                  bbox={"boxstyle": "round,pad=0.46", "fc": color, "ec": "#748398"})
    return fig


def save_viewer(path, diagrams, display_depth=None, *, full_only=False):
    """Встраивает компактные и полные виды деревьев в один HTML-файл."""
    compact_depth = display_depth or DEFAULT_DISPLAY_DEPTH
    views = []
    if not full_only:
        views.append((f"depth-{compact_depth}", f"До глубины {compact_depth}", compact_depth))
        if compact_depth > 2:
            views.append(("depth-2", "До глубины 2", 2))
    views.append(("full", "Полное дерево", None))
    view_options = [f'<option value="{value}">{label}</option>' for value, label, _ in views]

    options, panels = [], []
    with rc_context({"svg.fonttype": "none"}):
        for index, (label, tree, title) in enumerate(diagrams):
            options.append(f'<option value="{index}">{escape(label)}</option>')
            for value, _, depth in views:
                fig = plot(tree, title, display_depth=depth)
                buffer = StringIO()
                fig.savefig(buffer, format="svg", metadata={"Date": None})
                svg = buffer.getvalue()
                start = svg.index("<svg ")
                width, height = fig.get_size_inches() * 96
                panels.append(f'<template id="tree-{index}-{value}" '
                              f'data-width="{width:g}" data-height="{height:g}">'
                              f"{svg[start:]}</template>")
    template = Path(__file__).with_name("tree_viewer.html").read_text(encoding="utf-8")
    page = template.replace("<!-- tree options -->", "\n".join(options))
    page = page.replace("<!-- view options -->", "\n".join(view_options))
    page = page.replace("<!-- tree diagrams -->", "\n".join(panels))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf-8")
