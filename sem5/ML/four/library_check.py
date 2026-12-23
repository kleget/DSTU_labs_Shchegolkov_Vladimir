# ============================================================
# Сравнение своей реализации Apriori с библиотекой mlxtend
# ============================================================

import time

import pandas as pd
from mlxtend.frequent_patterns import apriori as lib_apriori
from mlxtend.frequent_patterns import association_rules
from mlxtend.preprocessing import TransactionEncoder

from apriori import ordered, text


def library_apriori(transactions, min_support, min_confidence, min_lift):
    """Частые наборы и правила через mlxtend. Возвращает (sets, rules, time)."""
    te = TransactionEncoder()
    matrix = te.fit(transactions).transform(transactions)
    frame = pd.DataFrame(matrix, columns=te.columns_)

    best = None
    for _ in range(3):
        start = time.perf_counter()
        itemsets = lib_apriori(frame, min_support=min_support, use_colnames=True)
        spent = time.perf_counter() - start
        best = spent if best is None else min(best, spent)

    sets = {frozenset(row): row_support for row, row_support in
            zip(itemsets["itemsets"], itemsets["support"])}
    rules = {}
    if not itemsets.empty:
        found = association_rules(itemsets, metric="confidence", min_threshold=min_confidence)
        found = found[found["lift"] >= min_lift - 1e-9]
        for row in found.itertuples(index=False):
            rules[(frozenset(row.antecedents), frozenset(row.consequents))] = (
                row.support, row.confidence, row.lift)
    return sets, rules, best


def compare(transactions, frequent, rules, min_support, min_confidence, min_lift, own_time):
    """Сравнение своей реализации с mlxtend по наборам, правилам и времени."""
    lib_sets, lib_rules, lib_time = library_apriori(transactions, min_support, min_confidence, min_lift)

    own_rule_map = {(r["X"], r["Y"]): (r["support"], r["confidence"], r["lift"]) for r in rules}
    only_own_sets = set(frequent) - set(lib_sets)
    only_lib_sets = set(lib_sets) - set(frequent)
    only_own_rules = set(own_rule_map) - set(lib_rules)
    only_lib_rules = set(lib_rules) - set(own_rule_map)

    d_support = d_confidence = d_lift = 0.0
    for key in set(own_rule_map) & set(lib_rules):
        a, b = own_rule_map[key], lib_rules[key]
        d_support = max(d_support, abs(a[0] - b[0]))
        d_confidence = max(d_confidence, abs(a[1] - b[1]))
        d_lift = max(d_lift, abs(a[2] - b[2]))

    identical = (not only_own_sets and not only_lib_sets
                 and not only_own_rules and not only_lib_rules
                 and max(d_support, d_confidence, d_lift) < 1e-9)

    return {"own_sets": len(frequent), "lib_sets": len(lib_sets),
            "own_rules": len(rules), "lib_rules": len(lib_rules),
            "only_own_sets": len(only_own_sets), "only_lib_sets": len(only_lib_sets),
            "only_own_rules": len(only_own_rules), "only_lib_rules": len(only_lib_rules),
            "own_time": own_time, "lib_time": lib_time,
            "d_support": d_support, "d_confidence": d_confidence, "d_lift": d_lift,
            "identical": identical}