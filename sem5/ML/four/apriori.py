# ============================================================
# Лабораторная работа №4. Алгоритм Apriori — поиск частых наборов
# и ассоциативных правил (вариант Степченкова И.)
#
# Источник алгоритма: R. Agrawal, R. Srikant. Fast Algorithms for Mining
# Association Rules. VLDB, 1994.
#
# Обозначения:
#   T = {t_1, …, t_n} — транзакции (покупки), каждая — множество товаров;
#   X — набор товаров (itemset);
#   count(X) — число транзакций, содержащих X;
#   support(X) = count(X) / n — поддержка набора;
#   набор частый, если support(X) ≥ min_support.
#
# Главное свойство (антимонотонность поддержки): если набор X частый, то
# частые и все его подмножества. Значит, если хотя бы одно (k−1)-подмножество
# кандидата редкое, кандидат заведомо редкий и его можно не считать.
#
# Алгоритм (поуровневый, «в ширину»):
#   1. Один проход по транзакциям: count каждого товара → L1 (частые 1-наборы).
#   2. Для k = 2, 3, …, пока L(k−1) не пуст:
#      а) соединение (join): два набора из L(k−1), у которых совпадают первые
#         k−2 товара (товары упорядочены), дают кандидата размера k → C(k);
#      б) отсечение (prune): кандидат удаляется, если какое-то его
#         (k−1)-подмножество не входит в L(k−1);
#      в) проход по транзакциям: count каждого оставшегося кандидата;
#      г) L(k) — кандидаты с count ≥ min_support · n.
#   3. Ответ — объединение L1, L2, ….
# ============================================================

from itertools import combinations

EPS = 1e-9   # защита от погрешности при сравнении долей с порогом


def item_key(item):
    """Порядок товаров внутри набора: по алфавиту (нужен для шага соединения)."""
    return str(item)


def ordered(itemset):
    """Набор как упорядоченный кортеж товаров."""
    return tuple(sorted(itemset, key=item_key))


def apriori(transactions, min_support):
    """
    Поиск всех частых наборов алгоритмом Apriori.

    Возвращает:
      frequent — словарь {набор: support};
      counts   — словарь {набор: count};
      levels   — протокол по уровням k = 1, 2, …: кандидаты после соединения,
                 отсечённые кандидаты (и причина), подсчитанные count,
                 частые наборы. По нему печатается ход алгоритма.
      passes   — число проходов по транзакциям.
    """
    baskets = [frozenset(t) for t in transactions]
    n = len(baskets)
    if n == 0:
        return {}, {}, [], 0
    # Порог в штуках; набор должен встретиться хотя бы в одной транзакции
    # (иначе при очень малом min_support «частыми» стали бы пустые наборы)
    min_count = max(min_support * n - EPS, 1)

    # ---- Уровень 1: один проход, count каждого товара
    c1 = {}
    for basket in baskets:
        for item in basket:
            key = frozenset([item])
            c1[key] = c1.get(key, 0) + 1
    current = {s: c for s, c in c1.items() if c >= min_count}
    levels = [{
        "k": 1, "joined": [], "pruned": [],
        "candidates": dict(sorted(c1.items(), key=lambda p: ordered(p[0]))),
        "frequent": dict(sorted(current.items(), key=lambda p: ordered(p[0]))),
    }]
    counts = dict(current)
    passes = 1

    k = 2
    while current:
        # ---- а) Соединение: наборы L(k−1) с одинаковыми первыми k−2 товарами
        previous = sorted(ordered(s) for s in current)
        joined = []
        for i in range(len(previous)):
            for j in range(i + 1, len(previous)):
                a, b = previous[i], previous[j]
                if a[:-1] == b[:-1]:
                    joined.append((a, b, frozenset(a + (b[-1],))))

        # ---- б) Отсечение: все (k−1)-подмножества кандидата должны быть частыми
        kept, pruned = [], []
        for a, b, candidate in joined:
            rare = [sub for sub in combinations(ordered(candidate), k - 1) if frozenset(sub) not in current]
            if rare:
                pruned.append((candidate, rare[0]))
            else:
                kept.append(candidate)

        if not kept:
            levels.append({"k": k, "joined": joined, "pruned": pruned, "candidates": {}, "frequent": {}})
            break

        # ---- в) Проход по транзакциям: count оставшихся кандидатов.
        # Для каждой транзакции перебираются её k-подмножества из частых товаров
        # и ищутся среди кандидатов (в статье Agrawal & Srikant для этого служит
        # хеш-дерево, здесь — словарь). Это быстрее, чем сверять каждого
        # кандидата с каждой транзакцией, а результат тот же: count(C) — число
        # транзакций, содержащих кандидата C.
        candidate_counts = {c: 0 for c in kept}
        frequent_items = {i for s in current for i in s}
        for basket in baskets:
            useful = sorted(basket & frequent_items, key=item_key)   # товары, которые могут войти в кандидатов
            if len(useful) < k:
                continue
            for subset in combinations(useful, k):
                key = frozenset(subset)
                if key in candidate_counts:
                    candidate_counts[key] += 1
        passes += 1

        # ---- г) Частые наборы уровня k
        current = {c: v for c, v in candidate_counts.items() if v >= min_count}
        levels.append({"k": k, "joined": joined, "pruned": pruned,
                       "candidates": dict(sorted(candidate_counts.items(), key=lambda p: ordered(p[0]))),
                       "frequent": dict(sorted(current.items(), key=lambda p: ordered(p[0])))})
        counts.update(current)
        k += 1

    frequent = {s: c / n for s, c in counts.items()}
    return frequent, counts, levels, passes


# ============================================================
# Ассоциативные правила
#   Для частого набора I и непустого собственного подмножества X ⊂ I
#   правило X ⇒ Y, где Y = I \ X:
#     support(X ⇒ Y)    = support(I)
#     confidence(X ⇒ Y) = support(I) / support(X)  — доля покупок с X, где есть и Y;
#     lift(X ⇒ Y)       = confidence(X ⇒ Y) / support(Y)
#                         (> 1 — X и Y встречаются вместе чаще, чем случайно).
#   Все подмножества частого набора частые, поэтому support(X) и support(Y)
#   уже посчитаны алгоритмом Apriori.
# ============================================================

def make_rules(frequent, min_confidence, min_lift):
    rules = []
    for itemset, support_i in frequent.items():
        if len(itemset) < 2:
            continue
        items = ordered(itemset)
        for size in range(1, len(items)):
            for left in combinations(items, size):
                x = frozenset(left)
                y = itemset - x
                confidence = support_i / frequent[x]
                lift = confidence / frequent[y]
                if confidence >= min_confidence - EPS and lift >= min_lift - EPS:
                    rules.append({"X": x, "Y": y, "support": support_i,
                                  "confidence": confidence, "lift": lift})
    rules.sort(key=lambda r: (-r["lift"], -r["confidence"], -r["support"], text(r["X"]), text(r["Y"])))
    return rules


def text(itemset):
    """Набор для печати: {Вода, Масло}."""
    return "{" + ", ".join(ordered(itemset)) + "}"
