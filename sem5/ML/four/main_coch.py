from __future__ import annotations

import argparse
import csv
import inspect
import itertools
import math
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

MAX_PATTERNS = 50000
MAX_RULES = 120000
MAX_TREE_NODES = 120000

PRODUCTS = {
    "0": "Шоколад", "1": "Хлеб", "2": "Масло",
    "3": "Вода", "4": "Молоко", "5": "Орехи",
}
STORE_TRANSACTIONS = [
    ("T1", ("1", "3", "4")),
    ("T2", ("2", "3", "5")),
    ("T3", ("1", "2", "3", "0", "5")),
    ("T4", ("2", "4", "5")),
]


@dataclass(frozen=True)
class Dataset:
    title: str
    ids: tuple[str, ...]
    transactions: tuple[frozenset[str], ...]
    description: str = ""

    def __post_init__(self):
        if not self.transactions or len(self.ids) != len(self.transactions):
            raise ValueError("Нужна хотя бы одна транзакция с идентификатором.")

    @property
    def items(self) -> tuple[str, ...]:
        return tuple(sorted(set().union(*self.transactions), key=lambda x: (x.casefold(), x)))


def store_dataset() -> Dataset:
    """Один встроенный пример (по записи преподавателя); без внешнего CSV."""
    return Dataset(
        "Покупки в магазине",
        tuple(tid for tid, _ in STORE_TRANSACTIONS),
        tuple(frozenset(PRODUCTS[i] for i in nums) for _, nums in STORE_TRANSACTIONS),
        "4 покупательские корзины. В справочнике 6 товаров; шоколад отсутствует в покупках.",
    )


ID_NAMES = {"tid", "id", "transaction", "transaction_id", "transactionid", "order", "order_id",
            "receipt", "check", "чек", "заказ", "транзакция", "номер", "№", "номер чека"}
LIST_NAMES = {"items", "item_list", "products", "product_list", "basket", "корзина", "товары",
              "список", "список товаров", "состав покупки", "покупки"}
ITEM_NAMES = {"item", "product", "товар", "продукт", "наименование", "наименование товара"}
MODES = {"auto": "Авто", "rows": "Товары в строках", "list": "Список в ячейке",
         "long": "ID + товар (строками)", "matrix": "Матрица 0/1"}


def _name(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _split_items(value: str) -> list[str]:
    """Учитываем запятые, точку с запятой и вертикальную черту внутри одной ячейки."""
    return [x.strip() for x in re.split(r"[;,|]", value) if x.strip()]


def _read_csv_rows(path: Path) -> list[list[str]]:
    if not path.is_file() or path.suffix.lower() not in {".csv", ".tsv", ".txt"}:
        raise ValueError("Нужен существующий файл .csv, .tsv или .txt.")
    if path.stat().st_size > 25 * 1024 * 1024:
        raise ValueError("CSV больше 25 МБ. Для учебной работы выберите меньший файл.")
    raw = path.read_bytes()
    decoded = None
    for enc in ("utf-8-sig", "cp1251", "utf-16"):
        try:
            decoded = raw.decode(enc)
            break
        except UnicodeError:
            pass
    if decoded is None:
        raise ValueError("Не удалось прочитать кодировку: используйте UTF-8 или CP1251.")
    try:
        dialect = csv.Sniffer().sniff(decoded[:8192], delimiters=",;\t")
        sep = dialect.delimiter
    except csv.Error:
        lines = [line for line in decoded.splitlines() if line.strip()][:5]
        sep = max((",", ";", "\t"), key=lambda s: sum(line.count(s) for line in lines))
    try:
        reader = csv.reader(decoded.splitlines(), delimiter=sep)
        rows = [[cell.strip().lstrip("\ufeff") for cell in row] for row in reader]
    except csv.Error as exc:
        raise ValueError(f"Ошибка разбора CSV: {exc}") from exc
    rows = [row for row in rows if any(x.strip() for x in row)]
    if not rows:
        raise ValueError("CSV пуст.")
    if len(rows) > 100000:
        raise ValueError("В CSV больше 100 000 строк. Уменьшите набор данных.")
    return rows


def _binary(s: str) -> bool:
    return s.strip().lower() in {"0", "1", "0.0", "1.0", "true", "false", "да", "нет", "yes", "no", ""}


def _positive(s: str) -> bool:
    return s.strip().lower() in {"1", "1.0", "true", "да", "yes"}


def _header_row(rows: list[list[str]], mode: str) -> bool:
    names = [_name(c) for c in rows[0]]
    if mode in ("long", "matrix", "list"):
        return True
    if any(x in ID_NAMES | LIST_NAMES | ITEM_NAMES for x in names):
        return True
    if all(re.fullmatch(r"(?:товар|item|product)[\s_]*\d+", x) for x in names if x):
        return True
    
    if len(rows) >= 2 and len(rows[0]) >= 2:
        observed = [x for row in rows[1:6] for x in row[:len(rows[0])]]
        if observed and all(_binary(x) for x in observed) and any(not _binary(x) for x in rows[0]):
            return True
    return False


def load_csv_transactions(path: str | Path, mode: str = "auto") -> Dataset:
    """Поддержка широкого CSV (корзина/строка), списка, длинного CSV и матрицы 0/1."""
    if mode not in MODES:
        raise ValueError("Неверный формат CSV.")
    path = Path(path).expanduser()
    raw = _read_csv_rows(path)
    header = _header_row(raw, mode)
    names = [_name(c) for c in raw[0]] if header else []
    values = raw[1:] if header else raw
    if not values:
        raise ValueError("В CSV нет строк данных.")
    id_col = next((i for i, name in enumerate(names) if name in ID_NAMES), None)
    
    if not header and len(raw) >= 2 and all(len(row) >= 2 for row in raw):
        if all(re.fullmatch(r"(?i)(?:t|txn|tid|order|чек|заказ)[-_ ]?\d+", row[0])
               for row in raw):
            id_col = 0
    list_col = next((i for i, name in enumerate(names) if name in LIST_NAMES), None)
    item_col = next((i for i, name in enumerate(names) if name in ITEM_NAMES), None)
    active_mode = mode
    if mode == "auto":
        candidates = [i for i in range(len(names)) if i != id_col]
        is_matrix = bool(header and len(candidates) >= 2 and all(
            _binary(raw_row[i] if i < len(raw_row) else "")
            for raw_row in values for i in candidates
        ))
        if is_matrix:
            active_mode = "matrix"
        elif list_col is not None:
            active_mode = "list"
        elif id_col is not None and item_col is not None and len(names) <= 3:
            active_mode = "long"
        else:
            active_mode = "rows"

    records: OrderedDict[str, set[str]] = OrderedDict()
    if active_mode == "long":
        if id_col is None or item_col is None or id_col == item_col:
            raise ValueError("Для длинного формата нужны столбцы ID/TID и item/товар.")
        for line, row in enumerate(values, 2):
            id_text = row[id_col].strip() if id_col < len(row) else ""
            product = row[item_col].strip() if item_col < len(row) else ""
            if not id_text:
                raise ValueError(f"Строка {line}: пустой ID транзакции.")
            records.setdefault(id_text, set())
            if product:
                records[id_text].add(product)
    else:
        if active_mode in ("matrix", "list") and not header:
            raise ValueError("Этот формат требует строку заголовков.")
        if active_mode == "list" and list_col is None:
            other = [i for i in range(len(names)) if i != id_col]
            if len(other) != 1:
                raise ValueError("Для списка в ячейке нужен столбец 'Товары' или 'Items'.")
            list_col = other[0]
        for row_no, row in enumerate(values, start=1):
            identifier = ((row[id_col].strip() if id_col < len(row) else "")
                          if id_col is not None else "") or f"T{row_no}"
            if active_mode == "matrix":
                invalid = [names[i] for i in range(len(names)) if i != id_col
                           and not _binary(row[i] if i < len(row) else "")]
                if invalid:
                    raise ValueError(f"Строка {row_no}: не 0/1 в столбцах {', '.join(invalid)}")
                basket = {raw[0][i].strip() for i in range(len(names)) if i != id_col
                          and i < len(row) and _positive(row[i])}
            elif active_mode == "list":
                basket = set(_split_items(row[list_col])) if list_col < len(row) else set()
            else:
                basket = set()
                for i, cell in enumerate(row):
                    if i != id_col:
                        basket.update(_split_items(cell))
            
            unique_id = identifier
            duplicate = 2
            while unique_id in records:
                unique_id = f"{identifier} ({duplicate})"
                duplicate += 1
            records[unique_id] = basket

    if not records:
        raise ValueError("В CSV не найдены транзакции.")
    if not any(records.values()):
        raise ValueError("Не обнаружены товары. Проверьте формат CSV.")
    return Dataset(path.name, tuple(records.keys()),
                   tuple(frozenset(v) for v in records.values()),
                   f"Файл: {path.resolve()} · формат: {MODES[active_mode]}")


def canonical(items: Iterable[str]) -> tuple[str, ...]:
    return tuple(sorted(items, key=lambda x: (x.casefold(), x)))


@dataclass(frozen=True)
class Itemset:
    items: tuple[str, ...]
    count: int
    support: float

    @property
    def k(self) -> int:
        return len(self.items)


@dataclass(frozen=True)
class Rule:
    lhs: tuple[str, ...]
    rhs: tuple[str, ...]
    count: int
    support: float
    confidence: float
    lift: float


@dataclass(eq=False)
class FPNode:
    """Узел FP-дерева. 'link' связывает узлы с одинаковым товаром."""
    item: str | None
    count: int
    parent: FPNode | None = field(default=None, repr=False)
    children: dict[str, FPNode] = field(default_factory=dict, repr=False)
    link: FPNode | None = field(default=None, repr=False)


@dataclass
class FPTree:
    root: FPNode
    frequencies: dict[str, int]  
    order: tuple[str, ...]      
    heads: dict[str, FPNode | None]
    node_count: int


@dataclass(frozen=True)
class MiningStep:
    suffix: tuple[str, ...]
    pattern: tuple[str, ...]
    count: int
    paths: tuple[tuple[tuple[str, ...], int], ...]
    conditional_items: tuple[tuple[str, int], ...]


@dataclass
class FPGrowthResult:
    data: Dataset
    support_min: float
    confidence_min: float
    lift_min: float
    max_k: int
    tree: FPTree | None
    frequent: dict[int, list[Itemset]]
    rules: list[Rule]
    considered_rules: int
    steps: list[MiningStep]

    @property
    def all_frequent(self) -> list[Itemset]:
        return [entry for k in sorted(self.frequent) for entry in self.frequent[k]]

    @property
    def frequent_count(self) -> int:
        return sum(map(len, self.frequent.values()))


@dataclass
class Comparison:
    manual: FPGrowthResult
    library_sets: dict[tuple[str, ...], Itemset] = field(default_factory=dict)
    library_rules: dict[tuple[tuple[str, ...], tuple[str, ...]], Rule] = field(default_factory=dict)
    error: str | None = None

    @property
    def manual_sets(self) -> dict[tuple[str, ...], Itemset]:
        return {s.items: s for s in self.manual.all_frequent}

    @property
    def manual_rules(self) -> dict[tuple[tuple[str, ...], tuple[str, ...]], Rule]:
        return {(r.lhs, r.rhs): r for r in self.manual.rules}

    @property
    def set_discrepancies(self) -> list[str]:
        if self.error:
            return []
        a, b = self.manual_sets, self.library_sets
        return [show_items(key) for key in sorted(a.keys() | b.keys())
                if key not in a or key not in b or abs(a[key].support-b[key].support) > 1e-8]

    @property
    def rule_discrepancies(self) -> list[str]:
        if self.error:
            return []
        a, b = self.manual_rules, self.library_rules
        return [show_items(key[0]) + " → " + show_items(key[1]) for key in sorted(a.keys() | b.keys())
                if key not in a or key not in b or any(abs(x-y) > 1e-8 for x, y in zip(
                    (a[key].support, a[key].confidence, a[key].lift),
                    (b[key].support, b[key].confidence, b[key].lift)))]


def validate_thresholds(support: float, confidence: float, lift: float, max_k: int):
    if not math.isfinite(support) or not 0 <= support <= 1:
        raise ValueError("Min support должен быть от 0 до 1.")
    if not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("Min confidence должен быть от 0 до 1.")
    if not math.isfinite(lift) or lift < 0:
        raise ValueError("Min lift должен быть конечным числом не меньше 0.")
    if not 1 <= max_k <= 20:
        raise ValueError("Максимальный размер набора: от 1 до 20.")


def build_fp_tree(weighted_baskets: Iterable[tuple[Iterable[str], int]], min_count: int) -> FPTree | None:
    """ШАГИ 1–4 FP-Growth: частоты, сортировка, дерево, header table."""
    baskets = [(canonical(set(items)), int(weight)) for items, weight in weighted_baskets if weight > 0]

    # ШАГ 1. Подсчитываем частоту каждого товара (с учётом весов условных путей).
    frequencies: Counter[str] = Counter()
    for basket, weight in baskets:
        for item in basket:
            frequencies[item] += weight

    # ШАГ 2. Удаляем товары ниже min_support; сортируем: частота ↓, название ↑.
    frequencies = Counter({item: cnt for item, cnt in frequencies.items() if cnt >= min_count})
    if not frequencies:
        return None
    order = tuple(sorted(frequencies, key=lambda x: (-frequencies[x], x.casefold(), x)))
    rank = {item: i for i, item in enumerate(order)}

    # ШАГ 3. Строим дерево общих префиксов и накапливаем счётчики узлов.
    root = FPNode(None, 0)
    heads: dict[str, FPNode | None] = {item: None for item in order}
    tails: dict[str, FPNode | None] = {item: None for item in order}
    node_count = 1
    for basket, weight in baskets:
        filtered = sorted((x for x in basket if x in frequencies), key=lambda x: rank[x])
        parent = root
        for item in filtered:
            child = parent.children.get(item)
            if child is None:
                child = FPNode(item=item, count=0, parent=parent)
                parent.children[item] = child
                node_count += 1
                if node_count > MAX_TREE_NODES:
                    raise ValueError("FP-дерево слишком велико. Повышайте min support.")
                # ШАГ 4. Обновляем цепочку узлов одинакового товара (node-links).
                if tails[item] is None:
                    heads[item] = child
                else:
                    tails[item].link = child
                tails[item] = child
            child.count += weight
            parent = child
    return FPTree(root, dict(frequencies), order, heads, node_count)


def conditional_pattern_base(tree: FPTree, item: str) -> list[tuple[tuple[str, ...], int]]:
    """ШАГ 5. Из header table получаем префиксные пути к товару с их весами."""
    paths: list[tuple[tuple[str, ...], int]] = []
    node = tree.heads.get(item)
    while node is not None:
        ancestors: list[str] = []
        parent = node.parent
        while parent is not None and parent.item is not None:
            ancestors.append(parent.item)
            parent = parent.parent
        if ancestors:
            paths.append((tuple(reversed(ancestors)), node.count))
        node = node.link
    return paths


def make_rules(frequent: dict[int, list[Itemset]], n: int,
               confidence_min: float, lift_min: float) -> tuple[list[Rule], int]:
    """ШАГ 8. Из частых наборов строим все A → B и отбираем по confidence/lift."""
    counts = {entry.items: entry.count for rows in frequent.values() for entry in rows}
    result: list[Rule] = []
    considered = 0
    for k in sorted(frequent):
        if k < 2:
            continue
        for pattern in frequent[k]:
            for lhs_size in range(1, k):
                for lhs in itertools.combinations(pattern.items, lhs_size):
                    considered += 1
                    if considered > MAX_RULES:
                        raise ValueError("Слишком много правил. Повышайте support или уменьшайте размер набора.")
                    lhs_set = set(lhs)
                    rhs = canonical(x for x in pattern.items if x not in lhs_set)
                    lhs_count, rhs_count = counts[lhs], counts[rhs]
                    conf = pattern.count / lhs_count
                    lift = conf / (rhs_count / n)
                    if conf + 1e-12 >= confidence_min and lift + 1e-12 >= lift_min:
                        result.append(Rule(lhs, rhs, pattern.count, pattern.count / n, conf, lift))
    result.sort(key=lambda r: (-r.confidence, -r.lift, -r.support, r.lhs, r.rhs))
    return result, considered


def manual_fpgrowth(data: Dataset, support_min: float = .5, confidence_min: float = .7,
                    lift_min: float = 1., max_k: int = 6) -> FPGrowthResult:
    """Рекурсивный FP-Growth. Здесь НЕТ Apriori join/prune и генерации кандидатов Ck."""
    validate_thresholds(support_min, confidence_min, lift_min, max_k)
    n = len(data.transactions)
    if len(data.items) > 2000:
        raise ValueError("Слишком много уникальных товаров (>2000).")
    # ШАГ 1. Переводим относительный support в минимальное число транзакций.
    # При min_support=0 не включаем наборы, встретившиеся 0 раз.
    min_count = max(1, math.ceil(n * support_min - 1e-12))

    # ШАГИ 2–4. Первое FP-дерево для всех транзакций, каждая имеет вес 1.
    tree = build_fp_tree(((basket, 1) for basket in data.transactions), min_count)
    found: dict[tuple[str, ...], int] = {}
    steps: list[MiningStep] = []

    def mine(current: FPTree, suffix: tuple[str, ...]):
        # ШАГ 5. Идём по таблице заголовков снизу вверх: от редких товаров к частым.
        for item in reversed(current.order):
            new_pattern = canonical((*suffix, item))
            if len(new_pattern) > max_k:
                continue
            count = current.frequencies[item]
            if new_pattern in found and found[new_pattern] != count:
                raise AssertionError("Неоднозначная частота одного частого набора.")
            found[new_pattern] = count
            if len(found) > MAX_PATTERNS:
                raise ValueError("Слишком много частых наборов. Повышайте min support.")

            # ШАГ 6. Получаем условную базу шаблонов (conditional pattern base).
            paths = conditional_pattern_base(current, item)
            # ШАГ 7. Строим условное FP-дерево и рекурсивно расширяем суффикс.
            conditional = (build_fp_tree(paths, min_count)
                           if paths and len(new_pattern) < max_k else None)
            steps.append(MiningStep(suffix, new_pattern, count, tuple(paths),
                                    tuple((v, conditional.frequencies[v])
                                          for v in conditional.order) if conditional else ()))
            if conditional is not None:
                mine(conditional, new_pattern)

    if tree is not None:
        mine(tree, ())

    frequent: dict[int, list[Itemset]] = {}
    for pattern, count in found.items():
        frequent.setdefault(len(pattern), []).append(Itemset(pattern, count, count / n))
    for k in frequent:
        frequent[k].sort(key=lambda entry: (-entry.count, entry.items))

    # ШАГ 8. Генерация и фильтрация ассоциативных правил.
    rules, considered = make_rules(frequent, n, confidence_min, lift_min)
    return FPGrowthResult(data, support_min, confidence_min, lift_min, max_k,
                          tree, frequent, rules, considered, steps)


def library_fpgrowth(data: Dataset, support_min: float, confidence_min: float,
                     lift_min: float, max_k: int):
    """Библиотечный FP-Growth (mlxtend), без вызовов ручного алгоритма."""
    try:
        import pandas as pd
        from mlxtend.preprocessing import TransactionEncoder
        from mlxtend.frequent_patterns import fpgrowth, association_rules
    except ImportError as exc:
        raise ImportError("Для сравнения установите библиотеку: python3 -m pip install -r requirements.txt") from exc
    if len(data.transactions) * max(len(data.items), 1) > 5_000_000:
        raise ValueError("Слишком большая one-hot таблица для библиотечного варианта (>5 млн ячеек).")
    n = len(data.transactions)
    encoder = TransactionEncoder()
    matrix = encoder.fit([list(b) for b in data.transactions]).transform(
        [list(b) for b in data.transactions])
    frame = pd.DataFrame(matrix, columns=encoder.columns_, dtype=bool)
    # Применяем тот же min_count, что в ручной программе, исключая поддержку 0/0.
    min_count = max(1, math.ceil(n * support_min - 1e-12))
    library_df = fpgrowth(frame, min_support=min_count / n, use_colnames=True, max_len=max_k)
    sets: dict[tuple[str, ...], Itemset] = {}
    for _, row in library_df.iterrows():
        items = canonical(row["itemsets"])
        count = sum(set(items).issubset(b) for b in data.transactions)
        if count >= min_count:
            sets[items] = Itemset(items, count, count / n)
    rules: dict[tuple[tuple[str, ...], tuple[str, ...]], Rule] = {}
    if len(sets) >= 2 and any(len(key) >= 2 for key in sets):
        # Разные выпуски mlxtend имеют разные сигнатуры association_rules.
        # Генерацию правил выполняет именно mlxtend, фильтрация порогов общая.
        kwargs = {"metric": "confidence", "min_threshold": 0.0}
        if "num_itemsets" in inspect.signature(association_rules).parameters:
            kwargs["num_itemsets"] = n
        lib_rules = association_rules(library_df, **kwargs)
        for _, row in lib_rules.iterrows():
            lhs, rhs = canonical(row["antecedents"]), canonical(row["consequents"])
            conf, lift = float(row["confidence"]), float(row["lift"])
            if (not math.isfinite(conf) or not math.isfinite(lift)
                    or conf + 1e-12 < confidence_min or lift + 1e-12 < lift_min):
                continue
            count = sum(set(lhs + rhs).issubset(b) for b in data.transactions)
            rules[(lhs, rhs)] = Rule(lhs, rhs, count, count / n, conf, lift)
    return sets, rules


def run_comparison(data: Dataset, support_min: float = .5,
                   confidence_min: float = .7, lift_min: float = 1.,
                   max_k: int = 6) -> Comparison:
    manual = manual_fpgrowth(data, support_min, confidence_min, lift_min, max_k)
    try:
        lib_sets, lib_rules = library_fpgrowth(data, support_min, confidence_min, lift_min, max_k)
        return Comparison(manual, lib_sets, lib_rules)
    except (ImportError, ValueError) as exc:
        # Не подменяем библиотечный вариант ручным и не выдаём отсутствие за совпадение.
        return Comparison(manual, error=str(exc))


def fmt(value: float, places: int = 4) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def show_items(items: Iterable[str]) -> str:
    return "{" + ", ".join(items) + "}"


def show_rule(rule: Rule) -> str:
    return f"{show_items(rule.lhs)} → {show_items(rule.rhs)}"


def _parse_threshold(value: str, name: str) -> float:
    text = value.strip().replace(" ", "").replace(",", ".")
    try:
        if text.endswith("%") and name != "lift":
            return float(text[:-1]) / 100
        return float(text)
    except ValueError as exc:
        raise ValueError(f"Неверный порог {name}: {value!r}") from exc


def report(comp: Comparison) -> str:
    r = comp.manual
    lines = ["ПОИСК АССОЦИАТИВНЫХ ПРАВИЛ · FP-GROWTH", "=" * 66,
             f"Данные: {r.data.title}", r.data.description,
             f"Транзакций: {len(r.data.transactions)}. Уникальных товаров: {len(r.data.items)}.",
             f"Min support={fmt(r.support_min)}; confidence={fmt(r.confidence_min)}; "
             f"lift={fmt(r.lift_min)}; макс. размер={r.max_k}.", "",
             "РУЧНАЯ РЕАЛИЗАЦИЯ", f"Узлов FP-дерева: {r.tree.node_count if r.tree else 0}",
             f"Частых наборов: {r.frequent_count}; правил: {len(r.rules)}."]
    for k in range(1, max(3, max(r.frequent, default=0)) + 1):
        rows = r.frequent.get(k, [])
        lines.append(f"L{k}: {len(rows)} наборов")
        if k <= 3:
            lines.extend(f"  {show_items(s.items)}: {s.count}/{len(r.data.transactions)} = {fmt(s.support)}"
                         for s in rows)
    lines += ["", "ПРАВИЛА (ПЕРВЫЕ 20)"]
    lines.extend(f"  {show_rule(rule)}; support={fmt(rule.support)}, "
                 f"confidence={fmt(rule.confidence)}, lift={fmt(rule.lift)}" for rule in r.rules[:20])
    if not r.rules:
        lines.append("  Нет правил при установленных порогах.")
    lines.extend(["", "БИБЛИОТЕЧНАЯ РЕАЛИЗАЦИЯ · MLXTEND"])
    if comp.error:
        lines.append("Недоступна: " + comp.error)
    else:
        lines.extend([f"Частых наборов: {len(comp.library_sets)}; правил: {len(comp.library_rules)}.",
                      f"Различий в наборах: {len(comp.set_discrepancies)}.",
                      f"Различий в правилах и метриках: {len(comp.rule_discrepancies)}.",
                      "Результаты совпадают." if not comp.set_discrepancies and not comp.rule_discrepancies
                      else "Есть расхождения. Подробности на вкладке «Сравнение». "])
    return "\n".join(lines)


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox

    NAVY, BLUE, PALE, GREY, LIGHT = "#182E49", "#315D91", "#F3F6FA", "#63758A", "#E9EFF6"
    root = tk.Tk()
    root.title("Поиск ассоциативных правил · FP-Growth · лабораторная работа")
    root.geometry("1490x900")
    root.minsize(1060, 670)
    style = ttk.Style(root)
    if "clam" in style.theme_names():
        style.theme_use("clam")
    style.configure("TFrame", background=PALE)
    style.configure("TLabel", background=PALE, foreground=NAVY, font=("Arial", 10))
    style.configure("TButton", padding=(11, 7), font=("Arial", 10))
    style.configure("Accent.TButton", padding=(13, 8), background=BLUE, foreground="white",
                    font=("Arial", 10, "bold"))
    style.map("Accent.TButton", background=[("active", "#244A77")])
    style.configure("TNotebook", background=PALE)
    style.configure("TNotebook.Tab", padding=(12, 8), font=("Arial", 10))
    style.configure("Treeview", rowheight=28, font=("Arial", 10),
                    background="white", fieldbackground="white", foreground=NAVY)
    style.configure("Treeview.Heading", background=LIGHT, foreground=NAVY, font=("Arial", 10, "bold"))
    style.map("Treeview", background=[("selected", "#D2E4F5")], foreground=[("selected", NAVY)])

    outer = ttk.Frame(root, padding=14)
    outer.pack(fill="both", expand=True)
    banner = tk.Frame(outer, bg=NAVY, height=62)
    banner.pack(fill="x", pady=(0, 12))
    banner.pack_propagate(False)
    tk.Label(banner, text="ПОИСК АССОЦИАТИВНЫХ ПРАВИЛ · FP-GROWTH",
             font=("Arial", 16, "bold"), fg="white", bg=NAVY).pack(side="left", padx=19, pady=17)
    tk.Label(banner, text="РУЧНОЙ / БИБЛИОТЕЧНЫЙ",
             font=("Arial", 10), bg=NAVY, fg="#BDD5EA").pack(side="right", padx=22)

    source: Path | None = None
    current: Comparison | None = None
    path_var = tk.StringVar(value="Покупки в магазине (встроенный)")
    mode_var = tk.StringVar(value="auto")
    support_var = tk.StringVar(value="0,50")
    confidence_var = tk.StringVar(value="0,70")
    lift_var = tk.StringVar(value="1,00")
    max_var = tk.StringVar(value="6")
    tree_var = tk.StringVar(value="40")
    status_var = tk.StringVar(value="Готово")
    stats_var = tk.StringVar(value="")

    row1 = ttk.Frame(outer)
    row1.pack(fill="x", pady=(0, 8))
    ttk.Label(row1, text="Набор данных:").pack(side="left", padx=(3, 6))
    ttk.Entry(row1, textvariable=path_var, state="readonly", width=45).pack(
        side="left", fill="x", expand=True, padx=(0, 7))

    row2 = ttk.Frame(outer)
    row2.pack(fill="x", pady=(0, 12))
    for title, variable in (("Min support:", support_var),
                            ("Min confidence:", confidence_var), ("Min lift:", lift_var)):
        ttk.Label(row2, text=title).pack(side="left", padx=(4, 4))
        ttk.Entry(row2, textvariable=variable, width=8).pack(side="left", padx=(0, 14))
    ttk.Label(row2, text="Макс. размер:").pack(side="left", padx=(2, 4))
    ttk.Spinbox(row2, from_=1, to=20, textvariable=max_var, width=5).pack(side="left", padx=(0, 14))

    body = ttk.Frame(outer)
    body.pack(fill="both", expand=True)
    sidebar = ttk.Frame(body, width=252)
    sidebar.pack(side="left", fill="y", padx=(0, 12))
    sidebar.pack_propagate(False)
    panel = ttk.Frame(body)
    panel.pack(side="left", fill="both", expand=True)
    ttk.Label(sidebar, text="НАБОРЫ ДАННЫХ", font=("Arial", 11, "bold")).pack(
        anchor="w", pady=(2, 9))
    ttk.Label(sidebar, text="Пример покупок встроен. Также можно загрузить собственный CSV.",
              wraplength=239, foreground=GREY, justify="left").pack(anchor="w", pady=(0, 11))

    ttk.Button(sidebar, text="Покупки в магазине", command=lambda: use_store()).pack(fill="x", pady=(1, 6))
    ttk.Button(sidebar, text="Открыть свой CSV…", command=lambda: open_csv()).pack(fill="x")
    ttk.Label(sidebar, text="РЕАЛИЗАЦИИ", font=("Arial", 11, "bold")).pack(anchor="w", pady=(20, 9))
    ttk.Label(sidebar, text="Ручная: FP-дерево, header table, условные базы, рекурсивный FP-Growth.\n\n"
              "Библиотечная: mlxtend.fpgrowth и mlxtend.association_rules.\n\n"
              "Обе работают с одинаковыми транзакциями и порогами.",
              wraplength=239, foreground=GREY, justify="left").pack(anchor="w")
    ttk.Label(sidebar, text="ПОРОГИ", font=("Arial", 11, "bold")).pack(anchor="w", pady=(20, 9))
    ttk.Label(sidebar, text="Support: доля транзакций с набором.\n\n"
              "Confidence: P(B | A).\n\n"
              "Lift: confidence(A → B) / support(B).\n\n"
              "Ввод: 0,5 или 0.5; проценты тоже допустимы для support/confidence.",
              wraplength=239, foreground=GREY, justify="left").pack(anchor="w")
    ttk.Label(sidebar, textvariable=status_var, foreground=GREY, wraplength=239,
              justify="left").pack(side="bottom", fill="x", pady=(15, 7))

    notebook = ttk.Notebook(panel)
    notebook.pack(fill="both", expand=True)
    pages = {}
    for key, title in (("data", "Транзакции"), ("sets", "Частые наборы"),
                       ("fp", "FP-дерево"), ("steps", "Условные базы"),
                       ("rules", "Правила"), ("rule_tree", "Дерево правил"),
                       ("compare", "Сравнение"), ("summary", "Итоги")):
        tab = ttk.Frame(notebook, padding=9)
        pages[key] = tab
        notebook.add(tab, text=title)

    def table(parent, columns, titles, widths, tree=False):
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True)
        view = ttk.Treeview(frame, columns=columns, show="tree headings" if tree else "headings",
                            selectmode="browse")
        if tree:
            view.heading("#0", text="Путь в FP-дереве")
            view.column("#0", width=415, minwidth=165, stretch=True)
        for col, title, width in zip(columns, titles, widths):
            view.heading(col, text=title)
            view.column(col, width=width, minwidth=55, stretch=True,
                        anchor="center" if col not in {"items", "lhs", "rhs", "pattern"} else "w")
        view.grid(row=0, column=0, sticky="nsew")
        yscroll = ttk.Scrollbar(frame, orient="vertical", command=view.yview)
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll = ttk.Scrollbar(frame, orient="horizontal", command=view.xview)
        xscroll.grid(row=1, column=0, sticky="ew")
        view.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return view

    def info_label(page, default=""):
        var = tk.StringVar(value=default)
        ttk.Label(page, textvariable=var, foreground=GREY, wraplength=1080,
                  justify="left").pack(anchor="w", pady=(0, 8))
        return var

    data_info = info_label(pages["data"])
    data_table = table(pages["data"], ("id", "items", "count"),
                       ("Транзакция", "Товары", "Количество"), (130, 750, 110))

    sets_info = info_label(pages["sets"], "Частые наборы, сгруппированные по размеру.")
    set_tabs = ttk.Notebook(pages["sets"])
    set_tabs.pack(fill="both", expand=True)
    set_tables = {}
    set_counts = {}
    for key, title in (("1", "L1 · 1 элемент"), ("2", "L2 · 2 элемента"),
                       ("3", "L3 · 3 элемента")):
        page = ttk.Frame(set_tabs, padding=4)
        set_tabs.add(page, text=title)
        set_counts[key] = info_label(page)
        set_tables[key] = table(page, ("n", "items", "count", "support"),
                                ("№", "Частый набор", "Транзакций", "Support"),
                                (60, 720, 120, 110))

    fp_info = info_label(pages["fp"], "FP-дерево: общие префиксы транзакций; число у узла = частота пути.")
    fp_table = table(pages["fp"], ("count", "depth"), ("Счётчик", "Глубина"),
                     (120, 105), tree=True)
    fp_table.column("count", stretch=False)
    fp_table.column("depth", stretch=False)

    steps_info = info_label(pages["steps"])
    steps_table = table(pages["steps"], ("n", "pattern", "count", "base", "conditional"),
                        ("№", "Полученный набор", "Частота", "Условная база (пути × вес)",
                         "Частые товары условного дерева"),
                        (55, 270, 85, 410, 285))

    rules_info = info_label(pages["rules"])
    rules_table = table(pages["rules"], ("n", "lhs", "rhs", "support", "confidence", "lift"),
                        ("№", "Если A", "То B", "Support", "Confidence", "Lift"),
                        (55, 290, 290, 105, 105, 90))
    rules_table.tag_configure("lift_positive", foreground="#175B3F")

    tree_controls = ttk.Frame(pages["rule_tree"])
    tree_controls.pack(fill="x", pady=(0, 8))
    ttk.Label(tree_controls, text="Показать первых правил:").pack(side="left", padx=(0, 7))
    tree_choice = ttk.Combobox(tree_controls, textvariable=tree_var, state="readonly", width=7,
                                values=("10", "20", "40", "80"))
    tree_choice.pack(side="left")
    ttk.Label(tree_controls, text="  Схема A → B, не FP-дерево.",
              foreground=GREY).pack(side="left", padx=12)
    tree_wrap = ttk.Frame(pages["rule_tree"])
    tree_wrap.pack(fill="both", expand=True)
    canvas = tk.Canvas(tree_wrap, background="white", highlightthickness=0)
    canvas.grid(row=0, column=0, sticky="nsew")
    tree_y = ttk.Scrollbar(tree_wrap, orient="vertical", command=canvas.yview)
    tree_y.grid(row=0, column=1, sticky="ns")
    tree_x = ttk.Scrollbar(tree_wrap, orient="horizontal", command=canvas.xview)
    tree_x.grid(row=1, column=0, sticky="ew")
    canvas.configure(yscrollcommand=tree_y.set, xscrollcommand=tree_x.set)
    tree_wrap.rowconfigure(0, weight=1)
    tree_wrap.columnconfigure(0, weight=1)
    canvas.bind("<MouseWheel>", lambda e: canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))

    comparison_info = info_label(pages["compare"])
    compare_tabs = ttk.Notebook(pages["compare"])
    compare_tabs.pack(fill="both", expand=True)
    compare_sets_tab = ttk.Frame(compare_tabs, padding=4)
    compare_rules_tab = ttk.Frame(compare_tabs, padding=4)
    compare_tabs.add(compare_sets_tab, text="Сравнение наборов")
    compare_tabs.add(compare_rules_tab, text="Сравнение правил")
    csets_table = table(compare_sets_tab,
                        ("k", "item", "manual", "lib", "status"),
                        ("Lk", "Набор", "Ручн. support", "Библ. support", "Сравнение"),
                        (55, 500, 135, 135, 155))
    crules_table = table(compare_rules_tab,
                         ("rule", "manual", "lib", "status"),
                         ("Ассоциативное правило", "Ручн. (s / c / l)",
                          "Библ. (s / c / l)", "Сравнение"),
                         (445, 250, 250, 145))
    for v in (csets_table, crules_table):
        v.tag_configure("different", foreground="#9B3D3D")
        v.tag_configure("same", foreground="#175B3F")

    summary_frame = ttk.Frame(pages["summary"])
    summary_frame.pack(fill="both", expand=True)
    summary_text = tk.Text(summary_frame, font=("Consolas", 11), bg="white", fg=NAVY,
                           wrap="none", padx=15, pady=13, state="disabled")
    summary_text.grid(row=0, column=0, sticky="nsew")
    summary_y = ttk.Scrollbar(summary_frame, command=summary_text.yview)
    summary_y.grid(row=0, column=1, sticky="ns")
    summary_x = ttk.Scrollbar(summary_frame, orient="horizontal", command=summary_text.xview)
    summary_x.grid(row=1, column=0, sticky="ew")
    summary_text.configure(yscrollcommand=summary_y.set, xscrollcommand=summary_x.set)
    summary_frame.columnconfigure(0, weight=1)
    summary_frame.rowconfigure(0, weight=1)

    def clear(view):
        children = view.get_children()
        if children:
            view.delete(*children)

    def set_text(value):
        summary_text.configure(state="normal")
        summary_text.delete("1.0", "end")
        summary_text.insert("1.0", value)
        summary_text.configure(state="disabled")

    def rect(x1, y1, x2, y2, fill, outline):
        canvas.create_rectangle(x1, y1, x2, y2, fill=fill, outline=outline, width=1.6)

    def draw_rule_tree(*_):
        canvas.delete("all")
        if current is None:
            return
        rules = current.manual.rules[:int(tree_var.get())]
        if not rules:
            canvas.create_text(35, 40, anchor="nw", text="Нет правил при указанных порогах.",
                               fill=NAVY, font=("Arial", 12))
            return
        grouped: OrderedDict[tuple[str, ...], list[Rule]] = OrderedDict()
        for rule in rules:
            grouped.setdefault(rule.lhs, []).append(rule)
        y = 65
        centers = []
        leaves = []
        for lhs, subset in grouped.items():
            ys = [y + 70 * i for i in range(len(subset))]
            centers.append((lhs, (ys[0] + ys[-1]) / 2))
            leaves.extend(zip(subset, ys))
            y = ys[-1] + 104
        canvas.create_line(200, 64, 264, 64, fill="#7894B0", width=2)
        canvas.create_line(264, 64, 264, centers[-1][1], fill="#7894B0", width=2)
        rect(15, 34, 200, 94, "#E8EFF9", "#6482A6")
        canvas.create_text(107, 64, text=f"Правила FP-Growth\n{len(rules)} из {len(current.manual.rules)}",
                           fill=NAVY, justify="center", font=("Arial", 10, "bold"))
        for lhs, center in centers:
            canvas.create_line(264, center, 320, center, fill="#7894B0", width=2)
            rect(320, center-31, 605, center+31, "#E4EFFB", "#4F7FAF")
            canvas.create_text(462, center, text="A: " + ", ".join(lhs),
                               width=268, justify="center", fill=NAVY, font=("Arial", 10, "bold"))
            ys = [yy for rr, yy in leaves if rr.lhs == lhs]
            canvas.create_line(605, center, 672, center, fill="#7894B0", width=2)
            if len(ys) > 1:
                canvas.create_line(672, ys[0], 672, ys[-1], fill="#7894B0", width=2)
        for rule, yy in leaves:
            canvas.create_line(672, yy, 714, yy, fill="#7894B0", width=2)
            rect(714, yy-27, 1150, yy+27, "#E7F4EC", "#5A9B75")
            canvas.create_text(726, yy-11, anchor="w", width=413,
                               text="B: " + ", ".join(rule.rhs),
                               fill=NAVY, font=("Arial", 10, "bold"))
            canvas.create_text(726, yy+12, anchor="w",
                               text=f"support {fmt(rule.support)}  |  confidence {fmt(rule.confidence)}  |  lift {fmt(rule.lift)}",
                               fill=GREY, font=("Arial", 9))
        canvas.configure(scrollregion=(0, 0, 1190, max(y + 40, 450)))
        canvas.xview_moveto(0)
        canvas.yview_moveto(0)

    tree_choice.bind("<<ComboboxSelected>>", draw_rule_tree)

    def update_view(comp: Comparison):
        nonlocal current
        current = comp
        res = comp.manual
        clear(data_table)
        data_info.set(f"{res.data.description}  |  Транзакций: {len(res.data.transactions)}; "
                      f"различных товаров: {len(res.data.items)}. Пустые покупки учитываются в support.")
        for tid, basket in zip(res.data.ids, res.data.transactions):
            data_table.insert("", "end", values=(tid, ", ".join(canonical(basket)), len(basket)))

        for view in set_tables.values():
            clear(view)
        for k, level in res.frequent.items():
            if k > 3:
                continue  # В интерфейсе показываем только L1, L2 и L3.
            for i, item in enumerate(level, 1):
                set_tables[str(k)].insert("", "end", values=(i, show_items(item.items),
                                                           item.count, fmt(item.support)))
        for key, label in set_counts.items():
            label.set(f"Найдено частых наборов: {len(res.frequent.get(int(key), []))}")
        sets_info.set(f"Частые наборы: {res.frequent_count}. Алгоритм FP-Growth не генерирует кандидатов Ck, "
                      "как Apriori, а извлекает наборы через условные FP-деревья.")

        clear(fp_table)
        if res.tree:
            fp_info.set(f"Основное FP-дерево · узлов: {res.tree.node_count}. "
                        "Header table: " + " · ".join(f"{item}: {res.tree.frequencies[item]}"
                                                     for item in res.tree.order))
            base = fp_table.insert("", "end", text="∅ КОРЕНЬ", values=("—", "0"), open=True)
            def add_node(parent_id, node, depth):
                children = sorted(node.children.values(),
                                  key=lambda child: res.tree.order.index(child.item))
                for child in children:
                    node_id = fp_table.insert(parent_id, "end", text=child.item,
                                              values=(child.count, depth), open=depth < 3)
                    add_node(node_id, child, depth+1)
            add_node(base, res.tree.root, 1)
        else:
            fp_info.set("Частых товаров нет: пустое FP-дерево при установленном support.")

        clear(steps_table)
        for i, step in enumerate(res.steps, 1):
            base_text = "; ".join(f"{','.join(path)} × {weight}" for path, weight in step.paths) or "∅"
            cond_text = "; ".join(f"{item}: {count}" for item, count in step.conditional_items) or "∅"
            steps_table.insert("", "end", values=(i, show_items(step.pattern), step.count,
                                                  base_text, cond_text))
        steps_info.set(f"Рекурсивно обработано {len(res.steps)} шаблонов. "
                       "Для каждого показаны его условная база (префиксные пути × вес) "
                       "и частоты в следующем условном FP-дереве.")

        clear(rules_table)
        for i, rule in enumerate(res.rules, 1):
            tag = "lift_positive" if rule.lift > 1 + 1e-9 else ""
            rules_table.insert("", "end", tags=(tag,), values=(i, show_items(rule.lhs),
                            show_items(rule.rhs), fmt(rule.support),
                            fmt(rule.confidence), fmt(rule.lift)))
        rules_info.set(f"Ручной FP-Growth: {len(res.rules)} правил из {res.considered_rules} "
                       "проверенных. Пороговые значения применены ко всем правилам.")
        draw_rule_tree()

        clear(csets_table)
        clear(crules_table)
        if comp.error:
            comparison_info.set("Библиотечный вариант недоступен: " + comp.error +
                                ". Ручной расчёт выполнен полностью.")
        else:
            md, ld = comp.manual_sets, comp.library_sets
            rd, lr = comp.manual_rules, comp.library_rules
            comparison_info.set(f"Ручная реализация: {len(md)} наборов, {len(rd)} правил. "
                                f"mlxtend: {len(ld)} наборов, {len(lr)} правил. "
                                f"Расхождений: {len(comp.set_discrepancies)} по наборам, "
                                f"{len(comp.rule_discrepancies)} по правилам.")
            for key in sorted(md.keys() | ld.keys(), key=lambda x: (len(x), x)):
                a, b = md.get(key), ld.get(key)
                same = a is not None and b is not None and abs(a.support-b.support) <= 1e-8
                csets_table.insert("", "end", tags=("same" if same else "different",),
                                   values=(len(key), show_items(key),
                                           fmt(a.support) if a else "—",
                                           fmt(b.support) if b else "—",
                                           "Совпадает" if same else "РАСХОЖДЕНИЕ"))
            for key in sorted(rd.keys() | lr.keys()):
                a, b = rd.get(key), lr.get(key)
                same = (a is not None and b is not None and
                        all(abs(x-y) <= 1e-8 for x, y in zip(
                            (a.support, a.confidence, a.lift),
                            (b.support, b.confidence, b.lift))))
                def metrics(r):
                    return " / ".join(fmt(v) for v in (r.support, r.confidence, r.lift)) if r else "—"
                crules_table.insert("", "end", tags=("same" if same else "different",),
                                    values=(show_items(key[0]) + " → " + show_items(key[1]),
                                            metrics(a), metrics(b),
                                            "Совпадает" if same else "РАСХОЖДЕНИЕ"))
        set_text(report(comp))
        stats_var.set(f"Транзакции: {len(res.data.transactions)}  |  FP-дерево: "
                      f"{res.tree.node_count if res.tree else 0} узлов  |  "
                      f"Частые наборы: {res.frequent_count}  |  Правила: {len(res.rules)}  |  "
                      f"Библиотека: {'недоступна' if comp.error else 'сравнение выполнено'}")
        status_var.set("Рассчитан набор: " + res.data.title)

    def calculate() -> bool:
        try:
            data = store_dataset() if source is None else load_csv_transactions(source, mode_var.get())
            comp = run_comparison(data, _parse_threshold(support_var.get(), "support"),
                                  _parse_threshold(confidence_var.get(), "confidence"),
                                  _parse_threshold(lift_var.get(), "lift"), int(max_var.get()))
            update_view(comp)
            return True
        except (ValueError, OSError, OverflowError, RecursionError) as exc:
            messagebox.showerror("Ошибка FP-Growth", str(exc), parent=root)
            status_var.set("Ошибка: " + str(exc))
            return False

    def use_store():
        nonlocal source
        source = None
        path_var.set("Покупки в магазине (встроенный)")
        mode_var.set("auto")
        support_var.set("0,50")
        confidence_var.set("0,70")
        lift_var.set("1,00")
        calculate()

    def open_csv():
        nonlocal source
        choice = filedialog.askopenfilename(parent=root, title="Загрузить транзакции",
                   filetypes=[("CSV и текстовые таблицы", "*.csv *.tsv *.txt"), ("Все файлы", "*.*")])
        if not choice:
            return
        old_source, old_title = source, path_var.get()
        source = Path(choice)
        path_var.set(str(source))
        if not calculate():
            source = old_source
            path_var.set(old_title)

    ttk.Button(row1, text="Покупки в магазине", command=use_store).pack(side="left", padx=(0, 6))
    ttk.Button(row1, text="Загрузить CSV…", command=open_csv).pack(side="left", padx=(0, 6))
    ttk.Label(row1, text="Формат:").pack(side="left", padx=(10, 5))
    mode_display = tk.StringVar(value="Авто")
    mode_box = ttk.Combobox(row1, textvariable=mode_display, state="readonly", width=21,
                             values=tuple(MODES.values()))
    mode_box.pack(side="left")
    def on_mode(_):
        mode_var.set(next(k for k, v in MODES.items() if v == mode_display.get()))
        calculate()
    mode_box.bind("<<ComboboxSelected>>", on_mode)
    ttk.Button(row2, text="ПОСТРОИТЬ ПРАВИЛА И СРАВНИТЬ",
               style="Accent.TButton", command=calculate).pack(side="left", padx=(5, 0))

    ttk.Label(outer, textvariable=stats_var, font=("Arial", 10, "bold"),
              foreground=NAVY).pack(anchor="w", pady=(11, 2))
    use_store()
    root.mainloop()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Лабораторная: FP-Growth, ручной и mlxtend")
    p.add_argument("--no-gui", action="store_true", help="Выполнить расчёт в консоли")
    p.add_argument("--csv", type=Path, help="Путь к CSV")
    p.add_argument("--format", choices=MODES, default="auto", help="Структура CSV")
    p.add_argument("--support", default="0.5", help="Минимальная поддержка")
    p.add_argument("--confidence", default="0.7", help="Минимальная достоверность")
    p.add_argument("--lift", default="1", help="Минимальный lift")
    p.add_argument("--max-k", type=int, default=6, help="Максимальный размер частого набора")
    args = p.parse_args(argv)
    if not args.no_gui and args.csv is None:
        try:
            run_gui()
            return 0
        except ImportError as exc:
            print(f"Ошибка tkinter: {exc}", file=sys.stderr)
            return 1
    try:
        data = load_csv_transactions(args.csv, args.format) if args.csv else store_dataset()
        comp = run_comparison(data, _parse_threshold(args.support, "support"),
                              _parse_threshold(args.confidence, "confidence"),
                              _parse_threshold(args.lift, "lift"), args.max_k)
        print(report(comp))
        return 0 if not comp.error else 2
    except (ValueError, OSError) as exc:
        print("Ошибка:", exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
