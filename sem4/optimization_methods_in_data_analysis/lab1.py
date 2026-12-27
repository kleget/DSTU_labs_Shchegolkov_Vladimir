import matplotlib.pyplot as plt
import numpy as np
from numpy.polynomial import Polynomial
from scipy.interpolate import BarycentricInterpolator, KroghInterpolator


# Таблица 1 (интерполяция)
x1 = np.array([0.11, 0.15, 0.21, 0.29, 0.35, 0.40], dtype=float)
y1 = np.array([9.05421, 6.61659, 4.69170, 3.351069, 2.73951, 2.36522], dtype=float)
x_star = 0.3535

# Таблица 2 (МНК)
x2 = np.array([5.59, 5.66, 5.30, 5.57, 5.48, 5.37, 5.41, 5.61], dtype=float)
y2 = np.array([113.8, 119.56, 105.32, 119.6, 100.5, 114.8, 115.53, 117.9], dtype=float)


def lagrange_interpolation(x, y, x_val):
    result = 0.0
    for i in range(len(x)):
        term = y[i]
        for j in range(len(x)):
            if j != i:
                term = term * (x_val - x[j]) / (x[i] - x[j])
        result += term
    return result


def newton_interpolation(x, y, x_val):
    # Разделённые разности дают коэффициенты в форме Ньютона.
    coef = np.array(y, dtype=float)
    for j in range(1, len(x)):
        coef[j:] = (coef[j:] - coef[j-1:-1]) / (x[j:] - x[:-j])

    result = coef[-1]
    for k in range(len(x)-2, -1, -1):
        result = result * (x_val - x[k]) + coef[k]
    return result


def linear_interpolation(x, y, x_val):
    """Интерполяция на отрезке между соседними табличными узлами."""
    if np.any((x_val < x[0]) | (x_val > x[-1])):
        raise ValueError("Аргумент вне отрезка интерполяции")
    i = np.clip(np.searchsorted(x, x_val) - 1, 0, len(x) - 2)
    return y[i] + (x_val - x[i]) * (y[i+1] - y[i]) / (x[i+1] - x[i])


def least_squares_poly(x, y, degree):
    # Центрирование улучшает обусловленность нормальных уравнений.
    center = np.mean(x)
    design = np.vander(x - center, degree + 1, increasing=True)
    coeffs = np.linalg.solve(design.T @ design, design.T @ y)
    # Возвращаем коэффициенты при степенях исходного x.
    return Polynomial(coeffs)(Polynomial([-center, 1])).coef


def poly_value(coeffs, x):
    result = 0.0
    for coeff in reversed(coeffs):
        result = result * x + coeff
    return result


def correlation_index(x, y):
    """Знаковый коэффициент корреляции Пирсона."""
    dx = x - np.mean(x)
    dy = y - np.mean(y)
    denominator = np.sqrt((dx @ dx) * (dy @ dy))
    return (dx @ dy) / denominator if denominator else np.nan


def show_interpolation():
    grid = np.linspace(x1[0], x1[-1], 400)
    lagrange = BarycentricInterpolator(x1, y1)
    newton = KroghInterpolator(x1, y1)
    print(f"Интерполяция в точке x* = {x_star}")
    print(f"{'Метод':<30} {'Вручную':>12} {'Библиотека':>12} {'max |Δy| на узлах и сетке':>27}")
    check_x = np.r_[grid, x1, x_star]
    for name, manual, reference in (
        ("Лагранж / SciPy", lagrange_interpolation, lagrange),
        ("Ньютон / SciPy", newton_interpolation, newton),
        ("Кусочно-линейная / NumPy", linear_interpolation, lambda t: np.interp(t, x1, y1)),
    ):
        error = np.max(np.abs(manual(x1, y1, check_x) - reference(check_x)))
        print(f"{name:<30} {manual(x1, y1, x_star):12.6f} {reference(x_star):12.6f} {error:27.2e}")

    _, ax = plt.subplots(figsize=(8, 5), layout="constrained")
    ax.plot(grid, lagrange_interpolation(x1, y1, grid), label="Многочлен Лагранжа и Ньютона")
    ax.plot(x1, y1, ":", color="tab:orange", label="Кусочно-линейная интерполяция")
    x_limits = (0, 1)
    for start, stop in ((x_limits[0], x1[0]), (x1[-1], x_limits[1])):
        outside = np.linspace(start, stop, 100)
        ax.plot(outside, newton_interpolation(x1, y1, outside), "--", color="0.5",
                label="Экстраполяция многочлена" if start == 0 else None)
    ax.scatter(x1, y1, color="black", label="Табличные узлы", zorder=3)
    value = newton_interpolation(x1, y1, x_star)
    ax.scatter(x_star, value, color="tab:green", marker="*", s=120, zorder=4,
               label=f"x* = {x_star},  y* = {value:.5f}")
    # В диапазоне табличных значений шкала линейная, за его пределами сжимается хвост экстраполяции.
    ax.set_yscale("symlog", linthresh=10, linscale=2)
    y_ticks = [-1000, -100, -10, -5, 0, 5, 10, 30]
    ax.set_yticks(y_ticks, labels=[str(tick).replace("-", "−") for tick in y_ticks])
    ax.set(xlim=x_limits, xlabel="Аргумент x", ylabel="Значение y (симметричная лог-шкала)",
           title="Интерполяция по таблице 1")
    ax.grid(alpha=0.3)
    ax.legend(loc="lower left", fontsize=9)


def show_regression(ax, y, title):
    r = correlation_index(x2, y)
    print(f"\n{title}")
    print(f"Пирсон r(x, y): вручную {r:.6f}, numpy.corrcoef {np.corrcoef(x2, y)[0, 1]:.6f}")
    x_min, x_max = x2.min(), x2.max()
    scaled_x = (x2 - x_min) / (x_max - x_min)
    scaled_grid = np.linspace(0, 1, 400)
    grid = x_min + scaled_grid * (x_max - x_min)
    ax.scatter(scaled_x, y, color="black", label="Наблюдения", zorder=3)
    for degree in (1, 2, 3):
        coeffs = least_squares_poly(x2, y, degree)
        lib_coeffs = np.polyfit(x2, y, degree)
        fitted = poly_value(coeffs, x2)
        lib_fitted = np.polyval(lib_coeffs, x2)
        curve = poly_value(coeffs, grid)
        print(f"  Степень {degree}, коэффициенты от a0 до a{degree}:")
        print("    Вручную      ", np.array2string(coeffs, precision=6))
        print("    numpy.polyfit", np.array2string(lib_coeffs[::-1], precision=6))
        print(f"    r(y, ŷ): вручную {correlation_index(y, fitted):.6f}, "
              f"NumPy {np.corrcoef(y, lib_fitted)[0, 1]:.6f}")
        print(f"    max |Δŷ| на сетке: {np.max(np.abs(curve - np.polyval(lib_coeffs, grid))):.2e}")
        if degree == 1:
            print(f"    Линейная регрессия: ŷ = {coeffs[0]:.6f} {coeffs[1]:+.6f}·x")
        ax.plot(scaled_grid, curve, label=f"МНК, степень {degree}")
    ax.set(title=title, xlim=(0, 1), xlabel="Нормированный x", ylabel="Значение y")
    ax.grid(alpha=0.3)
    ax.legend()


def main():
    show_interpolation()
    moved = np.argmin(y2)
    raised_y = y2.copy()
    raised_y[moved] = max(y2)
    _, ax = plt.subplots(layout="constrained")
    show_regression(ax, raised_y, "Аппроксимация по таблице 2")
    plt.show()


if __name__ == "__main__":
    main()
