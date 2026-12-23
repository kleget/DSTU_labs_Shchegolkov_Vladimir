import argparse
import math
import subprocess
import sys
import webbrowser
from collections import Counter
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import networkx as nx

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from sklearn.model_selection import train_test_split
from sklearn.tree import DecisionTreeClassifier, plot_tree
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

from tree_view import from_c45, from_sklearn, save_viewer

BASE = Path(__file__).resolve().parent
RESULTS = BASE / 'results'


# ============================================================
# 1. УЧЕБНЫЕ ДАТАСЕТЫ
# ============================================================

def get_training_dataset():
    data = [
        [1, 'A', 70, 'Да', 'C1'],
        [2, 'A', 90, 'Да', 'C2'],
        [3, 'A', 85, 'Нет', 'C2'],
        [4, 'A', 95, 'Нет', 'C2'],
        [5, 'A', 70, 'Нет', 'C1'],
        [6, 'B', 90, 'Да', 'C1'],
        [7, 'B', 78, 'Нет', 'C1'],
        [8, 'B', 65, 'Да', 'C1'],
        [9, 'B', 75, 'Нет', 'C1'],
        [10, 'C', 80, 'Да', 'C2'],
        [11, 'C', 70, 'Да', 'C2'],
        [12, 'C', 80, 'Нет', 'C1'],
        [13, 'C', 80, 'Нет', 'C1'],
        [14, 'C', 96, 'Нет', 'C1']
    ]

    columns = ['№', 'A1', 'A2', 'A3', 'Класс']
    df = pd.DataFrame(data, columns=columns)

    X = df.drop(columns=['№', 'Класс'])
    y = df['Класс']

    categorical_features = ['A1', 'A3']
    numerical_features = ['A2']

    return X, y, df, categorical_features, numerical_features, 'Класс'


def get_credit_dataset():
    # Дополнительный пример преподавателя из лабораторной Поповой.
    df = pd.read_csv(BASE / 'data' / 'credit_8.csv', encoding='utf-8-sig')
    target = 'Кредитный риск'
    X = df.drop(columns=['№ клиента', target])
    return X, df[target], df, ['Сбережения', 'Другие активы'], ['Годовой доход (тыс. у.е.)'], target


# ============================================================
# 2. ЗАГРУЗКА СОБСТВЕННОГО ДАТАСЕТА WHOLESALE CUSTOMERS (UCI, CC BY 4.0)
# ============================================================

def get_wholesale_dataset():
    num_map = {
        'Fresh': 'Свежие продукты',
        'Milk': 'Молочная продукция',
        'Grocery': 'Бакалея',
        'Frozen': 'Замороженные продукты',
        'Detergents_Paper': 'Бытовая химия и бумага',
        'Delicassen': 'Деликатесы',
    }
    region_map = {
        1: 'Лиссабон',
        2: 'Порту',
        3: 'Другой регион',
    }
    channel_map = {
        1: 'HoReCa',
        2: 'Розница',
    }
    df = pd.read_csv(BASE / 'data' / 'wholesale_customers.csv')
    numerical_features = list(num_map.values())
    categorical_features = ['Регион']
    target_column = 'Канал сбыта'

    df = df.rename(columns={**num_map, 'Region': 'Регион', 'Channel': target_column})
    df[numerical_features] = df[numerical_features].apply(pd.to_numeric, errors='coerce')
    df[numerical_features] = df[numerical_features].replace([np.inf, -np.inf], np.nan)
    df['Регион'] = pd.to_numeric(df['Регион'], errors='coerce').map(region_map)
    df[target_column] = pd.to_numeric(df[target_column], errors='coerce').map(channel_map)

    used = categorical_features + numerical_features + [target_column]
    original_size = len(df)
    df = df.dropna(subset=used)
    valid_size = len(df)
    df = df.drop_duplicates(subset=used).reset_index(drop=True)
    X, y = df[categorical_features + numerical_features], df[target_column]

    print('\nWholesale Customers (UCI) — классификация оптовых клиентов (HoReCa / Розница)')
    print('Источник: Margarida G. M. S. Cardoso (2014) · DOI 10.24432/C5030X · CC BY 4.0')
    print(f'Исходных записей: {original_size}. Пропусков или некорректных строк: '
          f'{original_size - valid_size}. Повторов: {valid_size - len(df)}.')
    print(f'Количество объектов: {len(df)}')
    print(f'Количество признаков: {X.shape[1]}')
    print('Распределение классов:')
    print(y.value_counts().to_string())
    print('\nКатегориальные признаки:', categorical_features)
    print('Числовые признаки:', numerical_features)

    return X, y, df, categorical_features, numerical_features, target_column


# ============================================================
# 3. МАТЕМАТИЧЕСКАЯ ЧАСТЬ C4.5
# ============================================================

def calc_entropy(y):
    """Вычисление энтропии множества классов."""
    if len(y) == 0:
        return 0.0

    counts = Counter(y)
    entropy = 0.0

    for count in counts.values():
        probability = count / len(y)
        entropy -= probability * math.log2(probability)

    return entropy


def calc_split_info(subsets):
    """Вычисление Split Information для разбиения."""
    total = sum(len(subset) for subset in subsets)

    if total == 0:
        return 0.0

    split_info = 0.0

    for subset in subsets:
        if len(subset) == 0:
            continue

        probability = len(subset) / total
        split_info -= probability * math.log2(probability)

    return split_info


def calc_information_gain(y, subsets):
    """Вычисление Information Gain."""
    if len(y) == 0:
        return 0.0

    weighted_entropy = 0.0

    for subset in subsets:
        if len(subset) > 0:
            weight = len(subset) / len(y)
            weighted_entropy += weight * calc_entropy(subset)

    return calc_entropy(y) - weighted_entropy


def calc_gain_ratio(y, subsets):
    """Вычисление Gain Ratio = Information Gain / Split Information."""
    information_gain = calc_information_gain(y, subsets)
    split_info = calc_split_info(subsets)

    if split_info == 0:
        return 0.0, information_gain, split_info

    return information_gain / split_info, information_gain, split_info


# ============================================================
# 4. ПОИСК ЛУЧШЕГО РАЗБИЕНИЯ C4.5
# ============================================================

def find_best_split(X, y, categorical_features, numerical_features,
                    depth=0, verbose=False):
    """
    Для каждого признака находит лучшее разбиение.
    Для числового признака проверяются пороги между соседними
    уникальными значениями.

    В C4.5 сначала учитывается средний Information Gain,
    затем среди подходящих разбиений выбирается максимальный Gain Ratio.
    """

    candidates = []

    if verbose:
        print(f'\n{"  " * depth}Поиск разбиения для {len(y)} объектов')
        print(f'{"  " * depth}Энтропия до разбиения: {calc_entropy(y):.5f}')

    # Категориальные признаки.
    for feature in categorical_features:
        if feature not in X.columns:
            continue

        values = sorted(X[feature].unique(), key=lambda value: str(value))
        subsets = []

        for value in values:
            mask = X[feature] == value
            subsets.append(y[mask])

        gain_ratio, information_gain, split_info = calc_gain_ratio(y, subsets)

        candidates.append({
            'feature': feature,
            'type': 'categorical',
            'threshold': None,
            'values': values,
            'gain_ratio': gain_ratio,
            'information_gain': information_gain,
            'split_info': split_info
        })

        if verbose:
            print(
                f'{"  " * depth}{feature}: '
                f'IG={information_gain:.5f}, '
                f'SplitInfo={split_info:.5f}, '
                f'GainRatio={gain_ratio:.5f}'
            )

    # Числовые признаки.
    for feature in numerical_features:
        if feature not in X.columns:
            continue

        unique_values = sorted(X[feature].unique())

        if len(unique_values) < 2:
            continue

        best_numeric_candidate = None

        # Если имеется m уникальных значений, проверяется m - 1 порогов.
        for i in range(len(unique_values) - 1):
            threshold = (unique_values[i] + unique_values[i + 1]) / 2

            left_mask = X[feature] <= threshold
            right_mask = X[feature] > threshold

            subsets = [y[left_mask], y[right_mask]]

            # Не рассматриваем разбиения, в которых одна ветвь пуста.
            if len(subsets[0]) == 0 or len(subsets[1]) == 0:
                continue

            gain_ratio, information_gain, split_info = calc_gain_ratio(y, subsets)

            candidate = {
                'feature': feature,
                'type': 'numerical',
                'threshold': threshold,
                'gain_ratio': gain_ratio,
                'information_gain': information_gain,
                'split_info': split_info
            }

            if (
                best_numeric_candidate is None
                or candidate['gain_ratio'] > best_numeric_candidate['gain_ratio']
            ):
                best_numeric_candidate = candidate

        if best_numeric_candidate is not None:
            candidates.append(best_numeric_candidate)

            if verbose:
                print(
                    f'{"  " * depth}{feature} <= '
                    f'{best_numeric_candidate["threshold"]:.5f}: '
                    f'IG={best_numeric_candidate["information_gain"]:.5f}, '
                    f'SplitInfo={best_numeric_candidate["split_info"]:.5f}, '
                    f'GainRatio={best_numeric_candidate["gain_ratio"]:.5f}'
                )

    if not candidates:
        return None

    # Средний Information Gain среди лучших разбиений признаков.
    average_gain = sum(
        candidate['information_gain'] for candidate in candidates
    ) / len(candidates)

    # По правилу C4.5 отбрасываем разбиения с IG ниже среднего.
    eligible_candidates = [
        candidate for candidate in candidates
        if candidate['information_gain'] >= average_gain
    ]

    if not eligible_candidates:
        eligible_candidates = candidates

    best = max(
        eligible_candidates,
        key=lambda candidate: candidate['gain_ratio']
    )

    if verbose:
        print(f'{"  " * depth}Средний Information Gain: {average_gain:.5f}')
        print(
            f'{"  " * depth}Выбран признак: {best["feature"]}; '
            f'Gain Ratio={best["gain_ratio"]:.5f}'
        )

    return best


# ============================================================
# 5. СТРУКТУРА УЗЛА ДЕРЕВА
# ============================================================

class TreeNode:
    def __init__(self, feature=None, feature_type=None, threshold=None,
                 value=None, samples=None, class_counts=None):
        self.feature = feature
        self.feature_type = feature_type
        self.threshold = threshold
        self.value = value

        self.children = {}
        self.left = None
        self.right = None

        self.samples = samples if samples is not None else 0
        self.class_counts = class_counts if class_counts is not None else {}


# ============================================================
# 6. РЕКУРСИВНОЕ ПОСТРОЕНИЕ ДЕРЕВА C4.5
# ============================================================

def build_tree(X, y, categorical_features, numerical_features,
               depth=0, max_depth=10, min_samples_leaf=2, verbose=False):

    class_counts = Counter(y)
    majority_class = class_counts.most_common(1)[0][0]

    # Условие 1: все объекты принадлежат одному классу.
    if len(class_counts) == 1:
        return TreeNode(
            value=majority_class,
            samples=len(y),
            class_counts=dict(class_counts)
        )

    # Условие 2: достигнута максимальная глубина.
    if depth >= max_depth:
        return TreeNode(
            value=majority_class,
            samples=len(y),
            class_counts=dict(class_counts)
        )

    # Условие 3: недостаточно объектов для дальнейшего разбиения.
    if len(y) < 2 * min_samples_leaf:
        return TreeNode(
            value=majority_class,
            samples=len(y),
            class_counts=dict(class_counts)
        )

    best = find_best_split(
        X, y,
        categorical_features,
        numerical_features,
        depth,
        verbose
    )

    if best is None or best['gain_ratio'] <= 0:
        return TreeNode(
            value=majority_class,
            samples=len(y),
            class_counts=dict(class_counts)
        )

    feature = best['feature']
    feature_type = best['type']

    node = TreeNode(
        feature=feature,
        feature_type=feature_type,
        threshold=best['threshold'],
        samples=len(y),
        class_counts=dict(class_counts)
    )
    node.gain_ratio = best['gain_ratio']

    if feature_type == 'categorical':
        # Категориальный признак после использования удаляется,
        # поскольку его повторное использование не имеет смысла.
        new_categorical = [
            col for col in categorical_features if col != feature
        ]

        for value in best['values']:
            mask = X[feature] == value

            X_subset = X.loc[mask].drop(columns=[feature])
            y_subset = y.loc[mask]

            if len(y_subset) == 0:
                continue

            if len(y_subset) < min_samples_leaf:
                node.children[value] = TreeNode(
                    value=Counter(y).most_common(1)[0][0],
                    samples=len(y_subset),
                    class_counts=dict(Counter(y_subset))
                )
            else:
                node.children[value] = build_tree(
                    X_subset,
                    y_subset,
                    new_categorical,
                    numerical_features,
                    depth + 1,
                    max_depth,
                    min_samples_leaf,
                    verbose
                )

    else:
        threshold = best['threshold']

        left_mask = X[feature] <= threshold
        right_mask = X[feature] > threshold

        X_left = X.loc[left_mask]
        y_left = y.loc[left_mask]

        X_right = X.loc[right_mask]
        y_right = y.loc[right_mask]

        if len(y_left) < min_samples_leaf or len(y_right) < min_samples_leaf:
            return TreeNode(
                value=majority_class,
                samples=len(y),
                class_counts=dict(class_counts)
            )

        node.left = build_tree(
            X_left, y_left,
            categorical_features,
            numerical_features,
            depth + 1,
            max_depth,
            min_samples_leaf,
            verbose
        )

        node.right = build_tree(
            X_right, y_right,
            categorical_features,
            numerical_features,
            depth + 1,
            max_depth,
            min_samples_leaf,
            verbose
        )

    return node


# ============================================================
# 7. КЛАССИФИКАЦИЯ НОВОГО ОБЪЕКТА
# ============================================================

def predict_one(node, row):
    if node.value is not None:
        return node.value

    if node.feature_type == 'categorical':
        value = row[node.feature]

        if value not in node.children:
            # Для неизвестного значения используем наиболее частый
            # класс обучающего множества текущего узла.
            return Counter(node.class_counts).most_common(1)[0][0]

        return predict_one(node.children[value], row)

    value = row[node.feature]

    if value <= node.threshold:
        return predict_one(node.left, row)

    return predict_one(node.right, row)


def predict_tree(root, X):
    return [predict_one(root, row) for _, row in X.iterrows()]


# ============================================================
# 8. ТЕКСТОВОЕ ОТОБРАЖЕНИЕ ДЕРЕВА
# ============================================================

def print_tree(node, indent=''):
    if node.value is not None:
        print(
            f'{indent}Лист: класс = {node.value}; '
            f'объектов = {node.samples}; классы = {node.class_counts}'
        )
        return

    print(
        f'{indent}Узел: {node.feature}; '
        f'объектов = {node.samples}; классы = {node.class_counts}'
    )

    if node.feature_type == 'categorical':
        for value, child in node.children.items():
            print(f'{indent}  Значение "{value}":')
            print_tree(child, indent + '    ')
    else:
        print(f'{indent}  Да: {node.feature} <= {node.threshold:.5f}')
        print_tree(node.left, indent + '    ')
        print(f'{indent}  Нет: {node.feature} > {node.threshold:.5f}')
        print_tree(node.right, indent + '    ')


# ============================================================
# 9. ГРАФИЧЕСКАЯ ВИЗУАЛИЗАЦИЯ СОБСТВЕННОГО ДЕРЕВА
# ============================================================

def save_figure(fig, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=100)


def open_graph(path):
    try:
        if sys.platform == 'darwin':
            opened = subprocess.run(['/usr/bin/open', str(path)], check=False).returncode == 0
        else:
            opened = webbrowser.open(path.as_uri())
    except (OSError, webbrowser.Error):
        opened = False

    if not opened:
        print(f'Откройте сохранённый график вручную: {path}')


def draw_our_tree(root, title='Собственная реализация C4.5',
                  max_display_depth=None, scale=1.0, *, path):

    graph = nx.DiGraph()
    labels = {}
    colors = {}
    positions = {}
    edge_labels = {}
    counter = [0]

    def add_node(node, parent=None, edge_text='', depth=0):
        if max_display_depth is not None and depth > max_display_depth:
            return

        node_id = counter[0]
        counter[0] += 1

        graph.add_node(node_id)

        counts = list(node.class_counts.items())
        counts_label = '\n'.join(
            ', '.join(f'{name}: {count}' for name, count in counts[i:i + 2])
            for i in range(0, len(counts), 2)
        )
        if node.value is not None:
            labels[node_id] = (
                f'Класс: {node.value}\n'
                f'Объектов: {node.samples}\n'
                f'{counts_label}'
            )
            colors[node_id] = 'lightgreen'
        elif node.feature_type == 'categorical':
            labels[node_id] = (
                f'{node.feature}\n'
                f'Объектов: {node.samples}\n'
                f'{counts_label}'
            )
            colors[node_id] = 'lightblue'
        else:
            labels[node_id] = (
                f'{node.feature} ≤ {node.threshold:.6g}\n'
                f'Объектов: {node.samples}\n'
                f'{counts_label}'
            )
            colors[node_id] = 'lightblue'

        if node.value is None and depth == max_display_depth:
            labels[node_id] += f'\nСвёрнуто · листьев {count_leaves(node)}'

        if parent is not None:
            graph.add_edge(parent, node_id)
            edge_labels[(parent, node_id)] = edge_text

        children = []

        if node.value is None:
            if node.feature_type == 'categorical':
                for value, child in node.children.items():
                    children.append((str(value), child))
            else:
                children.append((f'Да (≤ {node.threshold:.6g})', node.left))
                children.append((f'Нет (> {node.threshold:.6g})', node.right))

        for edge_text_child, child in children:
            if child is not None:
                add_node(child, node_id, edge_text_child, depth + 1)

        return node_id

    add_node(root)

    # Располагаем листья равномерно, внутренние узлы — над ними.
    leaf_counter = [0]

    def set_positions(node_id, depth):
        successors = list(graph.successors(node_id))

        if not successors:
            x = leaf_counter[0]
            leaf_counter[0] += 1
        else:
            child_x = [
                set_positions(child_id, depth + 1)
                for child_id in successors
            ]
            x = sum(child_x) / len(child_x)

        positions[node_id] = (x, -depth)
        return x

    set_positions(0, 0)

    leaf_count = max(leaf_counter[0], 1)
    fig_width = max(12, leaf_count * 2.4) * scale
    fig_height = max(7, (max(
        (abs(y) for x, y in positions.values()), default=1
    ) + 1) * 2.0) * scale

    fig = Figure(figsize=(fig_width, fig_height))
    axis = fig.subplots()

    nx.draw(
        graph,
        positions,
        ax=axis,
        labels=labels,
        with_labels=True,
        node_color=[colors[node] for node in graph.nodes()],
        node_size=4200 * scale,
        font_size=max(6, 8 * scale),
        font_weight='bold',
        edge_color='gray',
        arrows=True
    )

    nx.draw_networkx_edge_labels(
        graph,
        positions,
        ax=axis,
        edge_labels=edge_labels,
        font_size=max(6, 8 * scale),
        font_color='darkred'
    )

    axis.margins(x=0.18, y=0.12)
    axis.set_title(title)
    axis.set_axis_off()
    fig.tight_layout()
    save_figure(fig, path)


# ============================================================
# 10. ВИЗУАЛИЗАЦИЯ БИБЛИОТЕЧНОГО ДЕРЕВА
# ============================================================

def draw_library_tree(model, feature_names, class_names, title,
                      max_display_depth=None, *, path):
    fig = Figure(figsize=(18, 9))
    FigureCanvasAgg(fig)
    axis = fig.subplots()

    plot_tree(
        model,
        feature_names=feature_names,
        class_names=[str(value) for value in class_names],
        filled=True,
        rounded=True,
        max_depth=max_display_depth,
        fontsize=8,
        ax=axis
    )

    axis.set_title(title)
    fig.tight_layout()
    save_figure(fig, path)


# ============================================================
# 11. МЕТРИКИ КАЧЕСТВА И МАТРИЦА ОШИБОК
# ============================================================

def print_metrics(y_true, y_pred, class_names, title):
    accuracy = accuracy_score(y_true, y_pred)
    precision = precision_score(
        y_true, y_pred, average='weighted', zero_division=0
    )
    recall = recall_score(
        y_true, y_pred, average='weighted', zero_division=0
    )
    f1 = f1_score(
        y_true, y_pred, average='weighted', zero_division=0
    )

    correct = sum(
        str(true) == str(pred)
        for true, pred in zip(y_true, y_pred)
    )
    incorrect = len(y_true) - correct

    print(f'\n{title}')
    print('-' * 55)
    print(f'Правильно классифицировано: {correct}')
    print(f'Ошибочно классифицировано: {incorrect}')
    print(f'Accuracy:  {accuracy:.4f}')
    print(f'Precision: {precision:.4f}')
    print(f'Recall:    {recall:.4f}')
    print(f'F1-score:  {f1:.4f}')

    matrix = confusion_matrix(y_true, y_pred, labels=class_names)

    print('\nМатрица ошибок:')
    print(pd.DataFrame(
        matrix,
        index=[f'Истина: {name}' for name in class_names],
        columns=[f'Прогноз: {name}' for name in class_names]
    ).to_string())

    return {
        'correct': correct,
        'incorrect': incorrect,
        'accuracy': accuracy,
        'precision': precision,
        'recall': recall,
        'f1': f1
    }


# ============================================================
# 12. ЭКСПЕРИМЕНТЫ 70/30, 80/20, 90/10
# ============================================================

def run_experiments(X, y, categorical_features, numerical_features,
                    selected_split='all', show=True):
    results = []
    diagrams = []

    split_options = {
        '1': 0.30,  # 70% обучение / 30% тест
        '2': 0.20,  # 80% обучение / 20% тест
        '3': 0.10   # 90% обучение / 10% тест
    }

    if selected_split == 'all':
        split_values = [0.30, 0.20, 0.10]
    else:
        split_values = [split_options[selected_split]]

    class_names = sorted(y.unique(), key=lambda value: str(value))

    for test_size in split_values:
        train_size = int((1 - test_size) * 100)

        print('\n' + '=' * 70)
        print(f'ЭКСПЕРИМЕНТ: ОБУЧЕНИЕ {train_size}% / ТЕСТ {int(test_size * 100)}%')
        print('=' * 70)

        X_train, X_test, y_train, y_test = train_test_split(
            X,
            y,
            test_size=test_size,
            random_state=42,
            stratify=y
        )

        print(f'Обучающая выборка: {len(X_train)} объектов')
        print(f'Тестовая выборка: {len(X_test)} объектов')

        # Показываем расчет критериев для корневого разбиения.
        print('Расчет кандидатов на корневой узел C4.5:')
        find_best_split(
            X_train, y_train,
            categorical_features,
            numerical_features,
            depth=0,
            verbose=True
        )

        # Собственная реализация C4.5.
        our_tree = build_tree(
            X_train,
            y_train,
            categorical_features,
            numerical_features,
            max_depth=10,
            min_samples_leaf=2,
            verbose=False
        )

        our_predictions = predict_tree(our_tree, X_test)

        our_metrics = print_metrics(
            y_test.tolist(),
            our_predictions,
            class_names,
            'СОБСТВЕННАЯ РЕАЛИЗАЦИЯ C4.5'
        )

        # Подготовка данных для sklearn:
        # категориальные значения кодируются числами.
        X_train_encoded = X_train.copy()
        X_test_encoded = X_test.copy()

        for column in categorical_features:
            encoder = LabelEncoder()

            X_train_encoded[column] = encoder.fit_transform(
                X_train[column].astype(str)
            )

            known_values = set(encoder.classes_)

            # Неизвестные тестовые категории кодируем отдельным значением.
            X_test_encoded[column] = X_test[column].astype(str).apply(
                lambda value: (
                    int(encoder.transform([value])[0])
                    if value in known_values else -1
                )
            )

        library_tree = DecisionTreeClassifier(
            criterion='entropy',
            max_depth=10,
            min_samples_leaf=2,
            random_state=42
        )

        library_tree.fit(X_train_encoded, y_train)
        library_predictions = library_tree.predict(X_test_encoded)

        library_metrics = print_metrics(
            y_test.tolist(),
            library_predictions.tolist(),
            class_names,
            'БИБЛИОТЕЧНАЯ РЕАЛИЗАЦИЯ (scikit-learn, entropy)'
        )

        print('\nСравнение структуры:')
        print(f'Глубина собственного дерева: {get_tree_depth(our_tree)}')
        print(f'Глубина библиотечного дерева: {library_tree.get_depth()}')
        print(f'Количество листьев собственного дерева: {count_leaves(our_tree)}')
        print(f'Количество листьев библиотечного дерева: {library_tree.get_n_leaves()}')

        results.append({
            'Разбиение': f'{train_size}/{int(test_size * 100)}',
            'C4.5 Accuracy': our_metrics['accuracy'],
            'C4.5 Precision': our_metrics['precision'],
            'C4.5 Recall': our_metrics['recall'],
            'C4.5 F1': our_metrics['f1'],
            'sklearn Accuracy': library_metrics['accuracy'],
            'sklearn Precision': library_metrics['precision'],
            'sklearn Recall': library_metrics['recall'],
            'sklearn F1': library_metrics['f1']
        })

        # Сохраняем рисунки обоих деревьев.

        split_label = f'{train_size}_{int(test_size * 100)}'
        split_title = f'{train_size}/{int(test_size * 100)}'
        our_title = f'Собственная реализация C4.5 ({split_title})'
        library_title = f'Библиотечное дерево scikit-learn ({split_title})'

        draw_our_tree(
            our_tree,
            title=our_title,
            max_display_depth=2,
            path=RESULTS / f'c45_{split_label}.png'
        )

        draw_library_tree(
            library_tree,
            X_train_encoded.columns,
            library_tree.classes_,
            library_title,
            max_display_depth=2,
            path=RESULTS / f'sklearn_{split_label}.png'
        )
        diagrams.append((f'{split_title} · C4.5', from_c45(our_tree), our_title))
        diagrams.append((f'{split_title} · sklearn',
                         from_sklearn(library_tree, list(X_train_encoded.columns)), library_title))

    results_df = pd.DataFrame(results)

    print('\n' + '=' * 100)
    print('СВОДНОЕ СРАВНЕНИЕ РЕЗУЛЬТАТОВ')
    print('=' * 100)
    print(results_df.round(4).to_string(index=False))

    results_df.to_csv(
        BASE / 'results_c45.csv',
        index=False,
        encoding='utf-8-sig'
    )
    print('\nТаблица результатов сохранена в results_c45.csv.')
    viewer = RESULTS / 'trees.html'
    print('Сохраняю деревья для просмотра в браузере…', flush=True)
    save_viewer(viewer, diagrams)
    print(f'Полные и сокращённые деревья: {viewer}')
    if show:
        open_graph(viewer)


def get_tree_depth(node):
    if node.value is not None:
        return 0

    if node.feature_type == 'categorical':
        child_depths = [
            get_tree_depth(child) for child in node.children.values()
        ]
        return 1 + max(child_depths, default=0)

    return 1 + max(
        get_tree_depth(node.left),
        get_tree_depth(node.right)
    )


def count_leaves(node):
    if node.value is not None:
        return 1

    if node.feature_type == 'categorical':
        return sum(count_leaves(child) for child in node.children.values())

    return count_leaves(node.left) + count_leaves(node.right)


# ============================================================
# 13. РАСЧЁТ И СРАВНЕНИЕ НА УЧЕБНЫХ ПРИМЕРАХ
# ============================================================

def show_training_example(show=True, *, credit=False):
    if credit:
        X, y, df, categorical_features, numerical_features, _ = get_credit_dataset()
        title, filename, id_column = 'Кредитный риск (8 клиентов)', 'credit', '№ клиента'
    else:
        X, y, df, categorical_features, numerical_features, _ = get_training_dataset()
        title, filename, id_column = 'Учебный пример (14 объектов)', 'training', '№'

    print(f'\n{title.upper()}')
    print(df.to_string(index=False))

    print('\nЭнтропия исходного множества:')
    print(f'H(C) = {calc_entropy(y):.5f}')

    print('\nРасчет Information Gain и Gain Ratio:')

    for feature in categorical_features:
        values = sorted(X[feature].unique())
        subsets = [y[X[feature] == value] for value in values]
        gr, ig, si = calc_gain_ratio(y, subsets)

        print(
            f'{feature}: Information Gain = {ig:.5f}; '
            f'Split Information = {si:.5f}; Gain Ratio = {gr:.5f}'
        )

    for feature in numerical_features:
        unique_values = sorted(X[feature].unique().tolist())
        print(f'\nЧисловой признак {feature}')
        print(f'Уникальные значения: {unique_values}')
        print(f'Количество возможных порогов: {len(unique_values) - 1}')

        for i in range(len(unique_values) - 1):
            threshold = (unique_values[i] + unique_values[i + 1]) / 2

            left = y[X[feature] <= threshold]
            right = y[X[feature] > threshold]

            gr, ig, si = calc_gain_ratio(y, [left, right])

            print(
                f'Порог {threshold:.2f}: '
                f'IG={ig:.5f}; SplitInfo={si:.5f}; GainRatio={gr:.5f}'
            )

    print('\nПостроение учебного дерева C4.5:')
    root = build_tree(
        X, y,
        categorical_features,
        numerical_features,
        max_depth=10,
        min_samples_leaf=1,
        verbose=True
    )

    print('\nИтоговое учебное дерево:')
    print_tree(root)

    # Для бинарных разбиений sklearn каждую категорию представляем отдельным признаком 0/1.
    encoded = pd.get_dummies(X, columns=categorical_features, prefix_sep=' = ', dtype=int)
    library = DecisionTreeClassifier(
        criterion='entropy', max_depth=10, min_samples_leaf=1, random_state=42
    )
    library.fit(encoded, y)

    our_predictions = predict_tree(root, X)
    library_predictions = library.predict(encoded)
    print(f'\nСРАВНЕНИЕ C4.5 И SCIKIT-LEARN НА {len(y)} ОБУЧАЮЩИХ СТРОКАХ')
    predictions = pd.DataFrame({
        id_column: df[id_column],
        'Истинный класс': y,
        'C4.5': our_predictions,
        'sklearn': library_predictions,
    })
    print(predictions.to_string(index=False))
    classes = list(library.classes_)
    print_metrics(y, our_predictions, classes, 'C4.5')
    print_metrics(y, library_predictions, classes, 'scikit-learn (entropy)')

    own_diagram = from_c45(root)
    library_diagram = from_sklearn(library, list(encoded.columns))
    print('\nСравнение структуры:')
    for label, diagram in [('C4.5', own_diagram), ('sklearn', library_diagram)]:
        rule = diagram.rule or f'лист {diagram.prediction}'
        print(f'{label} — корень «{rule}», глубина {diagram.depth}, листьев {diagram.leaves}')

    own_title = f'{title} · C4.5'
    library_title = f'{title} · scikit-learn'
    draw_our_tree(
        root,
        title=own_title,
        path=RESULTS / f'{filename}_c45.png'
    )
    draw_library_tree(
        library, encoded.columns, classes, library_title,
        path=RESULTS / f'{filename}_sklearn.png'
    )
    viewer = RESULTS / f'{filename}_trees.html'
    save_viewer(viewer, [
        ('C4.5', own_diagram, own_title),
        ('scikit-learn', library_diagram, library_title),
    ], full_only=True)
    print(f'Учебные деревья C4.5 и sklearn: {viewer}')
    if show:
        open_graph(viewer)


# ============================================================
# 14. ГЛАВНОЕ МЕНЮ
# ============================================================

def main():
    parser = argparse.ArgumentParser(description='Лабораторная работа № 3 — C4.5')
    parser.add_argument('--all', action='store_true', help='оба учебных примера и все три разбиения')
    parser.add_argument('--no-show', action='store_true', help='сохранить графики без открытия окон')
    args = parser.parse_args()
    show = not args.no_show
    matplotlib.use('Agg')
    if args.all:
        show_training_example(show)
        show_training_example(show, credit=True)
        X, y, _, categorical, numerical, _ = get_wholesale_dataset()
        run_experiments(X, y, categorical, numerical, show=show)
        return

    while True:
        print('\n' + '=' * 65)
        print('ЛАБОРАТОРНАЯ РАБОТА № 3 — ДЕРЕВЬЯ РЕШЕНИЙ C4.5')
        print('=' * 65)
        print('1. Учебный датасет из 14 объектов')
        print('2. Собственный датасет Wholesale Customers — оптовые клиенты')
        print('3. Кредитный риск — учебный датасет из 8 объектов')
        print('0. Выход')
        print('=' * 65)

        choice = input('Выберите вариант: ').strip()

        if choice == '0':
            print('Завершение программы.')
            break

        elif choice == '1':
            show_training_example(show)

        elif choice == '3':
            show_training_example(show, credit=True)

        elif choice == '2':
            try:
                X, y, df, categorical_features, numerical_features, target = (
                    get_wholesale_dataset()
                )

                print('\nВЫБЕРИТЕ СООТНОШЕНИЕ ОБУЧАЮЩЕЙ И ТЕСТОВОЙ ВЫБОРОК')
                print('1. 70% обучающих / 30% тестовых')
                print('2. 80% обучающих / 20% тестовых')
                print('3. 90% обучающих / 10% тестовых')
                print('4. Выполнить все три эксперимента')

                split_choice = input('Выберите вариант: ').strip()

                if split_choice == '4':
                    selected_split = 'all'
                elif split_choice in ('1', '2', '3'):
                    selected_split = split_choice
                else:
                    print('Неверный вариант разбиения.')
                    continue

                run_experiments(
                    X,
                    y,
                    categorical_features,
                    numerical_features,
                    selected_split,
                    show=show
                )

            except Exception as error:
                print(f'\nОшибка: {error}')

        else:
            print('Неверный ввод. Попробуйте снова.')


if __name__ == '__main__':
    main()
