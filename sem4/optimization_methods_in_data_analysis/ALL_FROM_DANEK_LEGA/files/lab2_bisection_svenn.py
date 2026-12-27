import io
import base64
import numpy as np
import flet as ft
from matplotlib.figure import Figure
from scipy.optimize import minimize_scalar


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


def block_scipy_compare(
    scipy_label: str,
    x: np.ndarray,
    f_val: float,
    extra_lines: list[str] | None = None,
    decimals: int = 10,
) -> str:
    lines = [banner(f"СРАВНЕНИЕ СО SCIPY ({scipy_label})")]
    if extra_lines:
        lines.extend(extra_lines)
    lines.append("Точка минимума (SciPy):")
    lines.extend([f"  scipy {s}" for s in format_coords(x, decimals)])
    lines.append(f"  scipy f(x) = {f_val:.{decimals}f}")
    return "\n".join(lines)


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


def eval_1d(expr: str, x: float) -> float:
    env = {**SAFE_MATH, "x": float(x)}
    return float(eval(expr, {"__builtins__": {}}, env))


def scipy_bounded_min(expr: str, a: float, b: float) -> tuple[float, float]:
    lo, hi = min(a, b), max(a, b)
    if lo == hi:
        hi = lo + 1e-6

    def f(x):
        return eval_1d(expr, x)

    res = minimize_scalar(f, bounds=(lo, hi), method="bounded")
    return float(res.x), float(res.fun)


def svenn_interval(
    f_expr: str,
    x0: float,
    delta: float,
    max_iter: int = 100,
    x_min_global: float | None = None,
    x_max_global: float | None = None,
) -> tuple[float, float, int, list[tuple[float, float]]]:
    history = [(x0, eval_1d(f_expr, x0))]
    f0 = history[0][1]
    fm = eval_1d(f_expr, x0 - delta)
    fp = eval_1d(f_expr, x0 + delta)
    history.extend([(x0 - delta, fm), (x0 + delta, fp)])

    k = 0
    if fm >= f0 <= fp:
        a, b = x0 - delta, x0 + delta
        if x_min_global is not None and x_max_global is not None:
            a = max(a, x_min_global)
            b = min(b, x_max_global)
            if a >= b:
                raise RuntimeError(f"Интервал Свенна [{x0-delta}, {x0+delta}] не входит в заданный диапазон [{x_min_global}, {x_max_global}]")
        return a, b, k, history

    if fm <= f0 >= fp:
        raise RuntimeError("Функция не унимодальна в окрестности x₀")

    if fm >= f0 >= fp:
        t = delta
        a = x0
        x_curr = x0 + delta
    else:
        t = -delta
        b = x0
        x_curr = x0 - delta

    k = 1
    while k < max_iter:
        x_next = x_curr + (2**k) * t
        fn = eval_1d(f_expr, x_next)
        history.append((x_next, fn))
        if fn < eval_1d(f_expr, x_curr):
            if t > 0:
                a = x_curr
            else:
                b = x_curr
            x_curr = x_next
            k += 1
        else:
            if t > 0:
                b = x_next
            else:
                a = x_next
            if a > b:
                a, b = b, a
            if x_min_global is not None and x_max_global is not None:
                a = max(a, x_min_global)
                b = min(b, x_max_global)
                if a >= b:
                    raise RuntimeError(f"Найденный интервал [{a}, {b}] не входит в заданный диапазон [{x_min_global}, {x_max_global}]")
            return a, b, k, history

    raise RuntimeError("Свенн: превышено число итераций")


def bisection_method(
    f_expr: str,
    a: float,
    b: float,
    eps: float,
    max_iter: int = 200,
) -> tuple[float, float, int]:
    """
    Метод половинного деления для унимодальных функций.
    Использует сравнение значений в точках x1 и x2 для определения направления сужения.
    """
    
    # Проверяем, что интервал корректен
    if a >= b:
        a, b = b, a
    
    it = 0
    
    while it < max_iter:
        length = b - a
        
        # Проверка сходимости
        if length <= eps:
            x_star = (a + b) / 2
            return x_star, eval_1d(f_expr, x_star), it
        
        # Вычисляем точки на расстоянии 1/4 от концов интервала
        x1 = a + length / 4
        x2 = b - length / 4
        f1 = eval_1d(f_expr, x1)
        f2 = eval_1d(f_expr, x2)
        
        # Классическая логика метода половинного деления
        if f1 < f2:
            # Минимум находится левее x2
            b = x2
        else:
            # Минимум находится правее x1
            a = x1
        
        it += 1
    
    # Если превышено число итераций, возвращаем текущий результат
    x_star = (a + b) / 2
    return x_star, eval_1d(f_expr, x_star), it


def parse_deltas(text: str, fallback: float) -> list[float]:
    parts = [p.strip() for p in text.replace(";", ",").split(",") if p.strip()]
    return [float(p) for p in parts] if parts else [fallback]


def parse_x_range(text: str) -> tuple[float | None, float | None]:

    if not text or not text.strip():
        return None, None
    text = text.strip().replace(" ", ",")
    parts = [p.strip() for p in text.split(",") if p.strip()]
    if len(parts) >= 2:
        try:
            def eval_expr(s):
                if s.lower() == "pi":
                    return np.pi
                elif s.lower() == "-pi":
                    return -np.pi
                elif s.lower() == "2*pi":
                    return 2 * np.pi
                elif s.lower() == "-2*pi":
                    return -2 * np.pi
                else:
                    return float(s)
            return eval_expr(parts[0]), eval_expr(parts[1])
        except ValueError:
            return None, None
    return None, None


def build_report(expr: str, x0: float, deltas: list[float], eps: float, 
                 x_min_global: float | None = None, x_max_global: float | None = None,
                 target_delta: float | None = None) -> tuple[str, dict | None]:
    rows = []
    errors = []
    last_plot: dict | None = None
    target_plot: dict | None = None

    for delta in deltas:
        try:
            a, b, it_svenn, hist = svenn_interval(expr, x0, delta, x_min_global=x_min_global, x_max_global=x_max_global)
            x_min, f_min, it_bisect = bisection_method(expr, a, b, eps)
            x_sci, f_sci = scipy_bounded_min(expr, a, b)
            plot_data = {
                "a": a,
                "b": b,
                "hist": hist,
                "x_min": x_min,
                "f_min": f_min,
                "x_sci": x_sci,
                "f_sci": f_sci,
                "delta": delta,
            }
            rows.append(
                [
                    f"{x0:.4g}",
                    f"{delta:.4g}",
                    f"{a:.6f}",
                    f"{b:.6f}",
                    it_svenn,
                    it_bisect,
                    f"{x_min:.10f}",
                    f"{f_min:.10f}",
                    f"{x_sci:.10f}",
                    f"{f_sci:.10f}",
                ]
            )
            last_plot = plot_data
            if target_delta is not None and abs(delta - target_delta) < 1e-10:
                target_plot = plot_data
        except Exception as e:
            errors.append(f"Δ={delta}: {e}")

    lines = [banner("РЕЗУЛЬТАТЫ"), f"x₀ = {x0}, ε = {eps}", ""]
    
    if x_min_global is not None and x_max_global is not None:
        lines.append(f"Глобальный диапазон X: [{x_min_global}, {x_max_global}]")
        lines.append("")

    if rows:
        headers = [
            "x0", "Δ", "a", "b", "итер.Свенн", "итер.полов.",
            "x* (полов.)", "f(x*)", "x_scipy", "f_scipy",
        ]
        lines.extend(["Таблица результатов:", "", table(headers, rows), ""])
        if target_plot:
            lines.append(
                f"|f(x*) − f_scipy| (для Δ={target_delta}): "
                f"{abs(target_plot['f_min'] - target_plot['f_sci']):.2e}"
            )
        elif last_plot:
            lines.append(
                f"|f(x*) − f_scipy| (последний Δ={last_plot['delta']}): "
                f"{abs(last_plot['f_min'] - last_plot['f_sci']):.2e}"
            )
    else:
        lines.append("Нет успешных прогонов.")

    if errors:
        lines.extend(["", "Ошибки:", *[f"  {e}" for e in errors]])

    if target_plot:
        lines.extend([
            "",
            block_scipy_compare(
                "minimize_scalar, method='bounded'",
                np.array([target_plot["x_sci"]]),
                target_plot["f_sci"],
            ),
        ])
    elif last_plot:
        lines.extend([
            "",
            block_scipy_compare(
                "minimize_scalar, method='bounded'",
                np.array([last_plot["x_sci"]]),
                last_plot["f_sci"],
            ),
        ])

    return "\n".join(lines), target_plot if target_plot else last_plot


def main(page: ft.Page):
    page.title = "Лаб. 2 — Свенн + половинное деление"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.scroll = ft.ScrollMode.AUTO
    page.window.width = 1000
    page.window.height = 950

    func_field = ft.TextField(label="f(x), переменная x", value="sin(x) + cos(2*x)", expand=True)
    x0_field = ft.TextField(label="x₀ (Свенн)", value="0", width=120)
    delta_field = ft.TextField(label="Δ (шаг) - для графика", value="0.5", width=120)
    deltas_field = ft.TextField(
        label="Серия Δ через запятую (таблица)",
        value="0.1, 0.5, 1.0",
        expand=True,
    )
    eps_field = ft.TextField(label="ε (половинное деление)", value="1e-5", width=180)
    x_range_field = ft.TextField(
        label="Диапазон X (от,до) - ограничивает поиск",
        value="-10,10",
        expand=True,
        hint_text="Например: -10,10 или -pi,pi (оставьте пустым для автопоиска)",
    )
    result_text = ft.Text("", size=13, selectable=True, font_family="Consolas")
    chart_image = ft.Image(src=_EMPTY_CHART, fit=ft.BoxFit.CONTAIN)

    def compute(_=None):
        try:
            expr = func_field.value.strip()
            x0 = float(x0_field.value)
            delta = float(delta_field.value)
            eps = float(eps_field.value)
            deltas = parse_deltas(deltas_field.value, delta)
            target_delta = delta
            
            if target_delta not in deltas:
                deltas = [target_delta] + deltas
            
            x_min_global, x_max_global = parse_x_range(x_range_field.value)
            
            if x_min_global is not None and x_max_global is not None:
                if x0 < x_min_global or x0 > x_max_global:
                    x0 = max(x_min_global, min(x0, x_max_global))
                    x0_field.value = str(x0)
                    max_delta = (x_max_global - x_min_global) / 4
                    if delta > max_delta:
                        delta = max_delta
                        delta_field.value = str(delta)
                        target_delta = delta
                        deltas = [min(d, max_delta) for d in deltas]
                        deltas_field.value = ", ".join(str(d) for d in deltas)

            text, plot_data = build_report(expr, x0, deltas, eps, x_min_global, x_max_global, target_delta)
            result_text.value = text

            if plot_data:
                a, b = plot_data["a"], plot_data["b"]
                x_min, f_min = plot_data["x_min"], plot_data["f_min"]
                x_sci, f_sci = plot_data["x_sci"], plot_data["f_sci"]
                hist = plot_data["hist"]
                plot_delta = plot_data.get("delta", delta)

                fig = make_figure()
                ax = fig.add_subplot(111)
                
                if x_min_global is not None and x_max_global is not None:
                    x_start = x_min_global
                    x_end = x_max_global
                    x_range = x_end - x_start
                    if x_range > 0:
                        x_start -= x_range * 0.05
                        x_end += x_range * 0.05
                else:
                    center = (a + b) / 2
                    span = max(b - a, 2) * 2
                    x_start = center - span
                    x_end = center + span
                
                xs = np.linspace(x_start, x_end, 500)
                ys = [eval_1d(expr, xi) for xi in xs]
                
                ax.plot(xs, ys, "b-", lw=2, label="f(x)")
                ax.axvspan(a, b, alpha=0.2, color="yellow", label=f"Интервал Свенна (Δ={plot_delta})")
                ax.axvline(x_min, color="green", ls="--", label=f"x* = {x_min:.4g}")
                ax.scatter([p[0] for p in hist], [p[1] for p in hist], c="red", s=40, zorder=5, label="Свенн")
                ax.plot(x_min, f_min, "go", markersize=10, label="Минимум (полов. деление)")
                ax.scatter([x_sci], [f_sci], c="black", marker="x", s=80, zorder=6, label="SciPy")
                ax.set_xlabel("x")
                ax.set_ylabel("f(x)")
                
                y_offset = 30
                y_lower = f_min - y_offset
                y_upper = f_min + y_offset
                
                ys_in_range = [y for y in ys if y_lower <= y <= y_upper]
                if not ys_in_range:
                    y_min_global = min(ys)
                    y_max_global = max(ys)
                    y_lower = min(y_lower, y_min_global)
                    y_upper = max(y_upper, y_max_global)
                
                if x_min_global is not None and x_max_global is not None:
                    ax.set_xlim(x_start, x_end)
                
                ax.set_ylim(y_lower, y_upper)
                
                ax.legend(fontsize=8)
                ax.grid(True, alpha=0.3)
                ax.set_title(f"Свенн + половинное деление (Δ={plot_delta})")
                chart_image.src = fig_to_image_src(fig)
                chart_image.visible = True
            page.update()
        except Exception as ex:
            result_text.value = f"Ошибка: {ex}"
            page.update()

    page.add(
        ft.Text("Минимизация одной переменной", size=22, weight=ft.FontWeight.BOLD),
        func_field,
        ft.Row([x0_field, delta_field, eps_field]),
        ft.Row([deltas_field, x_range_field]),
        ft.ElevatedButton("Минимизировать", on_click=compute, icon=ft.Icons.TRENDING_DOWN),
        result_text,
        chart_image,
    )
    compute()


if __name__ == "__main__":
    ft.run(main)