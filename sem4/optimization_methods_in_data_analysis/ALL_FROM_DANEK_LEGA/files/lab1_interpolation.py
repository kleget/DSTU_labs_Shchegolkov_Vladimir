import io
import base64
import time
import numpy as np
import flet as ft
from matplotlib.figure import Figure
from scipy import optimize
from scipy.interpolate import CubicSpline, lagrange as lagrange_scipy_poly
from sklearn.linear_model import LinearRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import PolynomialFeatures

_EMPTY_CHART = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

_COLORS = ["b", "m", "g", "c", "r", "orange", "purple", "brown", "teal", "navy"]
_STYLES = ["-", "--", "-.", ":", "-", "--", "-.", ":"]


def fig_to_base64(fig: Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    buf.seek(0)
    return base64.b64encode(buf.read()).decode()


def fig_to_image_src(fig: Figure) -> str:
    return f"data:image/png;base64,{fig_to_base64(fig)}"


def make_figure(width=12, height=7) -> Figure:
    return Figure(figsize=(width, height), dpi=100)


def parse_points(text: str) -> tuple[np.ndarray, np.ndarray]:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    xs, ys = [], []
    for line in lines:
        parts = line.replace(";", ",").split(",")
        parts = [p.strip() for p in parts if p.strip()]
        if len(parts) < 2:
            raise ValueError(f"Неверная строка: {line}")
        xs.append(float(parts[0]))
        ys.append(float(parts[1]))
    if len(xs) < 2:
        raise ValueError("Нужно минимум 2 точки")
    return np.array(xs, dtype=float), np.array(ys, dtype=float)


def r_squared(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    ss_res = np.sum((y_true - y_pred) ** 2)
    ss_tot = np.sum((y_true - np.mean(y_true)) ** 2)
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0


def correlation_index_sqrt(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    
    return float(np.sqrt(max(0.0, r_squared(y_true, y_pred))))


def find_best_methods(results: list[dict], tolerance: float = 1e-6) -> list[dict]:
   
    if not results:
        return []
    
    max_corr = max(r.get("corr", 0) for r in results if "error" not in r)
    best_methods = [r for r in results if "error" not in r and abs(r.get("corr", 0) - max_corr) <= tolerance]
    return best_methods

def lagrange_manual(x: np.ndarray, y: np.ndarray, x_eval: float) -> float:
    n = len(x)
    result = 0.0
    for i in range(n):
        term = y[i]
        for j in range(n):
            if j != i:
                term *= (x_eval - x[j]) / (x[i] - x[j])
        result += term
    return float(result)


def newton_interpolation(x: np.ndarray, y: np.ndarray, x_eval: float) -> float:
    n = len(x)
    dd = np.zeros((n, n))
    dd[:, 0] = y
    for j in range(1, n):
        for i in range(n - j):
            dd[i, j] = (dd[i + 1, j - 1] - dd[i, j - 1]) / (x[i + j] - x[i])
    result = dd[0, 0]
    product = 1.0
    for j in range(1, n):
        product *= x_eval - x[j - 1]
        result += dd[0, j] * product
    return float(result)


def run_interpolation(
    xs: np.ndarray, ys: np.ndarray, xq: float
) -> tuple[list[dict], str]:
    results = []

    def add(name: str, fn_build):
        t0 = time.perf_counter()
        y_val, plot_fn = fn_build()
        elapsed = time.perf_counter() - t0
        results.append({"name": name, "y": y_val, "time": elapsed, "plot_fn": plot_fn})

    def add_lagrange_manual():
        y_val = lagrange_manual(xs, ys, xq)

        def plot_fn(grid):
            return np.array([lagrange_manual(xs, ys, xi) for xi in grid])

        return y_val, plot_fn

    def add_lagrange_scipy():
        poly = lagrange_scipy_poly(xs, ys)
        y_val = float(poly(xq))

        def plot_fn(grid):
            return poly(grid)

        return y_val, plot_fn

    def add_newton():
        y_val = newton_interpolation(xs, ys, xq)

        def plot_fn(grid):
            return np.array([newton_interpolation(xs, ys, xi) for xi in grid])

        return y_val, plot_fn

    def add_spline():
        cs = CubicSpline(xs, ys, bc_type="natural")
        y_val = float(cs(xq))

        def plot_fn(grid):
            return cs(grid)

        return y_val, plot_fn

    add("Лагранж (ручной)", add_lagrange_manual)
    add("Лагранж (scipy)", add_lagrange_scipy)
    add("Ньютон", add_newton)
    add("Кубический сплайн", add_spline)

    lines = [f"Интерполяция в точке x = {xq}", ""]
    lines.append(f"{'Метод':<22} {'y':>14} {'Время, мс':>12}")
    lines.append("-" * 52)
    times = [r["time"] for r in results]
    t_min = min(times) if times else 1.0
    for r in results:
        ms = r["time"] * 1000
        rel = r["time"] / t_min if t_min > 0 else 1.0
        lines.append(f"{r['name']:<22} {r['y']:>14.8f} {ms:>10.4f}  (×{rel:.2f})")

    y_ref = results[0]["y"]
    lines.append("")
    lines.append("Отклонение от Лагранжа (ручной):")
    for r in results[1:]:
        lines.append(f"  {r['name']}: {abs(r['y'] - y_ref):.2e}")

    fastest = min(results, key=lambda r: r["time"])
    lines.append("")
    lines.append(f"Быстрее всего: {fastest['name']} ({fastest['time'] * 1000:.4f} мс)")

    return results, "\n".join(lines)


def build_interpolation_figure(
    xs: np.ndarray, ys: np.ndarray, xq: float, results: list[dict]
) -> Figure:
    fig = make_figure()
    ax = fig.add_subplot(111)
    margin = max(0.1 * (xs.max() - xs.min()), 0.3)
    grid = np.linspace(xs.min() - margin, xs.max() + margin, 500)

    for i, r in enumerate(results):
        y_plot = r["plot_fn"](grid)
        c = _COLORS[i % len(_COLORS)]
        ls = _STYLES[i % len(_STYLES)]
        ax.plot(
            grid, y_plot, color=c, ls=ls, lw=1.8,
            label=f"{r['name']}: y={r['y']:.5f}",
        )
        ax.plot(xq, r["y"], marker="s", color=c, markersize=7)

    ax.scatter(xs, ys, color="red", s=70, zorder=5, label="Исходные точки")
    ax.axvline(xq, color="gray", ls="--", alpha=0.4)
    ax.set_xlabel("x")
    ax.set_ylabel("y")
    ax.set_title("Сравнение методов интерполяции")
    ax.legend(fontsize=8, loc="best")
    ax.grid(True, alpha=0.3)
    return fig



def polynomial_least_squares(x: np.ndarray, y: np.ndarray, degree: int):
    A = np.vander(x, degree + 1, increasing=True)
    coeffs = np.linalg.lstsq(A, y, rcond=None)[0]

    def poly_func(x_val):
        return np.polyval(coeffs[::-1], x_val)

    return coeffs, poly_func


def exp_func(x, a, b, c):
    return a * np.exp(b * x) + c


def power_func(x, a, b, c):
    return a * np.power(x, b) + c


def log_func(x, a, b, c):
    return a * np.log(b * x) + c


def run_approximation(
    xs: np.ndarray, ys: np.ndarray, xq: float | None
) -> tuple[list[dict], str]:
    results = []

    def add(name: str, fn_fit):
        t0 = time.perf_counter()
        entry = fn_fit()
        elapsed = time.perf_counter() - t0
        entry["time"] = elapsed
        entry["name"] = name
        results.append(entry)

    # Полиномиальные методы
    for degree in (1, 2, 3):
        def make_poly(d=degree):
            def fit():
                _, pf = polynomial_least_squares(xs, ys, d)
                y_data = pf(xs)
                yq = float(pf(xq)) if xq is not None else None

                def plot_fn(grid):
                    return pf(grid)

                return {
                    "r2": r_squared(ys, y_data),
                    "corr": correlation_index_sqrt(ys, y_data),
                    "y_query": yq,
                    "plot_fn": plot_fn,
                    "params": f"степень {d}",
                    "category": "polynomial",
                }

            return fit

        add(f"Полином {degree}-й ст. (МНК)", make_poly())

    def fit_sklearn_linear():
        m = LinearRegression()
        m.fit(xs.reshape(-1, 1), ys)
        y_data = m.predict(xs.reshape(-1, 1))
        yq = float(m.predict([[xq]])) if xq is not None else None

        def plot_fn(grid):
            return m.predict(grid.reshape(-1, 1))

        return {
            "r2": r_squared(ys, y_data),
            "corr": correlation_index_sqrt(ys, y_data),
            "y_query": yq,
            "plot_fn": plot_fn,
            "params": "",
            "category": "polynomial",
        }

    def fit_sklearn_poly(deg):
        def fit():
            m = make_pipeline(PolynomialFeatures(deg), LinearRegression())
            m.fit(xs.reshape(-1, 1), ys)
            y_data = m.predict(xs.reshape(-1, 1))
            yq = float(m.predict([[xq]])) if xq is not None else None

            def plot_fn(grid):
                return m.predict(grid.reshape(-1, 1))

            return {
                "r2": r_squared(ys, y_data),
                "corr": correlation_index_sqrt(ys, y_data),
                "y_query": yq,
                "plot_fn": plot_fn,
                "params": "",
                "category": "polynomial",
            }

        return fit

    add("Линейная регрессия (sklearn)", fit_sklearn_linear)
    add("Полином 2-й ст. (sklearn)", fit_sklearn_poly(2))
    add("Полином 3-й ст. (sklearn)", fit_sklearn_poly(3))

    def fit_exp():
        try:
            params, _ = optimize.curve_fit(
                exp_func, xs, ys, p0=[1.0, -1.0, 0.0], maxfev=5000
            )
            y_data = exp_func(xs, *params)
            yq = float(exp_func(xq, *params)) if xq is not None else None

            def plot_fn(grid):
                return exp_func(grid, *params)

            return {
                "r2": r_squared(ys, y_data),
                "corr": correlation_index_sqrt(ys, y_data),
                "y_query": yq,
                "plot_fn": plot_fn,
                "params": f"a={params[0]:.4g}, b={params[1]:.4g}, c={params[2]:.4g}",
                "category": "nonlinear",
            }
        except Exception as ex:
            return {"error": str(ex)}

    def fit_log():
        if np.any(xs <= 0):
            return {"error": "для логарифмической нужны x > 0"}
        try:
            params, _ = optimize.curve_fit(
                log_func, xs, ys, p0=[1.0, 1.0, 0.0], maxfev=5000
            )
            y_data = log_func(xs, *params)
            yq = float(log_func(xq, *params)) if xq is not None else None

            def plot_fn(grid):
                return log_func(grid, *params)

            return {
                "r2": r_squared(ys, y_data),
                "corr": correlation_index_sqrt(ys, y_data),
                "y_query": yq,
                "plot_fn": plot_fn,
                "params": f"a={params[0]:.4g}, b={params[1]:.4g}, c={params[2]:.4g}",
                "category": "nonlinear",
            }
        except Exception as ex:
            return {"error": str(ex)}

    def fit_power():
        if np.any(xs <= 0):
            return {"error": "для степенной нужны x > 0"}
        try:
            params, _ = optimize.curve_fit(
                power_func, xs, ys, p0=[1.0, -1.0, 0.0], maxfev=5000
            )
            y_data = power_func(xs, *params)
            yq = float(power_func(xq, *params)) if xq is not None else None

            def plot_fn(grid):
                return power_func(grid, *params)

            return {
                "r2": r_squared(ys, y_data),
                "corr": correlation_index_sqrt(ys, y_data),
                "y_query": yq,
                "plot_fn": plot_fn,
                "params": f"a={params[0]:.4g}, b={params[1]:.4g}, c={params[2]:.4g}",
                "category": "nonlinear",
            }
        except Exception as ex:
            return {"error": str(ex)}

    add("Экспоненциальная", fit_exp)
    add("Логарифмическая", fit_log)
    add("Степенная", fit_power)

    ok = [r for r in results if "error" not in r]
    failed = [r for r in results if "error" in r]

    poly_methods = [r for r in ok if r.get("category") == "polynomial"]
    nonlinear_methods = [r for r in ok if r.get("category") == "nonlinear"]

    best_methods = find_best_methods(ok, tolerance=1e-6)
    best_corr_value = best_methods[0]["corr"] if best_methods else None

    lines = ["Аппроксимация", ""]
    lines.append(f"{'Метод':<28} {'инд.корр.':>12} {'Время, мс':>12}")
    lines.append("-" * 56)
    times = [r["time"] for r in ok]
    t_min = min(times) if times else 1.0
    for r in ok:
        ms = r["time"] * 1000
        rel = r["time"] / t_min if t_min > 0 else 1.0
        extra = f"  {r['params']}" if r.get("params") else ""
        marker = " *" if r in best_methods else ""
        cat = f" [{r.get('category', '')}]"
        lines.append(
            f"{r['name']:<28} {r['corr']:>12.6f} {ms:>10.4f}  (×{rel:.2f}){extra}{marker}{cat}"
        )

    if best_methods:
        lines.append("")
        lines.append("=" * 56)
        if len(best_methods) == 1:
            lines.append(f"ЛУЧШИЙ МЕТОД ПО ИНДЕКСУ КОРРЕЛЯЦИИ:")
        else:
            lines.append(f"ЛУЧШИЕ МЕТОДЫ ПО ИНДЕКСУ КОРРЕЛЯЦИИ (совпадают до 6-го знака):")
        
        for i, method in enumerate(best_methods):
            lines.append(f"   {i+1}. {method['name']} (инд.корр. = {method['corr']:.6f})")
            if method.get("params"):
                lines.append(f"      Параметры: {method['params']}")
            if method.get("y_query") is not None and xq is not None:
                lines.append(f"      Значение в точке x={xq}: y = {method['y_query']:.8f}")


    if xq is not None:
        lines.append("")
        lines.append(f"Значения в точке x = {xq}:")
        for r in ok:
            if r.get("y_query") is not None:
                marker = " ★" if r in best_methods else ""
                lines.append(f"  {r['name']}: y = {r['y_query']:.8f}{marker}")

    if failed:
        lines.append("")
        lines.append("Не выполнено:")
        for r in failed:
            lines.append(f"  {r['name']}: {r['error']}")

    if ok:
        fastest = min(ok, key=lambda r: r["time"])
        lines.append("")
        lines.append(f"Быстрее всего: {fastest['name']} ({fastest['time'] * 1000:.4f} мс)")

    return ok, "\n".join(lines)


def build_approximation_figures(xs: np.ndarray, ys: np.ndarray, results: list[dict]) -> tuple[str, str]:
   
    poly_results = [r for r in results if r.get("category") == "polynomial"]
    nonlinear_results = [r for r in results if r.get("category") == "nonlinear"]
    
    best_methods = find_best_methods(results, tolerance=1e-6)
    
    fig1 = make_figure()
    ax1 = fig1.add_subplot(111)
    margin = max(0.1 * (xs.max() - xs.min()), 0.5)
    grid = np.linspace(xs.min() - margin, xs.max() + margin, 500)
    
    for i, r in enumerate(poly_results):
        y_plot = r["plot_fn"](grid)
        c = _COLORS[i % len(_COLORS)]
        ls = _STYLES[i % len(_STYLES)]
        lw = 2.5 if r in best_methods else 1.8
        lbl = f"{r['name']} (инд.корр={r['corr']:.4f})"
        if r in best_methods:
            lbl += " ★"
        ax1.plot(grid, y_plot, color=c, ls=ls, lw=lw, label=lbl)
    
    ax1.scatter(xs, ys, color="red", s=70, zorder=5, label="Исходные точки")
    ax1.set_xlabel("x")
    ax1.set_ylabel("y")
    ax1.set_title("Полиномиальные методы аппроксимации")
    ax1.legend(fontsize=8, loc="best")
    ax1.grid(True, alpha=0.3)
    
    fig2 = make_figure()
    ax2 = fig2.add_subplot(111)
    
    for i, r in enumerate(nonlinear_results):
        y_plot = r["plot_fn"](grid)
        c = _COLORS[i % len(_COLORS)]
        ls = _STYLES[i % len(_STYLES)]
        lw = 2.5 if r in best_methods else 1.8
        lbl = f"{r['name']} (инд.корр={r['corr']:.4f})"
        if r in best_methods:
            lbl += " ★"
        ax2.plot(grid, y_plot, color=c, ls=ls, lw=lw, label=lbl)
    
    ax2.scatter(xs, ys, color="red", s=70, zorder=5, label="Исходные точки")
    ax2.set_xlabel("x")
    ax2.set_ylabel("y")
    ax2.set_title("Нелинейные методы аппроксимации")
    ax2.legend(fontsize=8, loc="best")
    ax2.grid(True, alpha=0.3)
    
    return fig_to_image_src(fig1), fig_to_image_src(fig2)


def main(page: ft.Page):
    page.title = "Лаб. 1 — Интерполяция и аппроксимация"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.scroll = ft.ScrollMode.AUTO
    page.window.width = 1100
    page.window.height = 900

    points_field = ft.TextField(
        label="Точки (x, y) — по одной на строку",
        value=(
            "0.68, 0.80866\n0.73, 0.89492\n0.80, 1.02964\n"
            "0.88, 1.20966\n0.93, 1.34087\n0.99, 1.52368"
        ),
        multiline=True,
        min_lines=6,
        expand=True,
    )
    mode_dd = ft.Dropdown(
        label="Режим",
        value="interpolation",
        options=[
            ft.dropdown.Option("interpolation", "Интерполяция"),
            ft.dropdown.Option("approximation", "Аппроксимация"),
        ],
        width=200,
    )
    x_query_field = ft.TextField(label="Точка x", value="0.715", width=140)
    result_text = ft.Text("", size=14, selectable=True, font_family="Consolas")

    chart_row = ft.Row(
        [
            ft.Image(src=_EMPTY_CHART, fit=ft.BoxFit.CONTAIN, expand=True),
            ft.Image(src=_EMPTY_CHART, fit=ft.BoxFit.CONTAIN, expand=True),
        ],
        expand=True,
        visible=False,
    )

    chart_single = ft.Image(src=_EMPTY_CHART, fit=ft.BoxFit.CONTAIN, expand=True)

    approx_default = (
        "1.65, 1.034\n1.39, 1.232\n1.19, 1.432\n1.02, 1.752\n"
        "0.82, 2.056\n0.75, 2.37\n0.66, 2.76\n0.89, 3.198"
    )

    def on_mode_change(_=None):
        if mode_dd.value == "approximation":
            if "0.68" in points_field.value:
                points_field.value = approx_default
            x_query_field.label = "Точка x (необязательно)"
            chart_row.visible = True
            chart_single.visible = False
        else:
            x_query_field.label = "Точка x"
            chart_row.visible = False
            chart_single.visible = True
        page.update()

    mode_dd.on_change = on_mode_change

    def compute(_=None):
        try:
            xs, ys = parse_points(points_field.value)
            xq_str = x_query_field.value.strip()

            if mode_dd.value == "interpolation":
                if not xq_str:
                    raise ValueError("Для интерполяции укажите точку x")
                xq = float(xq_str)
                res, text = run_interpolation(xs, ys, xq)
                fig = build_interpolation_figure(xs, ys, xq, res)
                chart_single.src = fig_to_image_src(fig)
                chart_row.visible = False
                chart_single.visible = True
            else:
                xq = float(xq_str) if xq_str else None
                res, text = run_approximation(xs, ys, xq)
                if not res:
                    raise ValueError("Ни один метод аппроксимации не сработал")
                img1, img2 = build_approximation_figures(xs, ys, res)
                chart_row.controls[0].src = img1
                chart_row.controls[1].src = img2
                chart_row.visible = True
                chart_single.visible = False

            result_text.value = text
            page.update()
        except Exception as ex:
            result_text.value = f"Ошибка: {ex}"
            page.update()

    page.add(
        ft.Text("Интерполяция и аппроксимация", size=22, weight=ft.FontWeight.BOLD),
        ft.Row([points_field], expand=True),
        ft.Row([mode_dd, x_query_field]),
        ft.ElevatedButton("Построить и вычислить", on_click=compute, icon=ft.Icons.CALCULATE),
        result_text,
        chart_single,
        chart_row,
    )
    
    chart_row.visible = False
    chart_single.visible = True
    compute()


if __name__ == "__main__":
    ft.run(main)