# ============================================================
# Данные для ЛР4 (Apriori): учебный набор и собственный датасет
# ============================================================

import csv
from collections import Counter
from pathlib import Path

FOLDER = Path(__file__).resolve().parent

# Учебный набор: 4 покупки, 6 товаров.
TOY = [
    ["Хлеб", "Вода", "Молоко"],
    ["Масло", "Вода", "Орехи"],
    ["Масло", "Хлеб", "Шоколад", "Вода", "Орехи"],
    ["Масло", "Орехи", "Молоко"],
]

# Собственный датасет — «Grocery Products Purchase»:
# широкая таблица: заголовок Product 1 … Product 32, каждая строка — чек,
# товары в столбцах, пустые ячейки = запятые подряд.
# (M. Hahsler, K. Hornik, T. Reutterer, 2006; пакет arules для R, Kaggle.)
GROCERIES_FILE = "Grocery Products Purchase.csv"


def load_groceries():
    """
    Чтение и предварительная обработка чеков из «широкого» CSV.

    Проверки и исправления:
      - заголовок (Product 1 … Product 32) — пропускается;
      - пустые ячейки (запятые подряд) — игнорируются;
      - пробелы по краям названий — удаляются;
      - разный регистр («Milk»/«milk») — приводится к нижнему регистру;
      - повтор товара внутри чека — оставляется один раз (Apriori учитывает
        факт наличия, а не количество);
      - одинаковые чеки разных покупателей — не ошибка, только считаются.

    Возвращает (список транзакций, журнал предобработки, частоты товаров).
    """
    path = FOLDER / GROCERIES_FILE
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        rows = [row for row in reader if any(cell.strip() for cell in row)]

    log = [f"Файл {GROCERIES_FILE}: {len(rows)} строк данных (одна строка — один чек).",
           f"Столбцов в заголовке: {len(header) if header else 0} "
           f"(Product 1 … Product {len(header) if header else 0})."]

    spaces = sum(1 for row in rows for cell in row if cell and cell != cell.strip())
    blank_cells = sum(1 for row in rows for cell in row if not cell.strip())
    variants = {}
    for row in rows:
        for cell in row:
            item = cell.strip()
            if item:
                variants.setdefault(item.lower(), set()).add(item)
    case_conflicts = sum(1 for v in variants.values() if len(v) > 1)

    transactions, repeated = [], 0
    for row in rows:
        items = [cell.strip().lower() for cell in row if cell.strip()]
        if not items:
            continue
        if len(items) != len(set(items)):
            repeated += 1
        transactions.append(sorted(set(items)))

    log.append(f"Пустых ячеек между запятыми: {blank_cells}.")
    log.append(f"Названий с лишними пробелами по краям: {spaces} — пробелы удалены.")
    log.append(f"Товаров с разным регистром: {case_conflicts}; все названия в нижнем регистре.")
    log.append(f"Чеков с повтором товара: {repeated} — повторы убраны.")
    identical = sum(c - 1 for c in Counter(tuple(t) for t in transactions).values() if c > 1)
    log.append(f"Чеков, полностью совпадающих с другими: {identical} — оставлены (разные покупатели).")
    frequency = Counter(item for t in transactions for item in t)
    sizes = [len(t) for t in transactions]
    log.append(f"После обработки: {len(transactions)} чеков, {len(frequency)} разных товаров, "
               f"в среднем {sum(sizes) / len(sizes):.2f} товара в чеке (от {min(sizes)} до {max(sizes)}).")
    return transactions, log, frequency


def describe(transactions):
    """Характеристики набора транзакций."""
    items = {i for t in transactions for i in t}
    sizes = [len(set(t)) for t in transactions]
    return {"Транзакций": len(transactions), "Уникальных товаров": len(items),
            "Средний размер транзакции": sum(sizes) / len(sizes)}