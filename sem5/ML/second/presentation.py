"""Меню, таблицы и рисунки по оформлению лабораторной Степченкова."""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.patches import Ellipse
from scipy.stats import chi2

DECIMALS = 6
MAX_PRINT_OBJECTS = 30
MAX_POINT_LABELS = 40
PROGRAM_DIR = Path(__file__).resolve().parent
COLOR_M1 = "#0f766e"
COLOR_M2 = "#c2410c"
COLOR_M0 = "#4b5563"
COLOR_ERROR = "#111827"



def num(x, decimals=DECIMALS):
    """Число для печати: decimals знаков после запятой."""
    return f"{x:.{decimals}f}"


def print_title(text):
    """Заголовок шага алгоритма."""
    print("\n" + "-" * 70)
    print(text)
    print("-" * 70)


def print_matrix(name, matrix, row_names, col_names):
    """Печатает матрицу с подписями строк и столбцов."""
    print(f"\n{name}:")
    table = pd.DataFrame(matrix, index=row_names, columns=col_names)
    print(table.to_string(float_format=lambda v: num(v)))


def formula_text(coefficients, constant=None, decimals=DECIMALS):
    """Линейная функция текстом: «0,156720·x1 + 3,594781·x2 − 1,291500·x3»."""
    parts = [] if constant is None else [num(constant, decimals)]
    for j, value in enumerate(coefficients, start=1):
        if not parts:
            parts.append(f"{'−' if value < 0 else ''}{num(abs(value), decimals)}·x{j}")
        else:
            parts.append(f"{'−' if value < 0 else '+'} {num(abs(value), decimals)}·x{j}")
    return " ".join(parts)


def print_vector(name, values, names):
    """Печатает вектор-столбец с подписями признаков."""
    print(f"\n{name}:")
    for feature, value in zip(names, values):
        print(f"  {feature:<32} {num(value)}")


def read_csv_robust(path):
    """
    Читает CSV с автоопределением разделителя и кодировки.
    Пробуем кодировки: utf-8-sig (с BOM), utf-8, cp1251 (для Windows-файлов).
    """
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise FileNotFoundError(f"Файл не найден: {file_path}")

    errors = []
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return pd.read_csv(file_path, sep=None, engine="python", encoding=encoding)
        except Exception as exc:
            errors.append(f"{encoding}: {exc}")

    raise ValueError(
        "Не удалось прочитать CSV. Проверены utf-8-sig, utf-8 и cp1251.\n" + "\n".join(errors)
    )


def choose_csv_path():
    """
    Меню выбора CSV-файла.
    Показывает CSV-файлы из папки программы; 0 — ввести путь вручную,
    q — выход из программы (функция вернёт None).
    """
    csv_files = sorted(PROGRAM_DIR.glob("*.csv"), key=lambda p: (p.name != "enterprises.csv", p.name))

    print("\nCSV-файлы в папке программы:")
    print("  0: ввести путь к другому CSV-файлу")
    for i, file_path in enumerate(csv_files, start=1):
        print(f"  {i}: {file_path.name}")
    print("  q: выход")

    default = "1" if csv_files else "0"
    while True:
        raw = input(f"Номер файла [Enter = {default}]: ").strip().lower()
        if not raw:
            raw = default
        if raw in ("q", "й", "exit", "выход"):
            return None
        try:
            choice = int(raw)
        except ValueError:
            print("Введите номер файла или q для выхода.")
            continue

        if choice == 0:
            return input("\nВведите путь к CSV-файлу: ").strip().strip('"').strip("'")
        if 1 <= choice <= len(csv_files):
            return str(csv_files[choice - 1])

        print("Номер вне допустимого диапазона.")


def print_columns(columns, title):
    """Печатает список столбцов с номерами (для удобного выбора)."""
    print(f"\n{title}")
    for i, column in enumerate(columns, start=1):
        print(f"  {i}: {column}")


def choose_columns(available_columns, prompt, min_count=1, default_indices=None):
    """
    Спрашивает у пользователя номера столбцов через запятую.
    Пример ввода: "1,3,4"
    Возвращает список имён столбцов.
    """
    while True:
        raw = input(prompt).strip()

        if not raw and default_indices is not None:
            indices = default_indices
        else:
            try:
                indices = [int(x.strip()) for x in raw.split(",") if x.strip()]
            except ValueError:
                print("Нужно вводить номера столбцов через запятую.")
                continue

        # Удаляем повторы, сохраняя порядок
        unique_indices = []
        for idx in indices:
            if idx not in unique_indices:
                unique_indices.append(idx)
        indices = unique_indices

        if any(idx < 1 or idx > len(available_columns) for idx in indices):
            print("Есть номер столбца вне допустимого диапазона.")
            continue

        if len(indices) < min_count:
            print(f"Нужно выбрать минимум {min_count} признака(ов).")
            continue

        return [available_columns[idx - 1] for idx in indices]


def choose_one_column(columns, prompt, default_index):
    """Выбор одного столбца по номеру; 0 — «нет такого столбца»."""
    while True:
        raw = input(f"{prompt} [Enter = {default_index}]: ").strip()
        if not raw:
            choice = default_index
        else:
            try:
                choice = int(raw)
            except ValueError:
                print("Введите целое число.")
                continue
        if choice == 0:
            return None
        if 1 <= choice <= len(columns):
            return columns[choice - 1]
        print("Номер вне допустимого диапазона.")


def ask_yes_no(prompt, default=False):
    """Вопрос «да/нет». Enter — значение по умолчанию."""
    hint = "Y/n" if default else "y/N"
    while True:
        raw = input(f"{prompt} [{hint}]: ").strip().lower()
        if not raw:
            return default
        if raw in ("y", "yes", "д", "да"):
            return True
        if raw in ("n", "no", "н", "нет"):
            return False
        print("Ответьте y (да) или n (нет).")


def code_text(value):
    """Код группы как строка: 1.0 → "1", NaN → "" (чтобы 1 и 1.0 совпадали)."""
    if pd.isna(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def print_function_values(result, labels1, labels2):
    """Шаги 7–9: значения F по объектам обучающих подмножеств и константа F̄."""
    print_title("ШАГИ 7–9. Значения дискриминантной функции и константа дискриминации (с. 207)")
    print("F_i = A_1·x_i1 + A_2·x_i2 + ... + A_p·x_ip")
    for title, labels, values in (("M1", labels1, result["F1"]), ("M2", labels2, result["F2"])):
        print(f"\nПодмножество {title}:")
        rows = list(zip(labels, values))
        if len(rows) > MAX_PRINT_OBJECTS:
            half = MAX_PRINT_OBJECTS // 2
            shown = rows[:half] + [("…", None)] + rows[-half:]
        else:
            shown = rows
        for label, value in shown:
            print("  …" if value is None else f"  F({label}) = {num(value)}")

    print(f"\nШАГ 8. F̄(1) = {num(result['F_mean1'])},  F̄(2) = {num(result['F_mean2'])}")
    print(f"ШАГ 9. Константа дискриминации F̄ = (F̄(1) + F̄(2)) / 2 = "
          f"({num(result['F_mean1'])} + {num(result['F_mean2'])}) / 2 = {num(result['F_const'])}")
    # Разность F̄(1) − F̄(2) = (X̄1 − X̄2)ᵀ·Ŝ^(-1)·(X̄1 − X̄2) — квадрат
    # расстояния Махаланобиса между центроидами; она всегда > 0.
    print(f"F̄(1) − F̄(2) = {num(result['F_mean1'] - result['F_mean2'])} "
          "(квадрат расстояния Махаланобиса между центроидами M1 и M2)")


def print_m0_classification(result, labels0, true0):
    """ШАГ 10: таблица распределения объектов M0."""
    print_title("ШАГ 10. Распределение объектов M0 по подмножествам M1 и M2 (с. 207)")
    if result["m1_is_upper"]:
        print(f"F̄(1) > F̄(2), поэтому: F − F̄ > 0 → M1, F − F̄ < 0 → M2.")
    else:
        print(f"F̄(1) < F̄(2), поэтому: F − F̄ < 0 → M1, F − F̄ > 0 → M2.")

    if result["m"] == 0:
        print("\nВ подмножестве M0 нет объектов.")
        return

    table = pd.DataFrame({
        "Объект": labels0,
        "F": result["F0"],
        "F − F̄": result["F0"] - result["F_const"],
        "Отнесён к": [f"M{g}" for g in result["pred0"]],
    })
    if true0 is not None:
        table["Фактически"] = [f"M{g}" if g in (1, 2) else "?" for g in true0]
        table["Верно?"] = ["?" if g not in (1, 2) else ("да" if g == p else "НЕТ")
                          for g, p in zip(true0, result["pred0"])]
    if len(table) > MAX_PRINT_OBJECTS:
        # Длинную таблицу сокращаем: первые объекты и все ошибочно отнесённые
        shown = table.index < 15
        if "Верно?" in table:
            shown |= table["Верно?"] == "НЕТ"
        print(f"(объектов M0 {len(table)}: показаны первые 15 и все отнесённые неверно)")
        table = table[shown]
    print(table.to_string(index=False, formatters={"F": num, "F − F̄": num}))
    counts = pd.Series(result["pred0"]).value_counts()
    print(f"\nИтого: к M1 отнесено {int(counts.get(1, 0))}, к M2 — {int(counts.get(2, 0))}.")


def print_quality(result, true0):
    """
    ШАГ 11 (с. 207–208): качество распределения.
      — дискриминантная матрица: фактическая группа × группа по функции;
      — для M0, если фактическая группа известна, — проверка отнесения.
    """
    print_title("ШАГ 11. Оценка качества: дискриминантная матрица (с. 208)")
    print("Объекты обучающих подмножеств распределяются той же функцией, что и M0,\n"
          "и результат сравнивается с их фактической группой.")
    true_train = np.r_[np.ones(result["n1"], int), np.full(result["n2"], 2)]
    pred_train = np.r_[result["pred1"], result["pred2"]]
    matrix = pd.crosstab(pd.Series(true_train, name="Фактически"), pd.Series(pred_train, name="По функции"))
    matrix = matrix.reindex(index=[1, 2], columns=[1, 2], fill_value=0)
    matrix.index = ["M1", "M2"]
    matrix.columns = ["→ M1", "→ M2"]
    print("\nОбучающие подмножества:")
    print(matrix.to_string())
    correct = int((true_train == pred_train).sum())
    wrong = len(true_train) - correct
    print(f"Верно распределено: {correct} из {len(true_train)} ({100 * correct / len(true_train):.1f} %)")
    print(f"Ошибок: {wrong} из {len(true_train)} ({100 * wrong / len(true_train):.1f} %)")

    if true0 is not None and result["m"] > 0:
        known = np.isin(true0, (1, 2))
        if known.any():
            total = int(known.sum())
            ok = int((true0[known] == result["pred0"][known]).sum())
            print(f"\nПроверочная выборка M0 (фактическая группа известна): верно {ok} из {total} "
                  f"({100 * ok / total:.1f} %)")
            print(f"Ошибок на M0: {total - ok} из {total} ({100 * (total - ok) / total:.1f} %)")


def quality_criteria(result, X1, X2):
    """
    Критерии § 5.1.4 (с. 201–203) и § 5.3 (с. 209–210) по значениям F
    обучающих объектов (n = n_1 + n_2, q = 2):

      SS_x = SS_u + SS_e — общая, межгрупповая и внутригрупповая суммы
                            квадратов отклонений значений функции;
      η² = SS_u / SS_x  — коэффициент детерминации;
      λ  = SS_u / SS_e  — характеристика (собственное значение);
      η  = √(λ / (1 + λ)) — коэффициент канонической корреляции;
      F  = λ·(n − q)/(q − 1) — критерий Фишера;
      Λ  = 1 / (1 + λ)  — лямбда Уилкса (одна функция, с. 209);
      χ² = −(n − 1 − (p + q)/2)·ln Λ, ν = p·(q − 1) — значимость Λ (с. 210).

    Дополнительно — величины, которые SPSS печатает в примере 5.2:
      канонические (ненормированные) коэффициенты c = A / √(Aᵀ·Ŝ·A) и константа,
      стандартизированные коэффициенты c_j·√ŝ_jj (табл. 5.10),
      функции в центроидах групп (табл. 5.13),
      структурная матрица (табл. 5.11) — внутригрупповые корреляции признаков с функцией.
    Дискриминантные нагрузки по определению книги (с. 208) — парные коэффициенты
    корреляции значений функции и значений признаков.
    """
    n1, n2, p = result["n1"], result["n2"], result["p"]
    n, q = n1 + n2, 2
    F_all = np.r_[result["F1"], result["F2"]]
    F_mean_all = F_all.mean()

    ss_u = n1 * (result["F_mean1"] - F_mean_all) ** 2 + n2 * (result["F_mean2"] - F_mean_all) ** 2
    ss_e = ((result["F1"] - result["F_mean1"]) ** 2).sum() + ((result["F2"] - result["F_mean2"]) ** 2).sum()
    ss_x = ((F_all - F_mean_all) ** 2).sum()
    eta2 = ss_u / ss_x
    lam = ss_u / ss_e
    eta = np.sqrt(lam / (1 + lam))
    fisher = lam * (n - q) / (q - 1)
    wilks = 1 / (1 + lam)
    chi_sq = -(n - 1 - (p + q) / 2) * np.log(wilks)
    dof = p * (q - 1)
    p_value = float(chi2.sf(chi_sq, dof))

    S = result["S_pooled"]
    A = result["A"]
    c = A / np.sqrt(A @ S @ A)                        # внутригрупповая дисперсия функции = 1
    X_train = np.vstack([X1, X2])
    grand_mean = X_train.mean(axis=0)
    c0 = -c @ grand_mean                              # константа: среднее функции по всем объектам = 0
    std_coef = c * np.sqrt(np.diag(S))
    centroid1 = c @ (result["mean1"] - grand_mean)
    centroid2 = c @ (result["mean2"] - grand_mean)
    structure = (S @ c) / np.sqrt(np.diag(S))         # var функции внутри групп = 1
    loadings = np.array([np.corrcoef(X_train[:, j], F_all)[0, 1] if X_train[:, j].std() > 0 else 0.0
                         for j in range(p)])

    return {
        "ss_u": ss_u, "ss_e": ss_e, "ss_x": ss_x, "eta2": eta2, "lambda": lam, "eta": eta,
        "fisher": fisher, "wilks": wilks, "chi2": chi_sq, "dof": dof, "p_value": p_value,
        "canonical": c, "canonical_const": c0, "standardized": std_coef,
        "centroid1": centroid1, "centroid2": centroid2,
        "structure": structure, "loadings": loadings,
    }


def print_criteria(criteria, names):
    """Печать критериев качества и вклада признаков."""
    print_title("Критерии качества дискриминантной функции (§ 5.1.4, с. 201–203; § 5.3, с. 209–210)")
    print(f"SS_x = SS_u + SS_e:  {num(criteria['ss_x'], 4)} = {num(criteria['ss_u'], 4)} + {num(criteria['ss_e'], 4)}")
    print(f"Коэффициент детерминации η² = SS_u / SS_x = {num(criteria['eta2'], 4)}")
    print(f"Собственное значение λ = SS_u / SS_e = {num(criteria['lambda'], 4)}")
    print(f"Каноническая корреляция η = √(λ/(1+λ)) = {num(criteria['eta'], 4)}")
    print(f"Критерий Фишера F = λ·(n − q)/(q − 1) = {num(criteria['fisher'], 4)}")
    print(f"Лямбда Уилкса Λ = 1/(1 + λ) = {num(criteria['wilks'], 4)}")
    print(f"χ² = −(n − 1 − (p + q)/2)·ln Λ = {num(criteria['chi2'], 4)},  ν = {criteria['dof']},  "
          f"уровень значимости (Знч.) = {criteria['p_value']:.4f}")
    if criteria["p_value"] < 0.05:
        print("Знч. < 0,05 — дискриминантная функция значима, её можно использовать для классификации.")
    else:
        print("Знч. ≥ 0,05 — функция незначима: группы по этим признакам различаются слабо.")

    print_title("Вклад признаков (с. 207–208; таблицы SPSS 5.10–5.13)")
    print("Дискриминантные множители A зависят от единиц измерения признаков (с. 208),\n"
          "поэтому вклад признаков сравнивают по стандартизированным коэффициентам и нагрузкам.")
    table = pd.DataFrame({
        "Канонич. коэф.": criteria["canonical"],
        "Стандартиз. коэф.": criteria["standardized"],
        "Структурная матрица": criteria["structure"],
        "Нагрузка r(x, F)": criteria["loadings"],
    }, index=names)
    print(table.to_string(float_format=lambda v: num(v, 4)))
    print(f"\nКаноническая функция: D(X) = {formula_text(criteria['canonical'], criteria['canonical_const'], 4)}")
    print(f"Функция в центроидах: M1 = {num(criteria['centroid1'], 4)}, M2 = {num(criteria['centroid2'], 4)}")
    order = np.argsort(-np.abs(criteria["standardized"]))
    print("Признаки по силе влияния (|стандартиз. коэф.|): " + ", ".join(names[j] for j in order))


def group_oval(ax, xs, ys, color):
    """Овал вокруг точек группы (как на рис. 5.4 книги)."""
    if len(xs) == 0:
        return
    cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
    width = (xs.max() - xs.min()) + 1.6
    span = ys.max() - ys.min()
    height = span * 1.35 + 0.08 * max(span, abs(cy), 1.0)
    ax.add_patch(Ellipse((cx, cy), width, height, fill=False, edgecolor=color,
                         linestyle="--", linewidth=1.2, alpha=0.8, zorder=1))


def plot_book_figure(result, true0, title, ax=None):
    """
    Рис. 5.4 книги (с. 215): «отклонение объектов от общей средней —
    порядковый номер объекта». Ось x — номер объекта в множестве M
    (сначала M1, затем M2, затем M0), ось y — F_i − F̄.
    Выше нуля — территория M1, ниже — территория M2 (при F̄(1) > F̄(2)).
    """
    n1, n2, m = result["n1"], result["n2"], result["m"]
    y1 = result["F1"] - result["F_const"]
    y2 = result["F2"] - result["F_const"]
    y0 = result["F0"] - result["F_const"]
    x1 = np.arange(1, n1 + 1)
    x2 = np.arange(n1 + 1, n1 + n2 + 1)
    x0 = np.arange(n1 + n2 + 1, n1 + n2 + m + 1)

    standalone = ax is None
    if standalone:
        fig, ax = plt.subplots(figsize=(11, 6.5))
    else:
        fig = ax.figure
    ax.axhline(0, color="black", linewidth=1.2, label=f"F̄ = {num(result['F_const'], 3)} (константа дискриминации)")
    ax.scatter(x1, y1, marker="D", s=36, color=COLOR_M1, edgecolors="white", linewidths=0.5, zorder=3, label="M1 (обучающее)")
    ax.scatter(x2, y2, marker="D", s=36, color=COLOR_M2, edgecolors="white", linewidths=0.5, zorder=3, label="M2 (обучающее)")
    for group in (1, 2):
        mask = result["pred0"] == group
        if mask.any():
            ax.scatter(x0[mask], y0[mask], marker="o", s=60, color=COLOR_M1 if group == 1 else COLOR_M2,
                       edgecolors="black", linewidths=0.8, zorder=4, label=f"M0 → отнесён к M{group}")
    if true0 is not None and m:
        wrong = np.isin(true0, (1, 2)) & (true0 != result["pred0"])
        if wrong.any():
            ax.scatter(x0[wrong], y0[wrong], marker="x", s=110, color=COLOR_ERROR, linewidths=2, zorder=5,
                       label="M0: отнесён неверно")

    # Центроиды групп: F̄(k) − F̄ в середине группы по оси x.
    # Как в книге (с. 201), центроиды выделены звёздочками.
    for xs, value, color, name in ((x1, result["F_mean1"], COLOR_M1, "M1"), (x2, result["F_mean2"], COLOR_M2, "M2")):
        cx, cy = xs.mean(), value - result["F_const"]
        ax.scatter([cx], [cy], marker="*", s=380, color=color, edgecolors="black", linewidths=1.0, zorder=6,
                   label=f"Центроид {name}: F̄({name[-1]}) − F̄ = {num(cy, 2)}")

    group_oval(ax, x1, y1, COLOR_M1)
    group_oval(ax, x2, y2, COLOR_M2)
    group_oval(ax, x0, y0, COLOR_M0)

    total = n1 + n2 + m
    if total <= MAX_POINT_LABELS:
        for xs, ys in ((x1, y1), (x2, y2), (x0, y0)):
            for xi, yi in zip(xs, ys):
                ax.annotate(num(yi, 2), (xi, yi), xytext=(0, 7 if yi >= 0 else -13),
                            textcoords="offset points", ha="center", fontsize=7.5)
        ax.set_xticks(np.arange(1, total + 1))

    upper, lower = ("M1", "M2") if result["m1_is_upper"] else ("M2", "M1")
    ax.text(0.995, 0.98, f"территория {upper}", transform=ax.transAxes, ha="right", va="top", fontsize=9, color="#555555")
    ax.text(0.995, 0.02, f"территория {lower}", transform=ax.transAxes, ha="right", va="bottom", fontsize=9, color="#555555")
    ax.set_xlabel("Порядковый номер объекта в множестве M (M1, затем M2, затем M0)")
    ax.set_ylabel("F_i − F̄")
    ax.set_title(f"{title}\nРаспределение объектов M0 по обучающим подмножествам (как рис. 5.4 книги)")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=8.5, loc="center left", bbox_to_anchor=(1.01, 0.5))
    if standalone:
        fig.tight_layout()
    return fig


def plot_histograms(result, title):
    """
    Гистограммы значений функции для каждой группы (с. 201): при большом
    числе объектов они лучше показывают, насколько группы перекрываются.
    Вертикальная линия — константа дискриминации F̄; штрихи снизу — объекты M0.
    """
    F1, F2, F0 = result["F1"], result["F2"], result["F0"]
    all_values = np.r_[F1, F2, F0]
    bins = np.linspace(all_values.min(), all_values.max(), min(30, max(8, len(all_values) // 6)) + 1)

    fig, axes = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True)
    for ax, values, color, name in ((axes[0], F1, COLOR_M1, "M1"), (axes[1], F2, COLOR_M2, "M2")):
        ax.hist(values, bins=bins, color=color, alpha=0.85, edgecolor="white")
        ax.axvline(result["F_const"], color="black", linewidth=1.3, label=f"F̄ = {num(result['F_const'], 3)}")
        ax.axvline(values.mean(), color=color, linewidth=1.2, linestyle="--", label=f"F̄({name[-1]}) = {num(values.mean(), 3)}")
        if len(F0):
            ax.plot(F0, np.zeros_like(F0), "|", color="black", markersize=14, markeredgewidth=1.5, label="объекты M0")
        ax.set_ylabel(f"{name}: число объектов")
        ax.grid(True, alpha=0.25)
        ax.legend(fontsize=8.5, loc="upper right")
    axes[1].set_xlabel("Значение дискриминантной функции F")
    axes[0].set_title(f"{title}\nГистограммы значений F по обучающим подмножествам (с. 201)")
    fig.tight_layout()
    return fig


def plot_library_comparison(manual, library, title):
    """Ручная функция F − F̄ против decision_function sklearn: точки на одной прямой."""
    fig, ax = plt.subplots(figsize=(7.5, 6))
    ax.scatter(manual, library, s=28, color=COLOR_M1, edgecolors="white", linewidths=0.4, zorder=3)
    k = np.sum(manual * library) / np.sum(manual ** 2)
    xs = np.linspace(manual.min(), manual.max(), 2)
    ax.plot(xs, k * xs, color=COLOR_M2, linewidth=1.2, label=f"прямая y = {k:.4f}·x")
    ax.axhline(0, color="#999999", linewidth=0.8)
    ax.axvline(0, color="#999999", linewidth=0.8)
    ax.set_xlabel("Ручная реализация: F_i − F̄")
    ax.set_ylabel("sklearn: decision_function")
    ax.set_title(f"{title}\nСравнение дискриминантных функций")
    ax.grid(True, alpha=0.25)
    ax.legend(fontsize=9)
    fig.tight_layout()
    return fig


def set_window_title(fig, text):
    """Заголовок окна графика (если оконная система это поддерживает)."""
    try:
        fig.canvas.manager.set_window_title(text)
    except Exception:
        pass
