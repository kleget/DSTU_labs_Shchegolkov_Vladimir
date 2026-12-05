"""Парный линейный дискриминантный анализ. Интерактивный выбор данных и признаков."""
import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from sklearn.discriminant_analysis import LinearDiscriminantAnalysis
from sklearn.metrics import confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

import presentation as ui
from presentation import formula_text, num, print_matrix, print_title, print_vector

BASE = Path(__file__).resolve().parent
RESULTS = BASE / "results"
CRAB_MEASURES = ["Лобная доля, мм", "Задняя ширина, мм", "Толщина тела, мм"]
RATIOS = [c.replace(", мм", ", % ширины") for c in CRAB_MEASURES]
ENTERPRISE_FEATURES = ["Основные фонды", "Численность", "Прибыль"]


def discriminant_analysis(X1, X2, X0, feature_names, verbose=True, *, object_labels=None):
    """
    Ручная реализация алгоритма § 5.2 (с. 204–207) для двух обучающих
    подмножеств.

    Вход:
      X1, X2        — матрицы X^(1), X^(2) обучающих подмножеств M1, M2 (n_k × p)
      X0            — матрица X^(0) объектов M0, подлежащих дискриминации (m × p)
      feature_names — названия признаков x_1 … x_p (для печати)
      verbose       — печатать ли промежуточные матрицы
      object_labels — подписи строк по группам M1, M2 и M0

    Выход: словарь со всеми величинами алгоритма (средние, матрицы, A, F, F̄ …).
    """
    names = list(feature_names)

    # -----------------------------------------------------------
    # ШАГ 1 (с. 204): исходные данные в виде матриц X^(1), X^(2), X^(0).
    # Общее число объектов n = m + n_1 + n_2.
    # -----------------------------------------------------------
    n1, p = X1.shape
    n2 = X2.shape[0]
    m = X0.shape[0]
    n = m + n1 + n2
    if min(n1, n2) < 2 or n1 + n2 < p + 2:
        raise ValueError("Нужны минимум два объекта каждого класса и n₁ + n₂ ≥ p + 2.")
    if not all(np.isfinite(group).all() for group in (X1, X2, X0)):
        raise ValueError("В выбранных признаках есть пропуски или бесконечные значения.")
    if verbose:
        print_title("ШАГ 1. Исходные данные (с. 204)")
        print(f"Признаков p = {p}: {', '.join(names)}")
        print(f"n_1 = {n1} (M1), n_2 = {n2} (M2), m = {m} (M0); n = m + n_1 + n_2 = {n}")
        matrices = (X1, X2, X0)
        if object_labels is None:
            object_labels = (range(1, n1 + 1), range(n1 + 1, n1 + n2 + 1), range(n1 + n2 + 1, n + 1))
        titles = (
            "X(1) — обучающая группа M1",
            "X(2) — обучающая группа M2",
            "X(3) — объекты M0 для классификации (X(0) в учебнике)",
        )
        for title, matrix, row_names in zip(titles, matrices, object_labels):
            rows, columns = matrix.shape
            print_matrix(f"{title} [{rows} × {columns}]", matrix, row_names, names)

    # -----------------------------------------------------------
    # ШАГ 2 (с. 205): средние значения признаков внутри каждого подмножества
    #     x̄_j^(k) = (1/n_k) · Σ_i x_ij^(k),   j = 1..p,
    # записанные в вектор-столбцы X̄^(1), X̄^(2) — координаты центроидов.
    # -----------------------------------------------------------
    mean1 = X1.sum(axis=0) / n1
    mean2 = X2.sum(axis=0) / n2
    if verbose:
        print_title("ШАГ 2. Средние значения признаков в подмножествах — центроиды (с. 205)")
        table = pd.DataFrame({"X̄(1) — M1": mean1, "X̄(2) — M2": mean2}, index=names)
        print(table.to_string(float_format=lambda v: num(v)))

    # -----------------------------------------------------------
    # ШАГ 3 (с. 206): ковариационные матрицы S^(k) (размерность p × p):
    #     s_jl^(k) = (1/n_k) · Σ_i (x_ij^(k) − x̄_j^(k)) · (x_il^(k) − x̄_l^(k)).
    # В книге делитель — n_k (а не n_k − 1).
    # -----------------------------------------------------------
    D1 = X1 - mean1                       # отклонения от средних группы M1
    D2 = X2 - mean2
    S1 = (D1.T @ D1) / n1
    S2 = (D2.T @ D2) / n2
    if verbose:
        print_title("ШАГ 3. Ковариационные матрицы подмножеств (с. 206)")
        print("s_jl = (1/n_k) · Σ (x_ij − x̄_j)(x_il − x̄_l)")
        print_matrix("S(1) — для M1", S1, names, names)
        print_matrix("S(2) — для M2", S2, names, names)

    # -----------------------------------------------------------
    # ШАГ 4 (с. 206): объединённая ковариационная матрица
    #     Ŝ = (n_1·S^(1) + n_2·S^(2)) / (n_1 + n_2 − 2).
    # -----------------------------------------------------------
    S_pooled = (n1 * S1 + n2 * S2) / (n1 + n2 - 2)
    if verbose:
        print_title("ШАГ 4. Объединённая ковариационная матрица (с. 206)")
        print(f"Ŝ = (n_1·S(1) + n_2·S(2)) / (n_1 + n_2 − 2) = ({n1}·S(1) + {n2}·S(2)) / {n1 + n2 - 2}")
        print_matrix("Ŝ", S_pooled, names, names)

    # -----------------------------------------------------------
    # ШАГ 5 (с. 206): обратная матрица Ŝ^(-1) = (1/|Ŝ|) · S̃ (|Ŝ| ≠ 0).
    # -----------------------------------------------------------
    rank = np.linalg.matrix_rank(S_pooled)
    if rank < p:
        raise ValueError("Ковариационная матрица вырождена. Выберите независимые признаки.")
    S_inv = np.linalg.inv(S_pooled)
    det_S = np.linalg.det(S_pooled)
    if verbose:
        print_title("ШАГ 5. Обратная матрица Ŝ^(-1) = (1/|Ŝ|) · S̃ (с. 206)")
        print(f"|Ŝ| = {det_S:.6e}  (≠ 0, обратная матрица существует)")
        print(f"Ранг = {rank}, число обусловленности = {np.linalg.cond(S_pooled):.3f}")
        print_vector("VIF", np.diag(S_inv) * np.diag(S_pooled), names)
        print_matrix("Ŝ^(-1)", S_inv, names, names)
        check = np.abs(S_pooled @ S_inv - np.eye(p)).max()
        print(f"\nПроверка: max |Ŝ·Ŝ^(-1) − E| = {check:.1e}  (E — единичная матрица)")

    # -----------------------------------------------------------
    # ШАГ 6 (с. 206): вектор-столбец дискриминантных множителей
    #     A = Ŝ^(-1) · (X̄^(1) − X̄^(2)).
    # -----------------------------------------------------------
    A = S_inv @ (mean1 - mean2)
    if verbose:
        print_title("ШАГ 6. Дискриминантные множители A = Ŝ^(-1)·(X̄(1) − X̄(2)) (с. 206)")
        print_vector("A", A, names)
        print(f"\nДискриминантная функция (5.1): F = {formula_text(A)}")

    # -----------------------------------------------------------
    # ШАГ 7 (с. 207): значение дискриминантной функции по каждому объекту
    #     F_i^(k) = A_1·x_i1^(k) + A_2·x_i2^(k) + ... + A_p·x_ip^(k).
    # -----------------------------------------------------------
    F1 = X1 @ A
    F2 = X2 @ A
    if not np.any(A):
        raise ValueError("Центроиды совпадают. Выбранные признаки не разделяют группы.")

    # -----------------------------------------------------------
    # ШАГ 8 (с. 207): средние значения функции в подмножествах
    #     F̄^(k) = (1/n_k) · Σ_i F_i^(k),  k = 1, 2.
    # -----------------------------------------------------------
    F_mean1 = F1.sum() / n1
    F_mean2 = F2.sum() / n2

    # -----------------------------------------------------------
    # ШАГ 9 (с. 207): общее среднее — константа дискриминации
    #     F̄ = (1/q) · Σ_k F̄^(k) = (F̄^(1) + F̄^(2)) / 2.
    # -----------------------------------------------------------
    F_const = (F_mean1 + F_mean2) / 2

    # -----------------------------------------------------------
    # ШАГ 10 (с. 207): распределение объектов M0. Для каждого объекта
    #     F_i^(0) = A_1·x_i1^(0) + ... + A_p·x_ip^(0)
    # сравнивается с F̄:
    #   если F̄^(1) > F̄^(2): F_i^(0) − F̄ > 0 → M1, F_i^(0) − F̄ < 0 → M2;
    #   если F̄^(1) < F̄^(2): F_i^(0) − F̄ < 0 → M1, иначе → M2.
    # -----------------------------------------------------------
    F0 = X0 @ A
    m1_is_upper = F_mean1 > F_mean2

    def assign(values):
        """Номер подмножества (1 или 2) для каждого значения F."""
        diff = np.asarray(values) - F_const
        return np.where(diff > 0, 1, 2)

    return {
        "names": names, "n1": n1, "n2": n2, "m": m, "p": p,
        "mean1": mean1, "mean2": mean2, "S1": S1, "S2": S2,
        "S_pooled": S_pooled, "det_S": det_S, "S_inv": S_inv, "A": A,
        "F1": F1, "F2": F2, "F0": F0,
        "F_mean1": F_mean1, "F_mean2": F_mean2, "F_const": F_const,
        "m1_is_upper": m1_is_upper,
        "pred1": assign(F1), "pred2": assign(F2), "pred0": assign(F0),
    }


def split_groups(truth, share):
    """Фиксированная стратифицированная выборка. Код 0 обозначает отложенные объекты."""
    n_test = max(2, round(len(truth) * (100 - share) / 100))
    # M1 соответствует положительному классу исходного эксперимента.
    train, _ = train_test_split(np.arange(len(truth)), test_size=n_test, stratify=(truth == 1), random_state=42)
    groups = np.zeros(len(truth), dtype=int)
    groups[train] = truth[train]
    return groups


def load_dataset(path):
    frame = ui.read_csv_robust(path)
    print(f"\nЗагружено: {len(frame)} строк, {len(frame.columns)} столбцов.")
    if path == BASE / "enterprises.csv":
        codes = frame["Класс"].map({1: "1", 0: "2"})
        if len(frame) != 12 or frame["Класс"].notna().sum() != 9 or (codes == "1").sum() != 4 or (codes == "2").sum() != 5:
            raise ValueError("В учебном примере нужны 4 передовых, 5 отстающих и 3 неизвестных предприятия.")
        print("M1 — передовые предприятия, M2 — отстающие, M0 — три предприятия для классификации.")
        frame = frame.rename(columns={"Класс": "Группа"})
        frame["Группа"] = codes.fillna("0")
        frame.insert(0, "Предприятие", [f"Предприятие № {i+1}" for i in range(len(frame))])
    elif path == BASE / "crabs.csv":
        ids = frame["Номер"]
        truth = frame["Цветовая форма"].map({"Оранжевая": 1, "Синяя": 2})
        values = frame[[*CRAB_MEASURES, "Ширина панциря, мм"]].to_numpy(float)
        if ids.isna().any() or ids.duplicated().any() or truth.isna().any():
            raise ValueError("Проверьте номера крабов и названия цветовых форм.")
        if not np.isfinite(values).all() or (values <= 0).any():
            raise ValueError("Промеры крабов должны быть конечными и положительными.")
        ratios = 100 * values[:, :3] / values[:, 3:4]
        q1, q3 = np.percentile(ratios, [25, 75], axis=0)
        spread = 1.5 * (q3 - q1)
        print("Повторов сочетания промеров:", frame[CRAB_MEASURES + ["Ширина панциря, мм"]].duplicated().sum())
        print("Выбросы по правилу 1,5 IQR:", ((ratios < q1-spread) | (ratios > q3+spread)).sum(axis=0))
        print("M1 — оранжевая форма, M2 — синяя. Признаки по умолчанию в процентах ширины панциря.")
        frame.insert(0, "Краб", "Краб № " + ids.astype(str))
        frame["Группа"] = split_groups(truth.to_numpy(), 70)
        frame["Фактическая группа"] = truth
        frame[RATIOS] = ratios
    return frame


def select_groups(frame, interactive):
    columns = list(frame)
    group = next((name for name in ("Группа", "Класс") if name in columns), columns[0])
    if interactive:
        ui.print_columns(columns, "Столбцы файла:")
        group = ui.choose_one_column(columns, "Номер столбца с ГРУППОЙ объекта", columns.index(group) + 1)
    if group is None:
        raise ValueError("Выберите столбец с группами.")
    codes = frame[group].map(ui.code_text)
    counts = codes.value_counts()
    print(f"\nЗначения столбца «{group}»:")
    for value, count in counts.items():
        print(f"  «{value or 'пусто'}»: {count} об.")
    candidates = [s for s in counts.index if s not in ("", "0", "9", "M0", "м0", "?")]
    if len(candidates) == 1 and "0" in counts:
        candidates.append("0")
    code1 = "1" if "1" in candidates else next(iter(candidates), "")
    if interactive:
        code1 = input(f"Код группы M1 [Enter = {code1}]: ").strip() or code1
    code2 = "2" if "2" in candidates and code1 != "2" else next((s for s in candidates if s != code1), "")
    if interactive:
        code2 = input(f"Код группы M2 [Enter = {code2}]: ").strip() or code2
    if not code1 or not code2 or code1 == code2 or code1 not in counts or code2 not in counts:
        raise ValueError("Нужны два разных кода групп, представленных в таблице.")
    return group, code1, code2, codes.to_numpy()


def choose_share(current):
    while True:
        raw = input(f"Доля ОБУЧАЮЩЕЙ выборки в % [Enter = {current:.0f}/{100-current:.0f}]: ").strip()
        if not raw:
            return None
        try:
            share = float(raw.replace(",", "."))
            if 50 <= share < 100:
                return share
        except ValueError:
            pass
        print("Введите число от 50 до 99 процентов.")


def select_features(frame, group, truth_column, path, interactive):
    columns = list(frame)
    suggested_label = next((c for c in columns if c not in (group, truth_column)
                            and not pd.api.types.is_numeric_dtype(frame[c])), None)
    label = suggested_label
    if interactive:
        ui.print_columns(columns, "Столбец с названиями объектов (0 — номера строк):")
        label = ui.choose_one_column(columns, "Номер столбца с названиями",
                                     columns.index(label) + 1 if label else 0)
    labels = frame[label].astype(str).to_numpy() if label else np.array([f"№{i+1}" for i in range(len(frame))])
    numeric = [c for c in frame.select_dtypes(include="number") if c not in (label, group, truth_column)
               and "№" not in c and "номер" not in c.lower()]
    if not numeric:
        raise ValueError("Нет числовых признаков.")
    features = RATIOS if path == BASE / "crabs.csv" and set(RATIOS) <= set(numeric) else numeric
    if interactive:
        ui.print_columns(numeric, "Числовые признаки (дискриминантные переменные):")
        indices = [numeric.index(c) + 1 for c in features]
        features = ui.choose_columns(numeric, f"Выберите признаки через запятую [Enter = {','.join(map(str, indices))}]: ",
                                     default_indices=indices)
    return features, labels


def compare_library(X1, X2, X0, result):
    print_title("Сравнение с библиотекой sklearn (LinearDiscriminantAnalysis)")
    X_train = np.vstack([X1, X2])
    groups = np.repeat([1, 2], [len(X1), len(X2)])
    lda = LinearDiscriminantAnalysis(priors=[0.5, 0.5]).fit(X_train, groups)
    X = np.vstack([X_train, X0])
    manual = np.r_[result["F1"], result["F2"], result["F0"]] - result["F_const"]
    scores = lda.decision_function(X)
    predictions = lda.predict(X)
    manual_groups = np.r_[result["pred1"], result["pred2"], result["pred0"]]
    k = (manual @ scores) / (manual @ manual)
    w, a = lda.coef_[0], result["A"]
    cosine = -np.dot(w, a) / (np.linalg.norm(w) * np.linalg.norm(a))
    print(f"Направление векторов A и −w sklearn: cos = {cosine:.6f}.")
    print(f"decision_function sklearn = k·(F − F̄), k = {k:.6f}. Положительный знак sklearn соответствует M2.")
    print(f"Максимальное отклонение от прямой: {np.max(np.abs(scores - k * manual)):.2e}")
    print(f"Совпали прогнозы: {sum(predictions == manual_groups)} из {len(X)}.")
    if len(X0):
        print(f"Из них в M0: {sum(predictions[len(groups):] == result['pred0'])} из {len(X0)}.")
    return manual, scores, predictions[len(groups):]


def metrics(truth, pred, name, split):
    tn, fp, fn, tp = confusion_matrix(truth, pred, labels=[2, 1]).ravel()
    precision, recall, f1, _ = precision_recall_fscore_support(truth, pred, average="binary", pos_label=1, zero_division=0)
    return dict(Разбиение=split, Метод=name, TN=tn, FP=fp, FN=fn, TP=tp, Верно=tn+tp, Ошибок=fp+fn,
                Ошибка_pct=100*(fp+fn)/len(truth), Accuracy=(tp+tn)/len(truth), Precision=precision, Recall=recall, F1=f1)


def run_analysis(path, interactive, share=None, show=True, overview_ax=None):
    path = Path(path).expanduser().resolve()
    frame = load_dataset(path)
    group, code1, code2, codes = select_groups(frame, interactive)
    to_group = {code1: 1, code2: 2}
    groups = pd.Series(codes).map(to_group).fillna(0).to_numpy(int)
    truth_column = next((c for c in frame if "фактическ" in c.lower() and c != group), None)
    truth = None
    if truth_column:
        truth = frame[truth_column].map(ui.code_text).map(to_group).fillna(0).to_numpy(int)
    elif groups.all():
        truth = groups.copy()
    if truth is not None and truth.all():
        if interactive:
            share = choose_share(100 * (groups != 0).mean())
        if share is not None:
            groups = split_groups(truth, share)
    masks = [groups == g for g in (1, 2, 0)]
    n1, n2, m = [int(mask.sum()) for mask in masks]
    print(f"M1 — «{code1}»: {n1} об.; M2 — «{code2}»: {n2} об.; M0 — {m} об.")
    features, labels = select_features(frame, group, truth_column, path, interactive)
    if truth_column:
        print(f"Столбец «{truth_column}» задаёт контрольные метки для проверки M0.")
    X1, X2, X0 = [frame.loc[mask, features].to_numpy(float) for mask in masks]
    labels1, labels2, labels0 = [labels[mask] for mask in masks]
    result = discriminant_analysis(X1, X2, X0, features, object_labels=(labels1, labels2, labels0))
    true0 = truth[masks[2]] if truth is not None else None
    ui.print_function_values(result, labels1, labels2)
    ui.print_m0_classification(result, labels0, true0)
    ui.print_quality(result, true0)
    ui.print_criteria(ui.quality_criteria(result, X1, X2), features)

    if (path == BASE / "enterprises.csv" and features == ENTERPRISE_FEATURES
            and group == "Группа" and (code1, code2) == ("1", "2")):
        actual = np.r_[result["A"], result["F_const"], result["F0"]]
        expected = [0.156720, 3.594781, -1.291500, 31.87564, 26.58859, 34.40685, 52.15991]
        if not np.allclose(actual, expected, atol=1e-5, rtol=0) or list(result["pred0"]) != [2, 1, 1]:
            raise ValueError("Результаты расходятся с контрольным примером предприятий.")
        print("Контрольный пример предприятий пройден.")

    comparison = None
    if not interactive or ui.ask_yes_no("Сравнить с библиотечной реализацией (sklearn)?", default=True):
        comparison = compare_library(X1, X2, X0, result)
    train_percent = 100 * (n1 + n2) / len(frame)
    split = f"{train_percent:g}/{100-train_percent:g}"
    rows = []
    if true0 is not None and np.any(true0):
        known = true0 != 0
        rows.append(metrics(true0[known], result["pred0"][known], "Вручную", split))
        if comparison is not None:
            rows.append(metrics(true0[known], comparison[2][known], "sklearn", split))
        print(pd.DataFrame(rows).to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    title = f"Дискриминантный анализ: {path.stem} · {split}"
    figures = [(ui.plot_book_figure(result, true0, title), "Рис. 5.4: F − F̄", ""),
               (ui.plot_histograms(result, title), "Гистограммы F", "_hist")]
    if comparison is not None:
        figures.append((ui.plot_library_comparison(*comparison[:2], title), "Сравнение с sklearn", "_sklearn"))

    if not interactive:
        prefix = "enterprises" if path.stem == "enterprises" else "crabs_" + split.replace("/", "_")
        for fig, _, suffix in figures:
            fig.savefig(RESULTS / f"{prefix}{suffix}.png", dpi=150)
        if overview_ax is not None:
            ui.plot_book_figure(result, true0, title, ax=overview_ax)
        if path.stem == "crabs":
            raw = frame[CRAB_MEASURES].to_numpy(float)
            train = groups != 0
            baseline = LinearDiscriminantAnalysis(priors=[0.5, 0.5]).fit(raw[train], groups[train])
            raw_pred = baseline.predict(raw[~train])
            print(f"Исходные миллиметры, sklearn: верно {sum(raw_pred == true0)} из {m}, "
                  f"FP = {sum((raw_pred == 1) & (true0 == 2))}, FN = {sum((raw_pred == 2) & (true0 == 1))}.")
            pd.DataFrame({"Объект": frame.loc[~train, "Номер"], "Истина": (true0 == 1).astype(int),
                          "F минус порог": result["F0"] - result["F_const"],
                          "F минус порог sklearn": -comparison[1][n1+n2:],
                          "Вручную": (result["pred0"] == 1).astype(int),
                          "sklearn": (comparison[2] == 1).astype(int)}).to_csv(
                RESULTS / f"crabs_{m}_test.csv", index=False, encoding="utf-8-sig")
    for fig, name, _ in figures:
        ui.set_window_title(fig, name)
    if show:
        print(f"Открыто окон: {len(figures)}. Закройте все окна графиков, чтобы продолжить.", flush=True)
        plt.show(block=True)
    for fig, _, _ in figures:
        plt.close(fig)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=["all", "enterprises", "crabs"], help="расчёт с параметрами отчёта")
    parser.add_argument("--order", default=None, help="порядок разбиений для отчёта: 1 = 70/30, 2 = 80/20, 3 = 90/10")
    parser.add_argument("--no-show", action="store_true", help="сохранить отчёт без окон и вопросов")
    args = parser.parse_args()
    if args.order is not None and sorted(args.order) != list("123"):
        parser.error("--order должен содержать цифры 1, 2 и 3 по одному разу")
    print("=" * 60, "Дискриминантный анализ (две обучающие выборки), гл. 5 Орловой", "=" * 60, sep="\n")
    if args.dataset is None and not args.no_show and args.order is None:
        while True:
            path = ui.choose_csv_path()
            if path is None:
                print("Программа завершена.")
                return
            try:
                run_analysis(path, interactive=True)
            except (ValueError, OSError, np.linalg.LinAlgError) as exc:
                print(f"Ошибка: {exc}\nВыберите другой файл или признаки.")
    RESULTS.mkdir(exist_ok=True)
    if args.dataset != "crabs":
        run_analysis(BASE / "enterprises.csv", interactive=False, show=not args.no_show)
    if args.dataset != "enterprises":
        overview = Figure(figsize=(12, 15), layout="constrained")
        axes = overview.subplots(3, 1, sharex=True, sharey=True)
        rows = []
        for digit in args.order or "123":
            i = int(digit) - 1
            rows.extend(run_analysis(BASE / "crabs.csv", interactive=False, share=(70, 80, 90)[i],
                                     show=not args.no_show, overview_ax=axes[i]))
        overview.savefig(RESULTS / "crabs.png", dpi=150)
        summary = pd.DataFrame(rows)
        print(summary.to_string(index=False))
        summary.to_csv(RESULTS / "metrics.csv", index=False, encoding="utf-8-sig")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nПрограмма завершена.")
