import io
import base64
import re
import numpy as np
import flet as ft
from matplotlib.figure import Figure
from scipy.optimize import minimize


def banner(title: str, width: int = 60, char: str = "=") -> str:
    return f"{char * width}\n{title}\n{char * width}"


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


def block_scipy_compare(
    scipy_label: str,
    x: np.ndarray,
    f_val: float,
    decimals: int = 10,
) -> str:
    lines = [banner(f"СРАВНЕНИЕ СО SCIPY ({scipy_label})")]
    lines.append("Точка минимума (SciPy):")
    lines.extend([f"  scipy {s}" for s in format_coords(x, decimals)])
    lines.append(f"  scipy f(x) = {f_val:.{decimals}f}")
    return "\n".join(lines)


def block_comparison_table(
    headers: list[str],
    row_own: list,
    row_scipy: list,
) -> str:
    lines = [banner("СРАВНИТЕЛЬНАЯ ТАБЛИЦА")]
    
    col_widths = []
    for i in range(len(headers)):
        max_len = len(headers[i])
        if len(row_own) > i:
            max_len = max(max_len, len(str(row_own[i])))
        if len(row_scipy) > i:
            max_len = max(max_len, len(str(row_scipy[i])))
        col_widths.append(max_len + 2)
    
    header_line = ""
    for i, h in enumerate(headers):
        header_line += h.ljust(col_widths[i])
    
    sep_line = "-" * sum(col_widths)
    
    own_line = ""
    for i, val in enumerate(row_own):
        if i < len(col_widths):
            own_line += str(val).ljust(col_widths[i])
    
    scipy_line = ""
    for i, val in enumerate(row_scipy):
        if i < len(col_widths):
            scipy_line += str(val).ljust(col_widths[i])
    
    lines.extend([header_line, sep_line, own_line, scipy_line])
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


def plot_1d_optimization(
    f_expr: str,
    history: list[np.ndarray],
    x_opt: np.ndarray,
    eval_nd,
    var_names: list[str],
    title: str = "Одномерная оптимизация",
    x_sci: np.ndarray | None = None,
    bounds: dict = None,
    x0: np.ndarray = None,
) -> Figure:
    hist_x = np.array([float(p[0]) for p in history])
    hist_y = np.array([_f_at(eval_nd, f_expr, p, var_names) for p in history])
    
    # Определяем диапазон для графика по X
    if bounds and var_names[0] in bounds:
        x_min_bound, x_max_bound = bounds[var_names[0]]
        x_min = x_min_bound
        x_max = x_max_bound
        span = x_max - x_min
        x_min -= span * 0.2
        x_max += span * 0.2
    else:
        all_x = []
        all_x.extend(hist_x)
        all_x.append(x_opt[0])
        if x_sci is not None:
            all_x.append(x_sci[0])
        if x0 is not None:
            all_x.append(x0[0])
        
        x_min = min(all_x)
        x_max = max(all_x)
        span = x_max - x_min
        if span < 0.5:
            span = 0.5
        x_min -= span * 0.4
        x_max += span * 0.4
    
    # Создаем точки для графика функции
    x_plot = np.linspace(x_min, x_max, 500)
    y_plot = np.array([_f_at(eval_nd, f_expr, np.array([x]), var_names) for x in x_plot])
    
    # Значения функции в ключевых точках
    f_opt = _f_at(eval_nd, f_expr, x_opt, var_names)
    f_start = hist_y[0] if len(hist_y) > 0 else _f_at(eval_nd, f_expr, x0, var_names)
    
    # Определяем диапазон по Y с учетом всех важных точек
    all_y_points = list(y_plot) + [f_opt, f_start]
    if x_sci is not None:
        f_sci = _f_at(eval_nd, f_expr, x_sci, var_names)
        all_y_points.append(f_sci)
    
    y_min = min(all_y_points)
    y_max = max(all_y_points)
    
    # Добавляем отступы
    y_range = y_max - y_min
    if y_range < 1:
        y_range = 1
    y_min -= y_range * 0.25
    y_max += y_range * 0.25
    
    fig = Figure(figsize=(10, 6), dpi=100)
    ax = fig.add_subplot(1, 1, 1)
    
    # График функции
    ax.plot(x_plot, y_plot, 'b-', linewidth=2, label='f(x)')
    
    # Точки траектории
    ax.plot(hist_x, hist_y, 'ro-', markersize=6, linewidth=1.5, 
            label='Траектория поиска', markevery=1)
    
    # Границы (если есть)
    if bounds and var_names[0] in bounds:
        x_min_b, x_max_b = bounds[var_names[0]]
        ax.axvline(x=x_min_b, color='gray', linestyle='--', alpha=0.7, label='Границы')
        ax.axvline(x=x_max_b, color='gray', linestyle='--', alpha=0.7)
        ax.axvspan(x_min_b, x_max_b, alpha=0.08, color='green')
    
    # Стартовая точка (без плашки)
    if len(hist_x) > 0:
        ax.plot(hist_x[0], hist_y[0], 'go', markersize=12, label='Стартовая точка')
    
    # Минимум (свой метод) с плашкой
    ax.plot(x_opt[0], f_opt, 'r*', markersize=16, label='Минимум (свой метод)')
    ax.annotate(f'x* = {x_opt[0]:.6f}\nf* = {f_opt:.6f}', 
                xy=(x_opt[0], f_opt),
                xytext=(x_opt[0] + (x_max - x_min) * 0.02, 
                       f_opt - (y_max - y_min) * 0.05),
                fontsize=10,
                bbox=dict(boxstyle='round,pad=0.4', facecolor='yellow', alpha=0.9),
                ha='left')
    
    # Минимум (SciPy) без плашки
    if x_sci is not None:
        f_sci = _f_at(eval_nd, f_expr, x_sci, var_names)
        ax.plot(x_sci[0], f_sci, 'kx', markersize=14, markeredgewidth=2, label='Минимум (SciPy)')
    
    # Вертикальная линия в точке минимума
    ax.axvline(x=x_opt[0], color='red', linestyle=':', alpha=0.5, linewidth=1)
    
    ax.set_ylim(y_min, y_max)
    ax.set_xlabel(var_names[0], fontsize=12)
    ax.set_ylabel('f(x)', fontsize=12)
    ax.set_title(title, fontsize=14)
    ax.grid(True, alpha=0.3)
    ax.legend(loc='best')
    
    fig.tight_layout()
    return fig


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
    x0: np.ndarray = None,
) -> Figure:
    
    all_x = [p[0] for p in history] + [x_opt[0]]
    all_y = [p[1] for p in history] + [x_opt[1]]
    if x_sci is not None:
        all_x.append(x_sci[0])
        all_y.append(x_sci[1])
    if x0 is not None:
        all_x.append(x0[0])
        all_y.append(x0[1])
    
    x_min, x_max = min(all_x) - 1.5, max(all_x) + 1.5
    y_min, y_max = min(all_y) - 1.5, max(all_y) + 1.5
    
    if x_max - x_min < 2.0:
        center = (x_min + x_max) / 2
        x_min = center - 2.0
        x_max = center + 2.0
    
    if y_max - y_min < 2.0:
        center = (y_min + y_max) / 2
        y_min = center - 2.0
        y_max = center + 2.0
    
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


def eval_nd(expr: str, vars_dict: dict) -> float:
    env = {**SAFE_MATH, **{k: float(v) for k, v in vars_dict.items()}}
    return float(eval(expr, {"__builtins__": {}}, env))


# ==================== ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ====================

def svenn_method(phi, x0=0.0, h=0.1):
    """Метод Свенна для поиска интервала унимодальности"""
    f0 = phi(x0)
    fm = phi(x0 - h)
    fp = phi(x0 + h)
    
    if fm <= f0 >= fp:
        for _ in range(5):
            h *= 2
            fm = phi(x0 - h)
            fp = phi(x0 + h)
            if not (fm <= f0 >= fp):
                break
        else:
            return x0 - h, x0 + h, 0
    
    if fm >= f0 <= fp:
        return x0 - h, x0 + h, 0
    
    if fm >= f0 >= fp:
        t = h
        a = x0
        x_curr = x0 + h
    else:
        t = -h
        b = x0
        x_curr = x0 - h
    
    k_iter = 1
    while k_iter < 100:
        x_next = x_curr + (2**k_iter) * t
        if phi(x_next) < phi(x_curr):
            if t > 0:
                a = x_curr
            else:
                b = x_curr
            x_curr = x_next
            k_iter += 1
        else:
            if t > 0:
                b = x_next
            else:
                a = x_next
            if a > b:
                a, b = b, a
            return a, b, k_iter
    
    return x0 - h, x0 + h, 0


def bisection_method(phi, a, b, eps=1e-4):
    k_iter = 0
    while k_iter < 100:
        if abs(b - a) < eps:
            break
        
        x1 = a + (b - a) / 4
        x2 = b - (b - a) / 4
        f1 = phi(x1)
        f2 = phi(x2)
        
        if f1 < f2:
            b = x2
        else:
            a = x1
        
        k_iter += 1
    
    h_star = (a + b) / 2
    return h_star, k_iter


def optimal_step(f_vec, x, p, tol=1e-4):
    def phi(h):
        return f_vec(x + h * p)
    
    a, b, _ = svenn_method(phi, x0=0.0, h=0.1)
    h_star, _ = bisection_method(phi, a, b, eps=tol)
    
    if h_star <= 0:
        h_star = abs(h_star)
    
    return h_star


def gradient_fd(f_vec, x, dx=1e-4):
    n = len(x)
    grad = np.zeros(n)
    for i in range(n):
        xp = x.copy()
        xm = x.copy()
        xp[i] += dx
        xm[i] -= dx
        grad[i] = (f_vec(xp) - f_vec(xm)) / (2 * dx)
    return grad


def hessian_fd(f_vec, x, dx=1e-4):
    n = len(x)
    H = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            x1 = x.copy()
            x2 = x.copy()
            x3 = x.copy()
            x4 = x.copy()
            x1[i] += dx
            x1[j] += dx
            x2[i] += dx
            x2[j] -= dx
            x3[i] -= dx
            x3[j] += dx
            x4[i] -= dx
            x4[j] -= dx
            f1 = f_vec(x1)
            f2 = f_vec(x2)
            f3 = f_vec(x3)
            f4 = f_vec(x4)
            H[i, j] = (f1 - f2 - f3 + f4) / (4 * dx**2)
    return H


def is_positive_definite(H):
    try:
        np.linalg.cholesky(H)
        return True
    except np.linalg.LinAlgError:
        return False


def newton_raphson(
    f_expr: str,
    x_start: np.ndarray,
    var_names: list[str],
    tol: float = 1e-4,
    dx: float = 1e-4,
    max_iter: int = 1000,
    bounds: dict = None,
) -> tuple[np.ndarray, float, int, list[np.ndarray]]:

    # ШАГ 1
    n = len(x_start)
    x = x_start.astype(float).copy()  
    history = [x.copy()]
    
    # ШАГ 2
    k = 0

    def f_vec(pt):
        return eval_nd(f_expr, {var_names[i]: pt[i] for i in range(n)})

    # ШАГ 8 (цикл)
    while k < max_iter:
        
        # ШАГ 3
        grad = gradient_fd(f_vec, x, dx)
        
        # ШАГ 4
        grad_norm = np.linalg.norm(grad)
        if grad_norm <= tol:
            break

        # ШАГ 5
        H = hessian_fd(f_vec, x, dx)
        
        # ШАГ 6
        if is_positive_definite(H):
            try:
                p = np.linalg.solve(H, -grad)
            except np.linalg.LinAlgError:
                p = -grad
        else:
            p = -grad

        # ШАГ 7
        numerator = np.dot(grad, p)
        Hp = H @ p
        denominator = np.dot(Hp, p)
        
        if abs(denominator) > 1e-12:
            h = numerator / denominator
        else:
            h = 0.001
        
        if abs(h) > 10.0:
            h = 10.0 if h > 0 else -10.0

        # ШАГ 8
        x_new = x + h * p

        if bounds:
            for i in range(n):
                if var_names[i] in bounds:
                    x_min, x_max = bounds[var_names[i]]
                    x_new[i] = max(x_min, min(x_max, x_new[i]))

        x = x_new
        history.append(x.copy())
        
        k += 1

    f_opt = f_vec(x)
    return x, f_opt, k, history

def scipy_newton(f_expr: str, x0: np.ndarray, var_names: list[str], tol: float, bounds: dict = None):
    def f(x):
        x = np.array(x, dtype=float)
        vars_dict = {var_names[i]: x[i] for i in range(len(x))}
        return eval_nd(f_expr, vars_dict)
    
    def grad(x):
        n = len(x)
        g = np.zeros(n)
        dx = 1e-4
        for i in range(n):
            xp = x.copy()
            xm = x.copy()
            xp[i] += dx
            xm[i] -= dx
            g[i] = (f(xp) - f(xm)) / (2 * dx)
        return g
    
    def hess(x):
        n = len(x)
        H = np.zeros((n, n))
        dx = 1e-4
        for i in range(n):
            for j in range(n):
                x1, x2, x3, x4 = x.copy(), x.copy(), x.copy(), x.copy()
                x1[i] += dx
                x1[j] += dx
                x2[i] += dx
                x2[j] -= dx
                x3[i] -= dx
                x3[j] += dx
                x4[i] -= dx
                x4[j] -= dx
                H[i, j] = (f(x1) - f(x2) - f(x3) + f(x4)) / (4 * dx**2)
        return H
    
    if bounds:
        bounds_list = []
        for name in var_names:
            if name in bounds:
                bounds_list.append(bounds[name])
            else:
                bounds_list.append((None, None))
        return minimize(
            f,
            x0.astype(float),
            method="L-BFGS-B",
            bounds=bounds_list,
            options={"gtol": tol, "maxiter": 5000, "disp": False},
        )
    else:
        try:
            return minimize(
                f,
                x0.astype(float),
                method="Newton-CG",
                jac=grad,
                hess=hess,
                options={"xtol": tol, "maxiter": 5000, "disp": False},
            )
        except Exception:
            return minimize(
                f,
                x0.astype(float),
                method="BFGS",
                options={"gtol": tol, "maxiter": 5000, "disp": False},
            )


def build_report(
    expr: str,
    x0: np.ndarray,
    x_opt: np.ndarray,
    f_opt: float,
    iters: int,
    tol: float,
    var_names: list[str],
    bounds: dict = None,
) -> str:
    try:
        sci = scipy_newton(expr, x0, var_names, tol, bounds)
    except Exception:
        sci = None
    
    n = len(x0)

    lines = [
        block_results("Ньютон—Рафсон (собственная реализация)", x_opt, f_opt, iters),
    ]
    
    if sci is not None and sci.success and len(sci.x) >= n:
        lines.append("")
        lines.append(block_scipy_compare("method='Newton-CG' (Ньютон-Рафсон)", sci.x, float(sci.fun)))

        headers = [""] + [f"x{i}" for i in range(n)] + ["f(x)", "итерации"]
        own_row = ["Свой метод"] + [f"{x_opt[i]:.8f}" for i in range(n)] + [
            f"{f_opt:.10f}",
            str(iters),
        ]
        
        sci_row = ["SciPy"] + [f"{sci.x[i]:.8f}" for i in range(n)] + [
            f"{sci.fun:.10f}",
            str(getattr(sci, "nit", "—")),
        ]
        
        lines.extend(["", block_comparison_table(headers, own_row, sci_row), ""])
        lines.extend([
            banner("ОТКЛОНЕНИЯ"),
            f"  |f_own − f_scipy| = {abs(f_opt - float(sci.fun)):.2e}",
            f"  ||x_own − x_scipy|| = {np.linalg.norm(x_opt - sci.x):.2e}",
        ])
    else:
        lines.append("\n(Сравнение со SciPy недоступно)")
    
    return "\n".join(lines)


# ==================== ИНТЕРФЕЙС ====================

def main(page: ft.Page):
    page.title = "Лаб. 5 — Ньютон—Рафсон"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.scroll = ft.ScrollMode.AUTO
    page.window.width = 1100
    page.window.height = 1050

    func_field = ft.TextField(
        label="f(x1, x2, ...) или f(x)",
        value="(x1**2 + x2 - 11)**2 + (x1 + x2**2 - 7)**2",
        expand=True,
    )
    start_field = ft.TextField(label="Начальная точка", value="0, 0", width=200)
    bounds_field = ft.TextField(
        label="Границы (x1: -5, 5; x2: 0, 10)", 
        value="", 
        width=300,
        hint_text="x1: -5, 5; x2: 0, 10"
    )
    tol_field = ft.TextField(label="Допуск ε", value="1e-4", width=120)
    result_text = ft.Text("", size=12, selectable=True, font_family="Consolas")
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
            
            tol = float(tol_field.value)

            x_opt, f_opt, iters, history = newton_raphson(
                expr, x0, var_names, tol=tol, bounds=bounds
            )
            result_text.value = build_report(expr, x0, x_opt, f_opt, iters, tol, var_names, bounds)

            try:
                sci = scipy_newton(expr, x0, var_names, tol, bounds)
            except Exception:
                sci = None
            
            n_vars = len(var_names)
            
            if n_vars == 1:
                chart_image.src = fig_to_image_src(
                    plot_1d_optimization(
                        expr,
                        history,
                        x_opt,
                        eval_nd,
                        var_names,
                        "Метод Ньютона—Рафсона (1D)",
                        sci.x if sci is not None and len(sci.x) == 1 else None,
                        bounds,
                        x0=x0,
                    )
                )
                chart_image.visible = True
            elif n_vars == 2:
                chart_image.src = fig_to_image_src(
                    plot_optimization_3d(
                        expr,
                        history,
                        x_opt,
                        "Метод Ньютона—Рафсона",
                        eval_nd,
                        var_names,
                        sci.x if sci is not None else None,
                        bounds=bounds,
                        x0=x0,
                    )
                )
                chart_image.visible = True
            else:
                chart_image.visible = False
                result_text.value += f"\n\n(График только для 1 или 2 переменных, у вас {n_vars})"
            
            page.update()
        except Exception as ex:
            result_text.value = f"Ошибка: {ex}"
            import traceback
            traceback.print_exc()
            page.update()

    page.add(
        ft.Text("Методы второго порядка — Ньютон—Рафсон", size=22, weight=ft.FontWeight.BOLD),
        func_field,
        ft.Row([start_field, bounds_field]),
        ft.Row([tol_field]),
        ft.ElevatedButton("Минимизировать", on_click=compute, icon=ft.Icons.TRENDING_DOWN),
        result_text,
        chart_image,
    )
    compute()


if __name__ == "__main__":
    ft.run(main)