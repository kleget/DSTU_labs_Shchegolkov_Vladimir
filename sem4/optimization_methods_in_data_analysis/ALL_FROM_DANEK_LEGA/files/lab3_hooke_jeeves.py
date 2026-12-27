import io
import base64
import re
import numpy as np
import flet as ft
from matplotlib.figure import Figure
from scipy.optimize import minimize


def banner(title: str, width: int = 60, char: str = "=") -> str:
    return f"{char * width}\n{title}\n{char * width}"


def _is_number(v) -> bool:
    if isinstance(v, (int, float, np.floating, np.integer)):
        return True
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


def table(headers: list[str], rows: list[list], widths: list[int] | None = None) -> str:
    if not rows:
        return "(нет данных)"
    n = len(headers)
    if widths is None:
        widths = []
        for j in range(n):
            w = len(headers[j])
            for row in rows:
                w = max(w, len(str(row[j])))
            widths.append(w + 2)

    def fmt_row(cells: list, align_right_from: int = 1) -> str:
        parts = []
        for j, cell in enumerate(cells):
            s = str(cell)
            if j >= align_right_from and _is_number(cell):
                parts.append(s.rjust(widths[j]))
            else:
                parts.append(s.ljust(widths[j]))
        return "".join(parts)

    lines = [fmt_row(headers, align_right_from=99), "-" * sum(widths)]
    for row in rows:
        lines.append(fmt_row(row))
    return "\n".join(lines)


def format_coords(x: np.ndarray, decimals: int = 10) -> list[str]:
    return [f"x[{i}] = {float(x[i]):.{decimals}f}" for i in range(len(x))]


def block_results(
    method_label: str,
    x: np.ndarray,
    f_val: float,
    iterations: int,
    decimals: int = 10,
) -> str:
    lines = [banner("РЕЗУЛЬТАТЫ"), f"Метод: {method_label}", "Найденная точка минимума:"]
    lines.extend(format_coords(x, decimals))
    lines.append(f"Значение функции: {f_val:.{decimals}f}")
    lines.append(f"Количество итераций: {iterations}")
    return "\n".join(lines)


def block_reference_compare(
    method_label: str,
    x: np.ndarray,
    f_val: float,
    decimals: int = 10,
) -> str:
    lines = [banner(f"СРАВНЕНИЕ ({method_label})")]
    lines.append("Точка минимума (эталон):")
    lines.extend([f"  {s}" for s in format_coords(x, decimals)])
    lines.append(f"  f(x) = {f_val:.{decimals}f}")
    return "\n".join(lines)


def block_comparison_table(
    headers: list[str],
    row_own: list,
    row_scipy: list,
) -> str:
    lines = [banner("СРАВНИТЕЛЬНАЯ ТАБЛИЦА"), table(headers, [row_own, row_scipy])]
    return "\n".join(lines)


def detect_variables(expr: str) -> list[str]:
    pattern = r'x(\d+)'
    matches = re.findall(pattern, expr)
    if matches:
        numbers = sorted(set(int(m) for m in matches))
        return [f'x{i}' for i in numbers]
    
    if 'x' in expr:
        x_pattern = r'\bx\b'
        if re.search(x_pattern, expr):
            return ['x']
    
    return ['x1']


def parse_bounds(bounds_str: str, var_names: list[str]) -> dict:
    bounds = {}
    if not bounds_str or bounds_str.strip() == "":
        return bounds
    
    parts = [p.strip() for p in bounds_str.split(';') if p.strip()]
    
    for part in parts:
        if ':' in part:
            name, values = part.split(':', 1)
            name = name.strip()
            vals = [float(v.strip()) for v in values.split(',') if v.strip()]
            if len(vals) == 2:
                bounds[name] = (min(vals), max(vals))
        else:
            vals = [float(v.strip()) for v in part.split(',') if v.strip()]
            if len(vals) == 2:
                idx = len(bounds)
                if idx < len(var_names):
                    bounds[var_names[idx]] = (min(vals), max(vals))
    
    return bounds


def _f_at(eval_nd, f_expr: str, pt: np.ndarray, var_names: list[str] = None) -> float:
    if var_names is None:
        var_names = [f"x{i+1}" for i in range(len(pt))]
    vars_dict = {var_names[i]: float(pt[i]) for i in range(len(pt))}
    return eval_nd(f_expr, vars_dict)


SAFE_MATH = {
    "np": np,
    "sin": np.sin,
    "cos": np.cos,
    "tan": np.tan,
    "exp": np.exp,
    "log": np.log,
    "sqrt": np.sqrt,
    "abs": np.abs,
    "pi": np.pi,
    "e": np.e,
}


def fig_to_base64(fig: Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110, bbox_inches="tight")
    buf.seek(0)
    return base64.b64encode(buf.read()).decode()


def fig_to_image_src(fig: Figure) -> str:
    return f"data:image/png;base64,{fig_to_base64(fig)}"


_EMPTY_CHART = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def make_figure(width=7, height=4.5) -> Figure:
    return Figure(figsize=(width, height), dpi=100)


def eval_nd(expr: str, vars_dict: dict) -> float:
    env = {**SAFE_MATH, **{k: float(v) for k, v in vars_dict.items()}}
    return float(eval(expr, {"__builtins__": {}}, env))


def exploratory_search(
    f,
    x: np.ndarray,
    delta: float,
    bounds: dict = None,
    var_names: list[str] = None,
    eps: float = 1e-8,
    d: float = 2.0,
) -> tuple[np.ndarray, float]:
    n = len(x)
    x_curr = x.copy()
    h = float(delta)
    
    while h >= eps:
        x_old = x_curr.copy()
        
        for i in range(n):
            if bounds and var_names and var_names[i] in bounds:
                x_min, x_max = bounds[var_names[i]]
            else:
                x_min, x_max = -np.inf, np.inf
            
            x_pos = x_curr.copy()
            x_pos[i] += h
            if x_pos[i] <= x_max:
                f_pos = f(x_pos)
                if f_pos < f(x_curr):
                    x_curr = x_pos
                    continue
            
            x_neg = x_curr.copy()
            x_neg[i] -= h
            if x_neg[i] >= x_min:
                f_neg = f(x_neg)
                if f_neg < f(x_curr):
                    x_curr = x_neg
                    continue
        
        if np.array_equal(x_curr, x_old):
            h = h / d
        else:
            return x_curr, h
    
    return x_curr, h


def hooke_jeeves(
    f_expr: str,
    x_start: np.ndarray,
    var_names: list[str],
    delta0: float = 0.5,
    tol: float = 1e-6,
    max_iter: int = 5000,
    bounds: dict = None,
    reduction_factor: float = 2.0,
    pattern_factor: float = 2.0,
) -> tuple[np.ndarray, float, int, list[np.ndarray]]:
    
    # шаг 1
    n = len(x_start)

    def f(x):
        return eval_nd(f_expr, {var_names[i]: x[i] for i in range(n)})

    # шаг 2 и 3
    x_base = x_start.astype(float).copy()
    h = np.array([delta0] * n)
    history = [x_base.copy()]
    it = 0
    
    while it < max_iter:
        x_old_base = x_base.copy()
        x_current = x_base.copy()
        search_success = False
        
        # шаг 4
        for i in range(n):
            # шаг 5
            x_pos = x_current.copy()
            x_pos[i] += h[i]
            
            if bounds and var_names[i] in bounds:
                x_min, x_max = bounds[var_names[i]]
                x_pos[i] = max(x_min, min(x_max, x_pos[i]))
            
            # шаг 6
            if f(x_pos) < f(x_current):
                x_current = x_pos
                search_success = True
                continue
            
            # шаг 7
            x_neg = x_current.copy()
            x_neg[i] -= h[i]
            
            if bounds and var_names[i] in bounds:
                x_min, x_max = bounds[var_names[i]]
                x_neg[i] = max(x_min, min(x_max, x_neg[i]))
            if f(x_neg) < f(x_current):
                x_current = x_neg
                search_success = True
        
        # шаг 8 и 9
        if not search_success or np.array_equal(x_current, x_old_base):
            h = h / reduction_factor
            
            # шаг 11
            if np.all(h < tol):
                x_base = x_current
                break
            
            continue
        
        # шаг 10
        x_pattern = x_current + pattern_factor * (x_current - x_old_base)
        
        if bounds:
            for i in range(n):
                if var_names[i] in bounds:
                    x_min, x_max = bounds[var_names[i]]
                    x_pattern[i] = max(x_min, min(x_max, x_pattern[i]))
        
        # шаг 11
        if f(x_pattern) < f(x_current):
            x_base = x_pattern
        else:
            x_base = x_current
        
        history.append(x_base.copy())
        it += 1
        
        if np.all(h < tol):
            break
    
    return x_base, f(x_base), it, history

def scipy_reference(
    f_expr: str,
    x0: np.ndarray,
    var_names: list[str],
    tol: float,
    bounds: dict = None,
) -> tuple[np.ndarray, float, int]:
    n = len(x0)
    
    def f(x):
        return eval_nd(f_expr, {var_names[i]: x[i] for i in range(n)})
    
    bnds = None
    if bounds:
        bnds = []
        for var in var_names:
            if var in bounds:
                bnds.append(bounds[var])
            else:
                bnds.append((None, None))
    
    result = minimize(
        f, 
        x0, 
        method='BFGS',
        tol=tol,
        bounds=bnds,
        options={'maxiter': 1000}
    )
    
    return result.x, result.fun, result.nit


def build_report(
    expr: str,
    x0: np.ndarray,
    x_opt: np.ndarray,
    f_opt: float,
    iters: int,
    tol: float,
    h0: float,
    var_names: list[str],
    bounds: dict = None,
) -> tuple[str, np.ndarray]:
    x_ref, f_ref, ref_iters = scipy_reference(expr, x0, var_names, tol, bounds=bounds)
    n = len(x0)

    lines = [
        block_results("Хук—Дживс (собственная реализация)", x_opt, f_opt, iters),
        "",
        block_reference_compare("SciPy (BFGS)", x_ref, f_ref),
    ]

    headers = [""] + [f"x{i}" for i in range(n)] + ["f(x)", "итерации"]
    own_row = ["Хук—Дживс"] + [f"{x_opt[i]:.8f}" for i in range(n)] + [
        f"{f_opt:.10f}",
        str(iters),
    ]
    ref_row = ["SciPy BFGS"] + [f"{x_ref[i]:.8f}" for i in range(n)] + [
        f"{f_ref:.10f}",
        str(ref_iters),
    ]
    lines.extend(["", block_comparison_table(headers, own_row, ref_row), ""])
    lines.extend([
        banner("ОТКЛОНЕНИЯ"),
        f"  |f_own − f_ref| = {abs(f_opt - f_ref):.2e}",
        f"  ||x_own − x_ref|| = {np.linalg.norm(x_opt - x_ref):.2e}",
    ])
    return "\n".join(lines), x_ref


def plot_1d_optimization(
    f_expr: str,
    history: list[np.ndarray],
    x_opt: np.ndarray,
    eval_nd,
    var_names: list[str],
    title: str = "Одномерная оптимизация",
    x_sci: np.ndarray | None = None,
    bounds: dict = None,
) -> Figure:
    hist_x = np.array([float(p[0]) for p in history])
    hist_y = np.array([_f_at(eval_nd, f_expr, p, var_names) for p in history])
    
    if bounds and var_names[0] in bounds:
        x_min, x_max = bounds[var_names[0]]
        margin = (x_max - x_min) * 0.1
        x_min -= margin
        x_max += margin
    else:
        all_x = list(hist_x) + [x_opt[0]]
        if x_sci is not None:
            all_x.append(x_sci[0])
        
        x_min = min(all_x)
        x_max = max(all_x)
        
        if x_max - x_min < 1.0:
            center = (x_min + x_max) / 2
            half_range = max(1.0, abs(x_max - x_min) * 2)
            x_min = center - half_range
            x_max = center + half_range
        else:
            margin = (x_max - x_min) * 0.2
            x_min -= margin
            x_max += margin
    
    x_plot = np.linspace(x_min, x_max, 500)
    y_plot = np.array([_f_at(eval_nd, f_expr, np.array([x]), var_names) for x in x_plot])
    
    f_opt = _f_at(eval_nd, f_expr, x_opt, var_names)
    f_min = min(f_opt, min(y_plot))
    
    y_max_display = f_min + 30
    
    f_start = hist_y[0]
    if f_start > y_max_display:
        y_max_display = f_start + (f_start - f_min) * 0.2
    
    for y in hist_y:
        if y > y_max_display:
            y_max_display = y + (y - f_min) * 0.2
    
    y_max_display += abs(y_max_display - f_min) * 0.1
    y_min_display = f_min - abs(f_min) * 0.1 - 0.5
    if y_min_display > f_min - 1:
        y_min_display = f_min - 1
    
    fig = Figure(figsize=(10, 6), dpi=100)
    ax = fig.add_subplot(1, 1, 1)
    
    ax.plot(x_plot, y_plot, 'b-', linewidth=2, label='f(x)')
    ax.plot(hist_x, hist_y, 'ro-', markersize=6, linewidth=1.5, 
            label='Траектория поиска', markevery=1)
    
    if bounds and var_names[0] in bounds:
        x_min_b, x_max_b = bounds[var_names[0]]
        ax.axvline(x=x_min_b, color='gray', linestyle='--', alpha=0.5, label='Границы')
        ax.axvline(x=x_max_b, color='gray', linestyle='--', alpha=0.5)
        ax.fill_betweenx([y_min_display, y_max_display], x_min_b, x_max_b, alpha=0.1, color='green')
    
    ax.plot(hist_x[0], hist_y[0], 'go', markersize=10, label='Старт')
    ax.annotate(f'x₀ = {hist_x[0]:.3f}', 
                xy=(hist_x[0], hist_y[0]),
                xytext=(hist_x[0], hist_y[0] + abs(hist_y[0] - y_min_display) * 0.05 + 0.5),
                ha='center', fontsize=9)
    
    ax.plot(x_opt[0], f_opt, 'r*', markersize=14, label='Минимум (свой)')
    ax.annotate(f'x* = {x_opt[0]:.4f}\nf = {f_opt:.4f}', 
                xy=(x_opt[0], f_opt),
                xytext=(x_opt[0] + 0.3, f_opt + abs(f_opt - y_min_display) * 0.05 + 0.5),
                ha='center', fontsize=9,
                bbox=dict(boxstyle='round,pad=0.3', facecolor='yellow', alpha=0.7))
    
    if x_sci is not None:
        f_sci = _f_at(eval_nd, f_expr, x_sci, var_names)
        ax.plot(x_sci[0], f_sci, 'kx', markersize=12, label='Минимум (эталон)')
    
    ax.set_ylim(y_min_display, y_max_display)
    ax.set_xlabel(var_names[0])
    ax.set_ylabel('f(x)')
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    ax.legend(loc='best')
    
    fig.tight_layout()
    return fig


def _grid_and_z(
    f_expr: str,
    eval_nd,
    history: list[np.ndarray],
    var_names: list[str],
    bounds: dict = None,
    margin: float = 1.5,
    grid_size: int = 60,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    xs = [p[0] for p in history]
    ys = [p[1] for p in history]
    
    if bounds and var_names[0] in bounds:
        x_min, x_max = bounds[var_names[0]]
    else:
        x_min, x_max = min(xs) - margin, max(xs) + margin
    
    if bounds and var_names[1] in bounds:
        y_min, y_max = bounds[var_names[1]]
    else:
        y_min, y_max = min(ys) - margin, max(ys) + margin
    
    gx = np.linspace(x_min, x_max, grid_size)
    gy = np.linspace(y_min, y_max, grid_size)
    X, Y = np.meshgrid(gx, gy)
    Z = np.zeros_like(X)
    for i in range(X.shape[0]):
        for j in range(X.shape[1]):
            vars_dict = {var_names[0]: X[i, j], var_names[1]: Y[i, j]}
            for k in range(2, len(var_names)):
                vars_dict[var_names[k]] = history[-1][k] if history else 0.0
            Z[i, j] = eval_nd(f_expr, vars_dict)
    return X, Y, Z


def plot_optimization_3d(
    f_expr: str,
    history: list[np.ndarray],
    x_opt: np.ndarray,
    title: str,
    eval_nd,
    var_names: list[str],
    x_sci: np.ndarray | None = None,
    ref_label: str = "эталон",
    bounds: dict = None,
) -> Figure:
    all_x = [p[0] for p in history] + [x_opt[0]]
    all_y = [p[1] for p in history] + [x_opt[1]]
    if x_sci is not None:
        all_x.append(x_sci[0])
        all_y.append(x_sci[1])
    
    if bounds and var_names[0] in bounds:
        x_min, x_max = bounds[var_names[0]]
    else:
        x_min, x_max = min(all_x), max(all_x)
        if x_max - x_min < 0.5:
            center = (x_min + x_max) / 2
            half_range = max(1.0, abs(x_max - x_min) * 2)
            x_min = center - half_range
            x_max = center + half_range
        else:
            margin = (x_max - x_min) * 0.2
            x_min -= margin
            x_max += margin
    
    if bounds and var_names[1] in bounds:
        y_min, y_max = bounds[var_names[1]]
    else:
        y_min, y_max = min(all_y), max(all_y)
        if y_max - y_min < 0.5:
            center = (y_min + y_max) / 2
            half_range = max(1.0, abs(y_max - y_min) * 2)
            y_min = center - half_range
            y_max = center + half_range
        else:
            margin = (y_max - y_min) * 0.2
            y_min -= margin
            y_max += margin
    
    gx = np.linspace(x_min, x_max, 60)
    gy = np.linspace(y_min, y_max, 60)
    X, Y = np.meshgrid(gx, gy)
    Z = np.zeros_like(X)
    for i in range(X.shape[0]):
        for j in range(X.shape[1]):
            vars_dict = {var_names[0]: X[i, j], var_names[1]: Y[i, j]}
            for k in range(2, len(var_names)):
                vars_dict[var_names[k]] = history[-1][k] if history else 0.0
            Z[i, j] = eval_nd(f_expr, vars_dict)
    
    hist = np.array(history)
    z_hist = np.array([_f_at(eval_nd, f_expr, p, var_names) for p in history])
    
    z_min = min(np.min(Z), min(z_hist))
    z_max_display = z_min + 30
    
    if len(hist) > 0:
        z_start = z_hist[0]
        if z_start > z_max_display:
            z_max_display = z_start + (z_start - z_min) * 0.2
    
    for z in z_hist:
        if z > z_max_display:
            z_max_display = z + (z - z_min) * 0.2
    
    z_max_display += abs(z_max_display - z_min) * 0.1
    Z_clipped = Z.copy()
    Z_clipped[Z > z_max_display] = z_max_display

    fig = Figure(figsize=(14, 6), dpi=100)

    ax3 = fig.add_subplot(1, 2, 1, projection="3d")
    ax3.plot_surface(X, Y, Z_clipped, cmap="viridis", alpha=0.85, linewidth=0, antialiased=True)
    ax3.plot(hist[:, 0], hist[:, 1], z_hist, color="red", marker="o", linewidth=2, markersize=4)
    ax3.scatter(hist[0, 0], hist[0, 1], z_hist[0], color="green", s=80, label="Старт")
    ax3.scatter(
        hist[-1, 0],
        hist[-1, 1],
        z_hist[-1],
        color="crimson",
        marker="*",
        s=120,
        label="Финиш",
    )
    ax3.set_zlim(z_min, z_max_display)
    ax3.set_title("Поверхность функции")
    ax3.set_xlabel(var_names[0])
    ax3.set_ylabel(var_names[1])
    ax3.set_zlabel("f(x)")
    ax3.legend(fontsize=8)

    ax2 = fig.add_subplot(1, 2, 2)
    contour = ax2.contour(X, Y, Z, levels=20, cmap="viridis")
    ax2.clabel(contour, inline=True, fontsize=7)
    ax2.plot(hist[:, 0], hist[:, 1], "r-o", markersize=4, lw=1.5, label="Траектория")
    ax2.plot(x_opt[0], x_opt[1], "g*", markersize=14, label="Минимум (свой)")
    if x_sci is not None:
        ax2.plot(x_sci[0], x_sci[1], "kx", markersize=10, label=f"Минимум ({ref_label})")
    ax2.set_title("Траектория поиска")
    ax2.set_xlabel(var_names[0])
    ax2.set_ylabel(var_names[1])
    ax2.legend(fontsize=8)
    ax2.grid(True, alpha=0.3)

    fig.suptitle(title, fontsize=13)
    fig.tight_layout()
    return fig


def main(page: ft.Page):
    page.title = "Лаб. 3 — Хук—Дживс"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.scroll = ft.ScrollMode.AUTO
    page.window.width = 1100
    page.window.height = 1000

    func_field = ft.TextField(
        label="f(x1, x2, ...) или f(x)",
        value="(x1 - 3)**2 + (x2 + 1)**2",
        expand=True,
    )
    start_field = ft.TextField(label="Начальная точка", value="0, 0", width=200)
    bounds_field = ft.TextField(
        label="Границы (x1: -5, 5; x2: 0, 10)", 
        value="", 
        width=300,
        hint_text="x1: -5, 5; x2: 0, 10"
    )
    delta_field = ft.TextField(label="Начальный шаг Δ", value="0.5", width=140)
    tol_field = ft.TextField(label="Допуск", value="1e-6", width=120)
    result_text = ft.Text("", size=13, selectable=True, font_family="Consolas")
    chart_image = ft.Image(src=_EMPTY_CHART, fit=ft.BoxFit.CONTAIN)

    def compute(_=None):
        try:
            expr = func_field.value.strip()
            
            var_names = detect_variables(expr)
            
            start_values = [float(v.strip()) for v in start_field.value.replace(";", ",").split(",")]
            
            if len(start_values) < len(var_names):
                start_values.extend([0.0] * (len(var_names) - len(start_values)))
            elif len(start_values) > len(var_names):
                start_values = start_values[:len(var_names)]
            
            x0 = np.array(start_values)
            
            bounds = parse_bounds(bounds_field.value, var_names)
            
            delta0 = float(delta_field.value)
            tol = float(tol_field.value)

            x_opt, f_opt, iters, history = hooke_jeeves(
                expr, x0, var_names, delta0=delta0, tol=tol, bounds=bounds
            )
            text, x_ref = build_report(expr, x0, x_opt, f_opt, iters, tol, delta0, var_names, bounds)
            result_text.value = text

            n_vars = len(var_names)
            if n_vars == 1:
                chart_image.src = fig_to_image_src(
                    plot_1d_optimization(
                        expr,
                        history,
                        x_opt,
                        eval_nd,
                        var_names,
                        "Метод Хука—Дживса (1D)",
                        x_ref if len(x_ref) == 1 else None,
                        bounds,
                    )
                )
                chart_image.visible = True
            elif n_vars == 2:
                chart_image.src = fig_to_image_src(
                    plot_optimization_3d(
                        expr,
                        history,
                        x_opt,
                        "Метод Хука—Дживса",
                        eval_nd,
                        var_names,
                        x_ref,
                        ref_label="SciPy",
                        bounds=bounds,
                    )
                )
                chart_image.visible = True
            else:
                chart_image.visible = False
                result_text.value += f"\n\n(График только для 1 или 2 переменных, у вас {n_vars})"
            page.update()
        except Exception as ex:
            result_text.value = f"Ошибка: {ex}"
            page.update()

    page.add(
        ft.Text("Методы нулевого порядка — Хук—Дживс", size=22, weight=ft.FontWeight.BOLD),
        func_field,
        ft.Row([start_field, bounds_field]),
        ft.Row([delta_field, tol_field]),
        ft.ElevatedButton("Минимизировать", on_click=compute, icon=ft.Icons.TRENDING_DOWN),
        result_text,
        chart_image,
    )
    compute()


if __name__ == "__main__":
    ft.run(main)