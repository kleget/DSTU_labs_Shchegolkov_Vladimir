# ============================================================
# Графики для ЛР4 (Apriori)
# ============================================================

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from apriori import ordered, text

plt.rcParams["font.family"] = "DejaVu Sans"
plt.rcParams["axes.unicode_minus"] = False


def levels_chart(levels, title):
    """Число кандидатов, отсечённых и частых наборов по уровням."""
    ks = [lv["k"] for lv in levels]
    candidates = [len(lv["candidates"]) for lv in levels]
    pruned = [len(lv["pruned"]) for lv in levels]
    frequent = [len(lv["frequent"]) for lv in levels]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    width = 0.28
    xs = range(len(ks))
    ax.bar([x - width for x in xs], candidates, width, label="Подсчитано кандидатов", color="#4C72B0")
    ax.bar(list(xs), pruned, width, label="Отсечено по Apriori", color="#DD8452")
    ax.bar([x + width for x in xs], frequent, width, label="Частых наборов", color="#55A868")
    ax.set_xticks(list(xs))
    ax.set_xticklabels([f"k={k}" for k in ks])
    ax.set_ylabel("Количество")
    ax.set_title(title)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    return fig


def top_itemsets_chart(frequent, counts, n, title, limit=15, min_size=1):
    """Самые частые наборы (по support)."""
    rows = sorted(((s, v) for s, v in frequent.items() if len(s) >= min_size),
                  key=lambda p: (-p[1], text(p[0])))[:limit]
    labels = [text(s) for s, _ in rows]
    values = [100 * v for _, v in rows]

    fig, ax = plt.subplots(figsize=(9, max(4, 0.32 * len(rows) + 1)))
    ax.barh(range(len(rows)), values, color="#4C72B0")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(labels, fontsize=8)
    ax.invert_yaxis()
    ax.set_xlabel("support, %")
    ax.set_title(title)
    for i, v in enumerate(values):
        ax.text(v, i, f" {v:.1f}%", va="center", fontsize=7)
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    return fig


def rules_chart(rules, title, limit=15, numbered=0):
    """Правила: support/confidence/lift для top-limit по lift."""
    rows = rules[:limit]
    if not rows:
        fig, ax = plt.subplots(figsize=(8, 3))
        ax.text(0.5, 0.5, "Правил не найдено", ha="center", va="center")
        ax.axis("off")
        return fig

    labels = [f"{i}. {text(r['X'])} ⇒ {text(r['Y'])}" for i, r in enumerate(rows, 1)]
    lifts = [r["lift"] for r in rows]
    confs = [100 * r["confidence"] for r in rows]

    fig, ax = plt.subplots(figsize=(10, max(4, 0.38 * len(rows) + 1)))
    xs = range(len(rows))
    ax.barh(xs, lifts, color="#55A868", alpha=0.85, label="lift")
    ax.set_yticks(list(xs))
    ax.set_yticklabels(labels, fontsize=7)
    ax.invert_yaxis()
    ax.set_xlabel("lift")
    ax.set_title(title)
    for i, (lf, cf) in enumerate(zip(lifts, confs)):
        ax.text(lf, i, f" lift={lf:.2f}, conf={cf:.0f}%", va="center", fontsize=7)
    ax.axvline(1.0, color="gray", linestyle="--", linewidth=0.8)
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    return fig


def itemset_tree(frequent, title, max_nodes=None, min_size=1):
    """Простое дерево частых наборов: узлы — наборы, рёбра — включение."""
    nodes = sorted(((s, v) for s, v in frequent.items() if len(s) >= min_size),
                   key=lambda p: (-p[1], text(p[0])))
    if max_nodes:
        nodes = nodes[:max_nodes]
    if not nodes:
        fig, ax = plt.subplots(figsize=(8, 3))
        ax.text(0.5, 0.5, "Частых наборов нет", ha="center", va="center")
        ax.axis("off")
        return fig

    # Группируем по размеру набора; внутри — по support
    by_size = {}
    for s, v in nodes:
        by_size.setdefault(len(s), []).append((s, v))

    fig, ax = plt.subplots(figsize=(11, max(4, 1.4 * len(by_size) + 1)))
    ax.axis("off")
    positions = {}
    y = 0
    for size in sorted(by_size):
        row = sorted(by_size[size], key=lambda p: (-p[1], text(p[0])))
        xs = [i for i in range(len(row))]
        for x, (s, v) in zip(xs, row):
            positions[s] = (x, -y)
            label = text(s) + f"\n{v:.2f}"
            ax.add_patch(FancyBboxPatch((x - 0.42, -y - 0.22), 0.84, 0.44,
                                        boxstyle="round,pad=0.02", fc="#EAF2FB", ec="#4C72B0"))
            ax.text(x, -y, label, ha="center", va="center", fontsize=6)
        y += 1

    # Рёбра: от набора к его (size−1)-подмножествам
    from itertools import combinations
    for s, _ in nodes:
        if len(s) < 2:
            continue
        x, y = positions[s]
        for sub in combinations(ordered(s), len(s) - 1):
            parent = frozenset(sub)
            if parent in positions:
                px, py = positions[parent]
                ax.plot([px, x], [py, y], color="#999999", linewidth=0.5, alpha=0.6)

    ax.set_xlim(-1, max(len(v) for v in by_size.values()))
    ax.set_ylim(-len(by_size) - 0.5, 0.5)
    ax.set_title(title)
    fig.tight_layout()
    return fig


def tree_lines(frequent, limit=None, min_size=1):
    """Текстовое дерево частых наборов (для отчёта)."""
    nodes = sorted(((s, v) for s, v in frequent.items() if len(s) >= min_size),
                   key=lambda p: (-p[1], text(p[0])))
    if limit:
        nodes = nodes[:limit]
    lines = []
    for s, v in nodes:
        lines.append(f"  {text(s):<50} support = {v:.3f}")
    return lines


def sweep_chart(rows, title):
    """Число наборов и время от min_support."""
    fig, ax1 = plt.subplots(figsize=(8, 4.5))
    xs = [r["min_support"] for r in rows]
    ax1.plot(xs, [r["itemsets"] for r in rows], "o-", color="#4C72B0", label="частых наборов")
    ax1.set_xlabel("min_support")
    ax1.set_ylabel("частых наборов", color="#4C72B0")
    ax1.tick_params(axis="y", labelcolor="#4C72B0")
    ax1.grid(alpha=0.3)
    ax2 = ax1.twinx()
    ax2.plot(xs, [1000 * r["time_own"] for r in rows], "s--", color="#DD8452", label="своя, мс")
    ax2.plot(xs, [1000 * r["time_lib"] for r in rows], "^:", color="#55A868", label="mlxtend, мс")
    ax2.set_ylabel("время, мс")
    ax2.tick_params(axis="y")
    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper right", fontsize=8)
    ax1.set_title(title)
    fig.tight_layout()
    return fig