"""Лабораторная работа № 4. Методы многомерной минимизации 1-го порядка (используют градиент).

Вариант 30 (строка 5): f(x1, x2) = 4*x1**2 + 4*x1*x2 + 6*x2**2 - 17*x1.
Методы (Пантелеев А. В., Летова Т. А., гл. II, § 6):
  1. Градиентный спуск с постоянным шагом (§ 6.1)
  2. Наискорейший градиентный спуск (§ 6.2)
  3. Покоординатный спуск (§ 6.3)
  4. Метод Флетчера–Ривса (сопряжённых градиентов, § 6.5)
Градиент ∇f вычисляется численно центральными разностями (dx = 0.00001).
Оптимальный шаг t* = argmin f(x + t*d) ищется алгоритмом Свенна + золотым сечением.
Эталон: scipy.optimize.minimize(method="CG").

При запуске сразу выполняет расчёт всех методов, выводит таблицы, сравнение со SciPy
и открывает окно с графиками matplotlib, после чего доступно меню для других функций.
"""

from __future__ import annotations

import argparse
import ast
import math
import os
import re
import time
import warnings
from dataclasses import dataclass, field
from typing import Callable

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import numpy as np
from scipy.optimize import minimize


TITLE = "ЛР4. Многомерная минимизация 1-го порядка"
SCIPY_METHOD = "CG"
DEFAULT_PARAMS = [
    ("eps1", "Точность ε1 (по ‖∇f‖)", 0.000001),
    ("eps2", "Точность ε2 (по ‖Δx‖ и |Δf|)", 0.0000000001),
    ("t0", "Начальный шаг t0 (постоянный шаг)", 0.5),
    ("max_iter", "Макс. число итераций M", 200000),
]


# ---------------------------------------------------------------------------
# 1. Форматирование чисел (строго без научной нотации 'e') и таблицы
# ---------------------------------------------------------------------------

def fmt_dec(v, max_digits: int = 10) -> str:
    """Обычная десятичная запись числа без экспоненциальной формы ('e')."""
    if isinstance(v, (int, np.integer)):
        return str(int(v))
    v = float(v)
    if not math.isfinite(v):
        return str(v)
    if abs(v) < 0.5 * 10 ** (-max_digits):
        return "0"
    text = f"{v:.{max_digits}f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def fmt_num(v: float, digits: int = 8) -> str:
    """Фиксированная десятичная запись без экспоненциальной формы ('e')."""
    if not math.isfinite(v):
        return str(v)
    if abs(v) < 0.5 * 10 ** (-digits):
        v = 0.0
    return f"{v:.{digits}f}"


def fmt_vec(x, digits: int = 6) -> str:
    x = np.asarray(x, dtype=float).reshape(-1)
    if len(x) == 1:
        return fmt_num(float(x[0]), digits)
    return "(" + ", ".join(fmt_num(float(v), digits) for v in x) + ")"


def print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h))
              for i, h in enumerate(headers)]
    print(" | ".join(str(h).ljust(w) for h, w in zip(headers, widths)))
    print("-+-".join("-" * w for w in widths))
    for row in rows:
        print(" | ".join(str(c).ljust(w) for c, w in zip(row, widths)))


# ---------------------------------------------------------------------------
# 2. Разбор формулы (без sympy), целевая функция, градиент и одномерный поиск
# ---------------------------------------------------------------------------

FUNCS = {
    "sin": np.sin, "cos": np.cos, "tan": np.tan, "tg": np.tan,
    "exp": np.exp, "log": np.log, "ln": np.log, "sqrt": np.sqrt, "abs": np.abs,
}
CONSTS = {"pi": np.pi, "e": np.e}
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call, ast.Name, ast.Load, ast.Constant,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.USub, ast.UAdd, ast.Mod,
)


def _check_tree(text: str) -> tuple[ast.Expression, set[str]]:
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as error:
        raise ValueError(f"Синтаксическая ошибка в формуле: {error.msg}") from None
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ValueError(f"Недопустимая конструкция в формуле: {type(node).__name__}")
        if isinstance(node, ast.Constant) and (
            isinstance(node.value, bool) or not isinstance(node.value, (int, float))
        ):
            raise ValueError("В формуле допустимы только числовые константы")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCS or node.keywords:
                raise ValueError("Допустимые функции: " + ", ".join(FUNCS))
        if isinstance(node, ast.Name) and node.id not in FUNCS and node.id not in CONSTS:
            names.add(node.id)
    return tree, names


def parse_function(expr: str) -> tuple[Callable, int, list[str], str]:
    """Автоопределение размерности n по переменным (x -> 1D; x1, x2 -> 2D; x1, x2, x3 -> 3D)."""
    text = expr.strip().replace("^", "**")
    if not text:
        raise ValueError("Пустая формула")
    _, names = _check_tree(text)
    indexed = {name for name in names if re.fullmatch(r"x[1-9]\d*", name)}
    plain = names - indexed
    if indexed and plain:
        raise ValueError(f"Нельзя смешивать x1, x2, ... с именами {sorted(plain)}")
    if indexed:
        n = max(int(name[1:]) for name in indexed)
        varnames = [f"x{i}" for i in range(1, n + 1)]
    else:
        order = ["x", "y", "z"]
        unknown = plain - set(order)
        if unknown:
            raise ValueError(f"Неизвестные имена в формуле: {sorted(unknown)}")
        if not plain:
            raise ValueError("В формуле нет переменных")
        n = max(order.index(name) for name in plain) + 1
        varnames = order[:n]
    source = f"lambda {', '.join(varnames)}: {text}"
    func = eval(compile(source, "<formula>", "eval"), {"__builtins__": {}, **FUNCS, **CONSTS})
    return func, n, varnames, text


def eval_constant(text: str) -> float:
    text = text.strip().replace("^", "**")
    _, names = _check_tree(text)
    if names:
        raise ValueError(f"Ожидалось число, а не {text!r}")
    value = float(eval(compile(text, "<num>", "eval"), {"__builtins__": {}, **FUNCS, **CONSTS}))
    if not math.isfinite(value):
        raise ValueError(f"Значение {text!r} не является конечным числом")
    return value


def parse_numbers(text: str) -> list[float]:
    parts = [part for part in re.split(r"[,;\s]+", text.strip()) if part]
    return [eval_constant(part.replace(",", ".")) if "," in part and "." not in part
            else eval_constant(part) for part in parts]


class Objective:
    """Целевая функция f(x) со счётчиком вычислений и защитой от выхода за область определения."""

    def __init__(self, func: Callable, n: int, bounds=None):
        self.func, self.n, self.nfev = func, n, 0
        if bounds is None:
            self.lo = self.hi = None
        else:
            self.lo = np.array([b[0] for b in bounds], dtype=float)
            self.hi = np.array([b[1] for b in bounds], dtype=float)

    def __call__(self, x) -> float:
        x = np.asarray(x, dtype=float).reshape(-1)
        if self.lo is not None and (np.any(x < self.lo) or np.any(x > self.hi)):
            return math.inf
        self.nfev += 1
        try:
            with np.errstate(all="ignore"):
                value = float(self.func(*x))
        except (ArithmeticError, ValueError, TypeError):
            return math.inf
        return value if math.isfinite(value) else math.inf


def gradient(f: Callable, x: np.ndarray, dx: float = 0.00001) -> np.ndarray:
    """Численный градиент центральными разностями: ∂f/∂x_i ≈ (f(x + dx*e_i) − f(x − dx*e_i)) / (2*dx)."""
    x = np.asarray(x, dtype=float)
    g = np.empty_like(x)
    f0 = None
    for i in range(len(x)):
        e = np.zeros_like(x)
        e[i] = dx
        fp, fm = f(x + e), f(x - e)
        if math.isfinite(fp) and math.isfinite(fm):
            g[i] = (fp - fm) / (2 * dx)
            continue
        f0 = f(x) if f0 is None else f0
        if math.isfinite(fp) and math.isfinite(f0):
            g[i] = (fp - f0) / dx
        elif math.isfinite(fm) and math.isfinite(f0):
            g[i] = (f0 - fm) / dx
        else:
            g[i] = math.nan
    return g


def golden_section(phi: Callable, a: float, b: float, tol: float, max_iter: int = 300):
    """Метод золотого сечения (§ 5.1.5) на найденном интервале [a, b]."""
    r = (3 - math.sqrt(5)) / 2
    y = a + r * (b - a)
    z = a + b - y
    fy, fz = phi(y), phi(z)
    it = 0
    while b - a > tol and it < max_iter:
        if fy <= fz:
            b, z, fz = z, y, fy
            y = a + r * (b - a)
            fy = phi(y)
        else:
            a, y, fy = y, z, fz
            z = a + (1 - r) * (b - a)
            fz = phi(z)
        it += 1
    t = (a + b) / 2
    ft, t = min([(phi(t), t), (fy, y), (fz, z)])
    return t, ft


def line_search(phi: Callable, h: float, tol: float):
    """Одномерный поиск шага t* = argmin φ(t), t >= 0 (алгоритм Свенна + золотое сечение)."""
    f0 = phi(0.0)
    if not math.isfinite(h) or h <= 0:
        h = 1.0
    fh = phi(h)
    shrunk = False
    while not fh < f0:
        h *= 0.5
        shrunk = True
        if h < 10 ** (-20):
            return 0.0, f0
        fh = phi(h)
    if shrunk:
        a, t, ft, b = 0.0, h, fh, 2 * h
    else:
        a, t, ft, step = 0.0, h, fh, h
        while True:
            step *= 2
            t_new = t + step
            f_new = phi(t_new)
            if not f_new < ft:
                b = t_new
                break
            a, t, ft = t, t_new, f_new
            if t > 10 ** 12:
                return t, ft
    tg, fg = golden_section(phi, a, b, max(tol, 10 ** (-15) * b))
    return (tg, fg) if fg < ft else (t, ft)


def step_search(f: Callable, x: np.ndarray, d: np.ndarray, t_prev: float = 0.0):
    dn = float(np.linalg.norm(d))
    if dn == 0 or not math.isfinite(dn):
        return 0.0, f(x)
    scale = max(1.0, float(np.linalg.norm(x)))
    h = t_prev if t_prev > 0 else 0.01 * scale / dn
    tol = 10 ** (-11) * scale / dn
    return line_search(lambda t: f(x + t * d), h, tol)


@dataclass
class Problem:
    name: str
    expr: str
    x0: np.ndarray
    bounds: list | None
    func: Callable
    n: int
    varnames: list
    expected_f: float | None = None
    expected_x: list | None = None

    def objective(self) -> Objective:
        return Objective(self.func, self.n, self.bounds)


@dataclass
class MethodOutput:
    x: np.ndarray
    iters: int
    traj: list
    rows: list
    stop: str


@dataclass
class Result:
    name: str
    x: np.ndarray
    f: float
    iters: int
    nfev: int
    traj: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    stop: str = ""
    seconds: float = 0.0


# ---------------------------------------------------------------------------
# 3. Методы оптимизации 1-го порядка (по учебнику Пантелеева А. В., Летовой Т. А.)
# ---------------------------------------------------------------------------

def _small_step(x_new, x, f_new, fx, eps2):
    return np.linalg.norm(x_new - x) < eps2 and abs(f_new - fx) < eps2


def gradient_constant(f, x0, p):
    """§ 6.1. Градиентный спуск с постоянным шагом (и дроблением при неубывании f)."""
    eps1, eps2, M = p["eps1"], p["eps2"], p["max_iter"]
    x = x0.astype(float).copy()           # шаги 1–2: x^0, k = 0, t = t0
    fx = f(x)
    t = float(p["t0"])
    traj, rows = [x.copy()], [(0, x.copy(), fx, f"старт, t0 = {fmt_dec(t, 8)}")]
    small, k = 0, 0
    while True:
        g = gradient(f, x)                # шаг 3
        gn = float(np.linalg.norm(g))
        if not math.isfinite(gn):
            stop = "градиент не определён (inf/NaN)"
            break
        if gn <= eps1:                    # шаг 4
            stop = f"‖∇f‖ = {fmt_dec(gn, 10)} ≤ ε1"
            break
        if k >= M:                        # шаг 5
            stop = f"достигнуто k = M = {M}"
            break
        # Шаги 6–8: x^{k+1} = x^k − t*∇f(x^k); при отсутствии убывания дробим t пополам.
        while True:
            x_new = x - t * g
            f_new = f(x_new)
            if f_new < fx:
                break
            t /= 2
            if t < 10 ** (-14):
                break
        if not f_new < fx:
            stop = "не удаётся уменьшить f при минимальном шаге t"
            break
        k += 1
        # Шаг 9: двукратное выполнение условия малого изменения x и f.
        small = small + 1 if _small_step(x_new, x, f_new, fx, eps2) else 0
        x, fx = x_new, f_new
        traj.append(x.copy())
        rows.append((k, x.copy(), fx, f"t = {fmt_dec(t, 8)}, ‖∇f‖ = {fmt_dec(gn, 8)}"))
        if small >= 2:
            stop = "‖Δx‖ < ε2 и |Δf| < ε2 два раза подряд"
            break
    return MethodOutput(x, k, traj, rows, stop)


def steepest_descent(f, x0, p):
    """§ 6.2. Наискорейший градиентный спуск."""
    eps1, eps2, M = p["eps1"], p["eps2"], p["max_iter"]
    x = x0.astype(float).copy()
    fx = f(x)
    traj, rows = [x.copy()], [(0, x.copy(), fx, "старт")]
    small, k, t_prev = 0, 0, 0.0
    while True:
        g = gradient(f, x)                # шаг 3
        gn = float(np.linalg.norm(g))
        if not math.isfinite(gn):
            stop = "градиент не определён (inf/NaN)"
            break
        if gn <= eps1:                    # шаг 4
            stop = f"‖∇f‖ = {fmt_dec(gn, 10)} ≤ ε1"
            break
        if k >= M:                        # шаг 5
            stop = f"достигнуто k = M = {M}"
            break
        # Шаг 6: t* = argmin f(x^k − t*∇f(x^k)), t >= 0.
        t, f_new = step_search(f, x, -g, t_prev)
        if t <= 0 or not f_new < fx:
            stop = "одномерный поиск не нашёл убывания f (точность исчерпана)"
            break
        t_prev = t
        x_new = x - t * g                 # шаг 7
        k += 1
        small = small + 1 if _small_step(x_new, x, f_new, fx, eps2) else 0
        x, fx = x_new, f_new
        traj.append(x.copy())
        rows.append((k, x.copy(), fx, f"t* = {fmt_dec(t, 8)}, ‖∇f‖ = {fmt_dec(gn, 8)}"))
        if small >= 2:                    # шаг 8
            stop = "‖Δx‖ < ε2 и |Δf| < ε2 два раза подряд"
            break
    return MethodOutput(x, k, traj, rows, stop)


def coordinate_descent(f, x0, p):
    """§ 6.3. Метод покоординатного спуска."""
    eps1, eps2, M = p["eps1"], p["eps2"], p["max_iter"]
    n = len(x0)
    x = x0.astype(float).copy()
    fx = f(x)
    traj, rows = [x.copy()], [(0, x.copy(), fx, "старт")]
    t_prev = np.zeros(n)
    small, j = 0, 0
    stop = ""
    while not stop:
        if j >= M:                                    # шаг 3
            stop = f"достигнуто j = M = {M}"
            break
        x_start, f_start = x.copy(), fx
        for k in range(n):                            # шаг 4: цикл по координатам
            g = gradient(f, x)                        # шаг 5
            gn = float(np.linalg.norm(g))
            if not math.isfinite(gn):
                stop = "градиент не определён (inf/NaN)"
                break
            if gn <= eps1:                            # шаг 6
                stop = f"‖∇f‖ = {fmt_dec(gn, 10)} ≤ ε1"
                break
            if g[k] == 0:
                continue
            # Шаги 7–8: одномерный поиск шага вдоль (k+1)-й координатной оси.
            d = np.zeros(n)
            d[k] = -g[k]
            t, f_new = step_search(f, x, d, t_prev[k])
            if t <= 0 or not f_new < fx:
                continue
            t_prev[k] = t
            x = x + t * d                             # шаг 9
            fx = f_new
            traj.append(x.copy())
            rows.append((f"{j + 1}.{k + 1}", x.copy(), fx,
                         f"по оси x{k + 1}: t* = {fmt_dec(t, 8)}, ‖∇f‖ = {fmt_dec(gn, 8)}"))
        if stop:
            break
        j += 1
        # Шаг 10: проверка изменения за полный цикл по всем координатам.
        if np.array_equal(x, x_start):
            stop = "ни по одной координате f не убывает (точность исчерпана)"
            break
        small = small + 1 if _small_step(x, x_start, fx, f_start, eps2) else 0
        if small >= 2:
            stop = "‖Δx‖ < ε2 и |Δf| < ε2 два цикла подряд"
    return MethodOutput(x, j, traj, rows, stop)


def fletcher_reeves(f, x0, p):
    """§ 6.5. Метод сопряжённых градиентов Флетчера–Ривса (с рестартом каждые n шагов)."""
    eps1, eps2, M = p["eps1"], p["eps2"], p["max_iter"]
    n = len(x0)
    x = x0.astype(float).copy()
    fx = f(x)
    traj, rows = [x.copy()], [(0, x.copy(), fx, "старт")]
    small, k, t_prev = 0, 0, 0.0
    g_old = d = None
    while True:
        g = gradient(f, x)                            # шаг 3
        gn = float(np.linalg.norm(g))
        if not math.isfinite(gn):
            stop = "градиент не определён (inf/NaN)"
            break
        if gn <= eps1:                                # шаг 4
            stop = f"‖∇f‖ = {fmt_dec(gn, 10)} ≤ ε1"
            break
        if k >= M:                                    # шаг 5
            stop = f"достигнуто k = M = {M}"
            break
        # Шаги 6–8: направление d^k (рестарт d = −∇f каждые n итераций).
        if k % n == 0:
            d, how = -g, "d = −∇f (обновление)"
        else:
            beta = gn**2 / float(np.dot(g_old, g_old))
            d = -g + beta * d
            how = f"β = {fmt_dec(beta, 8)}"
            if np.dot(g, d) >= 0:
                d, how = -g, "d = −∇f (сброс)"
        # Шаг 9: оптимальный шаг t* = argmin f(x^k + t*d^k), t >= 0.
        t, f_new = step_search(f, x, d, t_prev)
        if t <= 0 or not f_new < fx:
            if k % n != 0:
                d = -g
                t, f_new = step_search(f, x, d, 0.0)
            if t <= 0 or not f_new < fx:
                stop = "одномерный поиск не нашёл убывания f (точность исчерпана)"
                break
        t_prev = t
        x_new = x + t * d                             # шаг 10
        k += 1
        small = small + 1 if _small_step(x_new, x, f_new, fx, eps2) else 0
        g_old = g
        x, fx = x_new, f_new
        traj.append(x.copy())
        rows.append((k, x.copy(), fx, f"{how}, t* = {fmt_dec(t, 8)}, ‖∇f‖ = {fmt_dec(gn, 8)}"))
        if small >= 2:                                # шаг 11
            stop = "‖Δx‖ < ε2 и |Δf| < ε2 два раза подряд"
            break
    return MethodOutput(x, k, traj, rows, stop)


METHODS = [
    ("Град. спуск (пост. шаг)", gradient_constant),
    ("Наискорейший спуск", steepest_descent),
    ("Покоординатный спуск", coordinate_descent),
    ("Флетчер–Ривс", fletcher_reeves),
]


# ---------------------------------------------------------------------------
# 4. Пресеты, эталон SciPy и построение графиков matplotlib
# ---------------------------------------------------------------------------

PRESETS = [
    dict(name="1D: (x − 5)² — обязательный тест", expr="(x - 5)**2", x0=[0.0],
         expected_f=0.0, expected_x=[[5.0]]),
    dict(name="1D: x + 1/x² — мой вариант 5", expr="x + 1/x**2", x0=[1.5], bounds=[(0.2, 5.0)],
         expected_f=3 / 2 ** (2 / 3), expected_x=[[2 ** (1 / 3)]]),
    dict(name="2D: 4x1² + 4x1x2 + 6x2² − 17x1 — мой вариант 5",
         expr="4*x1**2 + 4*x1*x2 + 6*x2**2 - 17*x1", x0=[0.0, 0.0],
         expected_f=-21.675, expected_x=[[2.55, -0.85]]),
    dict(name="2D: Розенброк (№19)", expr="100*(x2 - x1**2)**2 + (1 - x1)**2", x0=[-1.2, 1.0],
         expected_f=0.0, expected_x=[[1.0, 1.0]]),
    dict(name="2D: Химмельблау (№22)", expr="(x1**2 + x2 - 11)**2 + (x1 + x2**2 - 7)**2",
         x0=[0.0, 0.0], expected_f=0.0,
         expected_x=[[3.0, 2.0], [-2.805118, 3.131313], [-3.779310, -3.283186],
                     [3.584428, -1.848126]]),
    dict(name="3D: x1⁴ + x2² + x3² + x1x2 + x2x3 (№15)",
         expr="x1**4 + x2**2 + x3**2 + x1*x2 + x2*x3", x0=[0.0, 1.0, 0.0],
         expected_f=-1 / 36,
         expected_x=[[-1 / math.sqrt(6), math.sqrt(2 / 27), -math.sqrt(2 / 27) / 2],
                     [1 / math.sqrt(6), -math.sqrt(2 / 27), math.sqrt(2 / 27) / 2]]),
]


def make_problem(name, expr, x0, bounds=None, expected_f=None, expected_x=None) -> Problem:
    func, n, varnames, text = parse_function(expr)
    x0 = np.array(x0, dtype=float).reshape(-1)
    if len(x0) != n:
        raise ValueError(f"Начальная точка должна иметь {n} координат(ы), введено {len(x0)}")
    if bounds is not None:
        bounds = [tuple(map(float, b)) for b in bounds]
        if len(bounds) != n or any(lo >= hi for lo, hi in bounds):
            raise ValueError("Границы заданы неверно (нужно lo < hi для каждой переменной)")
    expected_x = None if expected_x is None else [np.array(p, dtype=float) for p in expected_x]
    problem = Problem(name, text, x0, bounds, func, n, varnames, expected_f, expected_x)
    if not math.isfinite(problem.objective()(x0)):
        raise ValueError("f(x0) не определена или x0 вне границ — выберите другую x0")
    return problem


def preset_problem(index: int) -> Problem:
    p = PRESETS[index]
    return make_problem(p["name"], p["expr"], p["x0"], p.get("bounds"),
                        p.get("expected_f"), p.get("expected_x"))


def run_method(name: str, method: Callable, problem: Problem, params: dict) -> Result:
    f = problem.objective()
    t0 = time.perf_counter()
    out = method(f, problem.x0.copy(), params)
    dt = time.perf_counter() - t0
    x = np.asarray(out.x, dtype=float)
    return Result(name, x, f(x), out.iters, f.nfev, out.traj, out.rows, out.stop, dt)


def scipy_reference(problem: Problem) -> Result:
    f = problem.objective()
    used = SCIPY_METHOD
    t0 = time.perf_counter()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = minimize(f, problem.x0, method=SCIPY_METHOD, jac="3-point",
                       options=dict(gtol=0.000000001, maxiter=100000))
        if not math.isfinite(res.fun) or (problem.bounds is not None and not math.isfinite(f(res.x))):
            res = minimize(f, problem.x0, method="L-BFGS-B", bounds=problem.bounds, jac="3-point",
                           options=dict(gtol=0.000000000001, ftol=0.000000000000001))
            used = "L-BFGS-B"
    dt = time.perf_counter() - t0
    x = np.asarray(res.x, dtype=float).reshape(-1)
    return Result(f"SciPy ({used})", x, f(x), int(getattr(res, "nit", 0)), f.nfev,
                  [problem.x0.copy(), x], [], str(res.message), dt)


def print_iterations(res: Result, head: int = 8, tail: int = 4) -> None:
    print(f"\nИтерации: {res.name}")
    rows = res.rows
    shown = rows if len(rows) <= head + tail else rows[:head] + [None] + rows[-tail:]
    table = []
    for r in shown:
        if r is None:
            table.append(["...", f"(пропущено {len(rows) - head - tail})", "", ""])
        else:
            k, x, fx, info = r
            table.append([str(k), fmt_vec(x), fmt_num(fx), info])
    print_table(["k", "x^k", "f(x^k)", "Пояснение"], table)
    print(f"Останов: {res.stop}")


def compare_table(results: list[Result], ref: Result, problem: Problem) -> None:
    rows = []
    for r in results + [ref]:
        dx = float(np.linalg.norm(r.x - ref.x))
        df = abs(r.f - ref.f)
        rows.append([
            r.name, fmt_vec(r.x), fmt_num(r.f), str(r.iters), str(r.nfev),
            "—" if r is ref else fmt_dec(dx, 10),
            "—" if r is ref else fmt_dec(df, 10),
            f"{r.seconds:.3f}",
        ])
    print()
    print_table(["Метод", "x*", "f(x*)", "Итерации", "Выч. f", "|Δx|", "|Δf|", "Время, с"], rows)
    if problem.expected_f is not None:
        print(f"Аналитический минимум: f* = {fmt_num(problem.expected_f)}"
              + (f", x* = {' или '.join(fmt_vec(p) for p in problem.expected_x)}"
                 if problem.expected_x else ""))


def _thin(points: list, limit: int = 400) -> np.ndarray:
    pts = np.array(points, dtype=float)
    if len(pts) > limit:
        idx = np.unique(np.r_[np.linspace(0, len(pts) - 1, limit).astype(int), len(pts) - 1])
        pts = pts[idx]
    return pts


def plot_results(problem: Problem, results: list[Result], ref: Result, title: str,
                 show: bool = True, save_path: str | None = None) -> None:
    """Графики matplotlib: кривая f(x) для 1D; поверхность 3D + линии уровня 2D для 2D; без графика при n >= 3."""
    if problem.n >= 3:
        print("Для функций размерности n >= 3 график не строится.")
        return

    pts = np.array([p for r in results for p in r.traj] + [ref.x, problem.x0], dtype=float)
    pts = pts[np.all(np.isfinite(pts), axis=1)]
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    pad = np.maximum(0.25 * (hi - lo), 0.5)
    lo, hi = lo - pad, hi + pad
    if problem.bounds is not None:
        blo = np.array([b[0] for b in problem.bounds])
        bhi = np.array([b[1] for b in problem.bounds])
        lo, hi = np.maximum(lo, blo), np.minimum(hi, bhi)
    colors = plt.cm.tab10.colors
    f = problem.objective()

    if problem.n == 1:
        fig, ax = plt.subplots(figsize=(9, 5.5), layout="constrained")
        xs = np.linspace(lo[0], hi[0], 600)
        ys = np.array([f([v]) for v in xs])
        ys[~np.isfinite(ys)] = np.nan
        ax.plot(xs, ys, color="0.25", lw=2, label=f"f(x) = {problem.expr}")
        ax.plot(problem.x0[0], f(problem.x0), "ks", ms=8, label="Старт x0")
        for i, r in enumerate(results):
            c = colors[i % 10]
            tr = _thin(r.traj)
            ax.plot(tr[:, 0], [f(p) for p in tr], "o-", color=c, ms=4, lw=1, alpha=0.8,
                    label=f"{r.name}: траектория")
            ax.plot(r.x[0], r.f, "*", color=c, ms=16, mec="k",
                    label=f"{r.name}: x* = {fmt_num(r.x[0], 6)}")
        ax.plot(ref.x[0], ref.f, "rx", ms=14, mew=3, label=f"{ref.name}: x* = {fmt_num(ref.x[0], 6)}")
        ax.set(xlabel="x", ylabel="f(x)")
        ax.ticklabel_format(style="plain", useOffset=False)
        ax.grid(alpha=0.3)
        ax.legend(fontsize=8)
    else:
        fig = plt.figure(figsize=(14, 6), layout="constrained")
        ax3 = fig.add_subplot(1, 2, 1, projection="3d")
        ax2 = fig.add_subplot(1, 2, 2)
        X, Y = np.meshgrid(np.linspace(lo[0], hi[0], 160), np.linspace(lo[1], hi[1], 160))
        with np.errstate(all="ignore"):
            Z = np.asarray(problem.func(X, Y), dtype=float) * np.ones_like(X)
        if problem.bounds is not None:
            Z[(X < problem.bounds[0][0]) | (X > problem.bounds[0][1])
              | (Y < problem.bounds[1][0]) | (Y > problem.bounds[1][1])] = np.nan
        Z[~np.isfinite(Z)] = np.nan
        ax3.plot_surface(X, Y, Z, cmap="viridis", alpha=0.55, linewidth=0, antialiased=True)
        finite = Z[np.isfinite(Z)]
        levels = np.unique(np.quantile(finite, np.linspace(0, 1, 45) ** 2.5))
        if len(levels) < 2:
            levels = 10
        cs = ax2.contour(X, Y, Z, levels=levels, cmap="viridis", linewidths=0.8)
        cbar = fig.colorbar(cs, ax=ax2, shrink=0.8, label="f(x1, x2)")
        cbar.ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: fmt_dec(v, 4)))
        ax2.plot(*problem.x0, "ks", ms=8, label="Старт x0")
        ax3.scatter(*problem.x0, f(problem.x0), color="k", marker="s", s=40)
        for i, r in enumerate(results):
            c = colors[i % 10]
            tr = _thin(r.traj)
            ax2.plot(tr[:, 0], tr[:, 1], "o-", color=c, ms=3, lw=1.2, alpha=0.85,
                     label=f"{r.name} ({r.iters} итер.)")
            ax2.plot(*r.x, "*", color=c, ms=16, mec="k")
            ax3.plot(tr[:, 0], tr[:, 1], [f(p) for p in tr], "o-", color=c, ms=2, lw=1.5)
            ax3.scatter(*r.x, r.f, color=c, marker="*", s=150, edgecolors="k")
        ax2.plot(*ref.x, "rx", ms=14, mew=3, label=f"{ref.name}: {fmt_vec(ref.x, 4)}")
        ax3.scatter(*ref.x, ref.f, color="r", marker="x", s=120, linewidths=3)
        ax3.set(xlabel="x1", ylabel="x2", zlabel="f", title="Поверхность f(x1, x2) и траектория")
        ax3.ticklabel_format(style="plain", useOffset=False)
        ax2.set(xlabel="x1", ylabel="x2", title="Линии уровня и траектория")
        ax2.ticklabel_format(style="plain", useOffset=False)
        ax2.grid(alpha=0.3)
        ax2.legend(fontsize=8, loc="best")

    fig.suptitle(f"{title}\n{problem.name}:  f = {problem.expr}", fontsize=11)
    if save_path:
        fig.savefig(save_path, dpi=110)
        print(f"График сохранён: {save_path}")
    if show and "agg" not in matplotlib.get_backend().lower():
        print("Открыто окно графика matplotlib (закройте его, чтобы перейти к меню).")
        plt.show()
    else:
        plt.close(fig)


# ---------------------------------------------------------------------------
# 5. Запуск расчёта, автотест и консольное меню
# ---------------------------------------------------------------------------

def describe_problem(problem: Problem, params: dict) -> None:
    print(f"\nФункция: {problem.name}")
    print(f"  f({', '.join(problem.varnames)}) = {problem.expr}   (n = {problem.n})")
    print(f"  x0 = {fmt_vec(problem.x0, 4)}"
          + (f",  границы: {problem.bounds}" if problem.bounds else ""))
    print("  Параметры: " + ", ".join(f"{label} = {fmt_dec(params[key])}"
                                      for key, label, _ in DEFAULT_PARAMS))


def solve_and_show(problem: Problem, params: dict, methods: list,
                   show: bool = True, save_path: str | None = None, verbose: bool = True):
    describe_problem(problem, params)
    results = []
    for name, method in methods:
        res = run_method(name, method, problem, params)
        results.append(res)
        if verbose:
            print_iterations(res, *((10, 5) if len(methods) == 1 else (5, 3)))
    ref = scipy_reference(problem)
    compare_table(results, ref, problem)
    title = TITLE if len(methods) > 1 else f"{TITLE}: {methods[0][0]}"
    plot_results(problem, results, ref, title, show=show, save_path=save_path)
    return results, ref


def _check_accuracy(res: Result, ref: Result, problem: Problem) -> tuple[bool, str]:
    dx_ref = float(np.linalg.norm(res.x - ref.x))
    tol_f = 0.000001 * max(1.0, abs(ref.f))
    notes = []
    ok = abs(res.f - ref.f) <= tol_f or res.f < ref.f
    if problem.expected_f is not None:
        ok &= abs(res.f - problem.expected_f) <= 0.000001 * max(1.0, abs(problem.expected_f))
    if problem.expected_x:
        dist = min(float(np.linalg.norm(res.x - p)) for p in problem.expected_x)
        ok &= dist <= 0.001
        if dx_ref > 0.001 and dist <= 0.001:
            notes.append("другой минимум, чем у SciPy (f совпадает)")
    else:
        ok &= dx_ref <= 0.001
    return bool(ok), "; ".join(notes)


def run_test_all(save_dir: str | None) -> int:
    print(f"=== {TITLE}: автотест всех методов на всех пресетах ===")
    params = {key: default for key, _, default in DEFAULT_PARAMS}
    total = passed = 0
    for idx in range(len(PRESETS)):
        problem = preset_problem(idx)
        print("\n" + "=" * 100)
        print(f"Пресет {idx + 1}")
        save = os.path.join(save_dir, f"preset{idx + 1}.png") if save_dir else None
        results, ref = solve_and_show(problem, params, METHODS, show=False,
                                      save_path=save, verbose=False)
        print("Проверка совпадения со SciPy:")
        for res in results:
            ok, note = _check_accuracy(res, ref, problem)
            total += 1
            passed += ok
            print(f"  [{'OK' if ok else 'FAIL'}] {res.name}: "
                  f"|Δx| = {fmt_dec(np.linalg.norm(res.x - ref.x), 10)}, "
                  f"|Δf| = {fmt_dec(abs(res.f - ref.f), 10)}; останов: {res.stop}"
                  + (f"  ({note})" if note else ""))
        ok, _ = _check_accuracy(ref, ref, problem)
        print(f"  [{'OK' if ok else 'FAIL'}] {ref.name} vs аналитический минимум")
    print("\n" + "=" * 100)
    print(f"ИТОГО: {passed}/{total} запусков прошли проверку")
    return 0 if passed == total else 1


def _ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default != "" else ""
    try:
        text = input(f"{prompt}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit(0)
    return text or default


def _manual_problem() -> Problem:
    print("\nРучной ввод. Переменные: x (1D) или x1, x2, x3; функции: sin cos tan(tg) exp log(ln) "
          "sqrt abs; константы pi, e; степень ** или ^.")
    expr = _ask("Формула f")
    _, n, varnames, _ = parse_function(expr)
    print(f"Размерность определена автоматически: n = {n} ({', '.join(varnames)})")
    x0 = parse_numbers(_ask(f"Начальная точка x0 ({n} чисел через пробел)", " ".join(["0"] * n)))
    text = _ask("Границы (пусто — нет; 'lo hi' для всех переменных или 2n чисел попарно)", "")
    bounds = None
    if text:
        nums = parse_numbers(text)
        if len(nums) == 2:
            bounds = [(nums[0], nums[1])] * n
        elif len(nums) == 2 * n:
            bounds = [(nums[2 * i], nums[2 * i + 1]) for i in range(n)]
        else:
            raise ValueError("Нужно 2 или 2n чисел")
    return make_problem("Пользовательская функция", expr, x0, bounds)


def _edit_params(params: dict) -> None:
    for key, label, _ in DEFAULT_PARAMS:
        text = _ask(label, fmt_dec(params[key]))
        value = eval_constant(text.replace(",", "."))
        params[key] = int(value) if isinstance(params[key], int) else value


def main() -> None:
    parser = argparse.ArgumentParser(description=TITLE)
    parser.add_argument("--test-all", action="store_true",
                        help="прогнать все методы на всех пресетах без интерактива и без окон")
    parser.add_argument("--no-show", action="store_true", help="не открывать окна графиков")
    parser.add_argument("--save-plots", metavar="DIR", help="сохранить графики в папку (PNG)")
    args = parser.parse_args()
    if args.save_plots:
        os.makedirs(args.save_plots, exist_ok=True)
    if args.test_all:
        raise SystemExit(run_test_all(args.save_plots))

    show = not args.no_show
    params = {key: default for key, _, default in DEFAULT_PARAMS}
    problem = preset_problem(2)   # по умолчанию — 2D-функция варианта 5

    print(f"=== {TITLE} ===  (вариант 30 → строка 5)")
    save = os.path.join(args.save_plots, "plot.png") if args.save_plots else None
    # Сразу выводим расчёт всех методов, сравнение со SciPy и открываем графики!
    solve_and_show(problem, params, METHODS, show=show, save_path=save)

    while True:
        print("\n--- Меню ---")
        for i, p in enumerate(PRESETS, 1):
            print(f"  {i}. Запустить пресет: {p['name']}  ({p['expr']})")
        print("  7. Ручной ввод произвольной функции и начальной точки")
        print("  8. Запустить один конкретный метод на текущей функции")
        print("  9. Изменить параметры методов")
        print("  0. Выход")
        choice = _ask("Выбор", "0")
        try:
            if choice == "0":
                break
            k = int(choice)
            if 1 <= k <= len(PRESETS):
                problem = preset_problem(k - 1)
                solve_and_show(problem, params, METHODS, show=show, save_path=save)
            elif k == 7:
                problem = _manual_problem()
                if _ask("Изменить параметры методов? (y/n)", "n").lower().startswith(("y", "д")):
                    _edit_params(params)
                solve_and_show(problem, params, METHODS, show=show, save_path=save)
            elif k == 8:
                for i, (mname, _) in enumerate(METHODS, 1):
                    print(f"  {i}. {mname}")
                m = int(_ask("Номер метода", "1"))
                if not 1 <= m <= len(METHODS):
                    raise ValueError("Нет такого метода")
                solve_and_show(problem, params, [METHODS[m - 1]], show=show, save_path=save)
            elif k == 9:
                _edit_params(params)
                solve_and_show(problem, params, METHODS, show=show, save_path=save)
            else:
                print("Нет такого пункта меню")
        except (ValueError, ZeroDivisionError, np.linalg.LinAlgError) as error:
            print(f"Ошибка: {error}")


if __name__ == "__main__":
    main()
