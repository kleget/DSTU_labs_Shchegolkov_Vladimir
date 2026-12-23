# ============================================================
# Лабораторная работа №4: ассоциативные правила, алгоритм Apriori
# Дисциплина: «Машинное обучение»


#для 18 правил min_support = 0.04 (набор должен встретиться хотя бы в 345 чеках из 9835)
# min_confidence = 0.10
# min_lift = 0

# для трехэлементных min_support = 0.02
# min_confidence = 0.1
# min_lift = 1.0


#
# Файлы:
#   apriori.py       — сам алгоритм Apriori и построение правил (своя реализация);
#   data.py          — учебный набор и загрузка/очистка чеков магазина (Groceries);
#   library_check.py — сравнение с библиотекой mlxtend;
#   plots.py         — графики;
#   make_report.py   — сборка отчёта .docx.
#
# Меню:
#   1. Учебный набор (4 покупки): Apriori по шагам.
#   2. Собственный датасет (чеки магазина): предобработка.
#   3. Собственный датасет: частые наборы, правила, сравнение с mlxtend, графики.
#   4. Исследование порога min_support.
#   5. Настройки порогов.
# ============================================================

import math
import time

import matplotlib.pyplot as plt
import pandas as pd

import data
import library_check
import plots
from apriori import apriori, make_rules, ordered, text

# ============================================================
# НАСТРОЙКИ
# ============================================================

STUDENT = "[Фамилия Имя]"   # заполнить при необходимости

# Данные для титульного листа (заполнить один раз — сохранятся при пересборке)
TITLE_PAGE = {
    "university": "[Наименование университета]",
    "department": "[Кафедра]",
    "group": "[____]",
    "teacher": "[________________]",
    "city": "[Город]",
}

# Пороги (min_support, min_confidence, min_lift).
#   Учебный набор: 4 покупки; support 0,5 — набор есть хотя бы в 2 покупках.
#   При 0,02 частым становится любое сочетание, встретившееся хоть раз.
#   Магазин (Groceries, 9835 чеков): support 0,01 — набор есть хотя бы в 99 чеках;
#   confidence 0,30 — правило верно в 30 % чеков с условием; lift ≥ 1.
THRESHOLDS = {
    "toy": (0.5, 0.6, 1.0),
    "own": (0.01, 0.30, 1.0),
}
TOP = 15            # сколько наборов/правил печатать и подписывать на графиках
TREE_NODES = 15     # сколько наборов показывать на дереве для большого датасета
SWEEP = (0.005, 0.0075, 0.01, 0.015, 0.02, 0.03, 0.04, 0.05)


# ============================================================
# ВЫВОД
# ============================================================

def header(title):
    print("\n" + "=" * 74)
    print(title)
    print("=" * 74)


def show(figures):
    """Открыть все окна сразу; программа продолжится, когда их закроют."""
    for fig, name in figures:
        try:
            fig.canvas.manager.set_window_title(name)
        except Exception:
            pass
    print(f"\nОткрыто окон с графиками: {len(figures)}. Закройте их все, чтобы вернуться в меню.")
    plt.show()
    plt.close("all")


def ask_thresholds(key):
    """Пороги: Enter — значение из настроек."""
    defaults = THRESHOLDS[key]
    names = ("min_support", "min_confidence", "min_lift")
    limits = ((0.0, 1.0), (0.0, 1.0), (0.0, None))
    values = []
    for name, default, (low, high) in zip(names, defaults, limits):
        while True:
            raw = input(f"{name} [Enter = {default}]: ").strip().replace(",", ".")
            if not raw:
                values.append(default)
                break
            try:
                v = float(raw)
            except ValueError:
                print("  Нужно число, например 0.1")
                continue
            if v < low or (high is not None and v > high) or (name == "min_support" and v == 0):
                print(f"  Допустимо: {'(0; 1]' if name == 'min_support' else ('[0; 1]' if high else '≥ 0')}")
                continue
            values.append(v)
            break
    return tuple(values)


def print_levels(levels, n, min_support, detailed):
    """Ход Apriori по уровням. detailed=True — каждый кандидат (учебный набор)."""
    min_count = max(math.ceil(min_support * n - 1e-9), 1)
    print(f"Порог: support ≥ {min_support} — набор должен встретиться хотя бы в {min_count} из {n} транзакций.")
    for lv in levels:
        k = lv["k"]
        print(f"\n--- Уровень k = {k} ---")
        if k == 1:
            print(f"C1 — все товары ({len(lv['candidates'])}), один проход по транзакциям:")
            rows = (lv["candidates"].items() if detailed else
                    sorted(lv["candidates"].items(), key=lambda p: (-p[1], text(p[0])))[:TOP])
            for itemset, count in rows:
                mark = "частый" if itemset in lv["frequent"] else "редкий — отброшен"
                print(f"  {text(itemset):<45} count = {count:>4}  support = {count / n:.3f}  {mark}")
            if not detailed and len(lv["candidates"]) > TOP:
                print(f"  … ещё {len(lv['candidates']) - TOP} (из них частых всего {len(lv['frequent'])})")
        else:
            print(f"Соединение L{k - 1} × L{k - 1}: получено кандидатов — {len(lv['joined'])}")
            if detailed:
                for a, b, c in lv["joined"]:
                    print(f"  {text(a)} + {text(b)} → {text(c)}")
            print(f"Отсечение по свойству Apriori: удалено — {len(lv['pruned'])}")
            for c, rare in (lv["pruned"] if detailed else lv["pruned"][:5]):
                print(f"  {text(c)}: подмножество {text(rare)} не частое → кандидат заведомо редкий")
            if not detailed and len(lv["pruned"]) > 5:
                print(f"  … ещё {len(lv['pruned']) - 5}")
            if lv["candidates"]:
                print(f"Проход по транзакциям: подсчитано кандидатов — {len(lv['candidates'])}")
                rows = lv["candidates"].items() if detailed else []
                for itemset, count in rows:
                    mark = "частый" if itemset in lv["frequent"] else "редкий — отброшен"
                    print(f"  {text(itemset):<45} count = {count:>4}  support = {count / n:.3f}  {mark}")
        print(f"L{k}: частых наборов — {len(lv['frequent'])}"
              + (": " + ", ".join(text(s) for s in lv["frequent"]) if detailed and lv["frequent"] else ""))
    print("\nНовых кандидатов нет — алгоритм остановлен.")


def print_itemsets(frequent, counts, n):
    by_size = {}
    for s, v in frequent.items():
        by_size.setdefault(len(s), []).append((s, v))
    for size in sorted(by_size):
        rows = sorted(by_size[size], key=lambda p: (-p[1], text(p[0])))
        print(f"\nЧастые наборы из {size} товар(ов): {len(rows)}")
        for s, v in rows[:TOP]:
            print(f"  {text(s):<70} support = {v:.3f} ({counts[s]} из {n})")
        if len(rows) > TOP:
            print(f"  … ещё {len(rows) - TOP}")


def print_rules(rules, limit=TOP):
    print(f"\nАссоциативных правил: {len(rules)} (по убыванию lift)")
    for i, r in enumerate(rules[:limit], start=1):
        print(f"  {i:>2}. {text(r['X'])} ⇒ {text(r['Y'])}\n"
              f"      support = {r['support']:.3f}, confidence = {r['confidence']:.3f}, lift = {r['lift']:.3f}")
    if len(rules) > limit:
        print(f"  … ещё {len(rules) - limit}")


def print_comparison(c):
    print(f"\n{'Показатель':<34}{'своя Apriori':>14}{'mlxtend':>12}")
    print(f"{'Частых наборов':<34}{c['own_sets']:>14}{c['lib_sets']:>12}")
    print(f"{'Правил':<34}{c['own_rules']:>14}{c['lib_rules']:>12}")
    print(f"{'Время поиска наборов, мс':<34}{1000 * c['own_time']:>14.2f}{1000 * c['lib_time']:>12.2f}")
    print(f"Только у своей: наборов {c['only_own_sets']}, правил {c['only_own_rules']};  "
          f"только у mlxtend: наборов {c['only_lib_sets']}, правил {c['only_lib_rules']}")
    print(f"Максимальная разница: support {c['d_support']:.1e}, confidence {c['d_confidence']:.1e}, "
          f"lift {c['d_lift']:.1e}")
    print("ИТОГ: " + ("наборы и правила полностью совпадают с mlxtend." if c["identical"]
                      else "есть расхождения — см. строки выше."))


def run(transactions, key, title, detailed):
    """Общий сценарий: пороги → Apriori → правила → сравнение → графики."""
    min_support, min_confidence, min_lift = ask_thresholds(key)
    n = len(transactions)
    own_time = None
    for _ in range(3):
        start = time.perf_counter()
        frequent, counts, levels, passes = apriori(transactions, min_support)
        spent = time.perf_counter() - start
        own_time = spent if own_time is None else min(own_time, spent)
    rules = make_rules(frequent, min_confidence, min_lift)

    header(f"{title}: ХОД АЛГОРИТМА APRIORI")
    print_levels(levels, n, min_support, detailed)
    print(f"\nПроходов по транзакциям: {passes}; всего частых наборов: {len(frequent)}")
    if not frequent:
        print("Частых наборов нет — уменьшите min_support.")
        return
    header(f"{title}: ЧАСТЫЕ НАБОРЫ")
    print_itemsets(frequent, counts, n)
    header(f"{title}: ПРАВИЛА (confidence ≥ {min_confidence}, lift ≥ {min_lift})")
    print_rules(rules)
    if key == "own" and rules:
        surest = sorted(rules, key=lambda r: (-r["confidence"], -r["lift"], text(r["X"])))[:10]
        print("\nПравила с наибольшей достоверностью (покупатель с X чаще всего берёт и Y):")
        for r in surest:
            print(f"  {text(r['X'])} ⇒ {text(r['Y'])}  (confidence {r['confidence']:.3f}, "
                  f"support {r['support']:.3f}, lift {r['lift']:.3f})")
    header(f"{title}: СРАВНЕНИЕ С БИБЛИОТЕКОЙ mlxtend")
    print_comparison(library_check.compare(transactions, frequent, rules, min_support, min_confidence, min_lift, own_time))
    header(f"{title}: ДЕРЕВО ЧАСТЫХ НАБОРОВ")
    if not detailed:
        print(f"(показаны {TREE_NODES} самых частых наборов из двух и более товаров и их предки)")
    print("\n".join(plots.tree_lines(frequent, None if detailed else TREE_NODES, 1 if detailed else 2)))

    show([
        (plots.levels_chart(levels, f"{title}: работа Apriori по уровням (min_support = {min_support})"), "Уровни Apriori"),
        (plots.top_itemsets_chart(frequent, counts, n, f"{title}: частые наборы"), "Частые наборы"),
        (plots.rules_chart(rules, f"{title}: ассоциативные правила", numbered=TOP), "Правила"),
        (plots.itemset_tree(frequent, f"{title}: дерево частых наборов", None if detailed else TREE_NODES,
                            min_size=1 if detailed else 2), "Дерево наборов"),
    ])


# ============================================================
# ПУНКТЫ МЕНЮ
# ============================================================

def toy_example():
    header("УЧЕБНЫЙ НАБОР (4 покупки)")
    for i, t in enumerate(data.TOY, start=1):
        print(f"  T{i}: {text(t)}")
    for k, v in data.describe(data.TOY).items():
        print(f"  {k}: {v:g}" if isinstance(v, float) else f"  {k}: {v}")
    run(data.TOY, "toy", "Учебный набор", detailed=True)


def prepare_own():
    header("СОБСТВЕННЫЙ ДАТАСЕТ: чеки продуктового магазина (Groceries)")
    transactions, log, frequency = data.load_groceries()
    for line in log:
        print("  " + line)
    print("\nСамые покупаемые товары:")
    for item, count in frequency.most_common(10):
        print(f"  {item:<25} {count:>5} чеков ({100 * count / len(transactions):.1f} %)")
    print("\nПервые чеки:")
    for i, t in enumerate(transactions[:5], start=1):
        print(f"  чек {i}: {text(t)}")
    for k, v in data.describe(transactions).items():
        print(f"  {k}: {v:g}" if isinstance(v, float) else f"  {k}: {v}")
    return transactions


def own_dataset():
    transactions = prepare_own()
    run(transactions, "own", "Магазин", detailed=False)


def support_sweep(transactions):
    """Число наборов и время своей реализации и mlxtend при разных min_support."""
    rows = []
    for s in SWEEP:
        best = None
        for _ in range(3):
            start = time.perf_counter()
            frequent, counts, levels, passes = apriori(transactions, s)
            elapsed = time.perf_counter() - start
            best = elapsed if best is None else min(best, elapsed)
        lib_sets, _, lib_time = library_check.library_apriori(transactions, s, 1.0, 0.0)
        rows.append({"min_support": s, "itemsets": len(frequent),
                     "candidates": sum(len(lv["candidates"]) for lv in levels),
                     "same_as_lib": set(frequent) == set(lib_sets),
                     "time_own": best, "time_lib": lib_time, "passes": passes})
    return rows


def sweep_menu():
    transactions, _, _ = data.load_groceries()
    header("ИССЛЕДОВАНИЕ ПОРОГА min_support (чеки магазина)")
    rows = support_sweep(transactions)
    table = pd.DataFrame(rows).rename(columns={
        "min_support": "min_support", "itemsets": "частых наборов", "candidates": "подсчитано кандидатов",
        "same_as_lib": "совпадает с mlxtend", "time_own": "время своей, с", "time_lib": "время mlxtend, с",
        "passes": "проходов"})
    print(table.to_string(index=False, float_format=lambda v: f"{v:.4f}"))
    show([(plots.sweep_chart(rows, "Магазин: влияние порога min_support"), "Порог support")])


def settings_menu():
    for key, name in (("toy", "учебного набора"), ("own", "собственного датасета")):
        print(f"\nПороги для {name}:")
        THRESHOLDS[key] = ask_thresholds(key)
    print("Текущие пороги:", THRESHOLDS)


def main():
    actions = {"1": toy_example, "2": prepare_own, "3": own_dataset, "4": sweep_menu, "5": settings_menu}
    while True:
        print("\n" + "=" * 74)
        print("ЛАБОРАТОРНАЯ РАБОТА № 4 — АССОЦИАТИВНЫЕ ПРАВИЛА: АЛГОРИТМ APRIORI")
        print(f"Выполнил: {STUDENT}")
        print("=" * 74)
        print("1. Учебный набор (4 покупки): Apriori по шагам")
        print("2. Чеки магазина (Groceries): подготовка данных")
        print("3. Чеки магазина: частые наборы, правила, сравнение с mlxtend, графики")
        print("4. Исследование порога min_support (число наборов, время)")
        print("5. Настройки порогов")
        print("0. Выход")
        choice = input("Пункт: ").strip()
        if choice in ("0", "q", "й"):
            print("Программа завершена.")
            return
        action = actions.get(choice)
        if action is None:
            print("Нет такого пункта.")
            continue
        try:
            action()
        except (ValueError, FileNotFoundError, KeyError) as error:
            print(f"\nОшибка: {error}")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nПрограмма завершена.")