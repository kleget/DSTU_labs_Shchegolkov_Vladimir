"""Лабораторная работа № 2. Метод половинного деления, вариант 5."""

import os
import re
import shutil
import subprocess
import sys
import tkinter as tk
from math import isfinite
from pathlib import Path
from tkinter import ttk
from typing import NamedTuple


# Вариант 30 соответствует строке 5 таблицы из 25 вариантов.
A, B = 1.0, 2.0
DEFAULT_EPS = "0,00001"


class Step(NamedTuple):
    a: float
    b: float
    x1: float
    x2: float
    f1: float
    f2: float
    next_a: float
    next_b: float


def f(x: float) -> float:
    return x + 1 / x**2


def bisection_method(
    a: float, b: float, eps: float, max_iter: int = 200
) -> tuple[float, float, list[Step]]:
    """Возвращает точку минимума, значение функции и историю итераций."""
    if not (0 < a < b and eps > 0):
        raise ValueError("Для этой задачи требуются 0 < a < b и eps > 0.")

    steps = []
    it = 0
    while b - a > eps and it < max_iter:
        length = b - a

        # Точки расположены на четверть длины от левого и правого концов.
        x1 = a + length / 4
        x2 = b - length / 4
        f1 = f(x1)
        f2 = f(x2)

        # По схеме Даниила отбрасываем крайнюю четверть, сохраняя минимум.
        old_a, old_b = a, b
        if f1 < f2:
            b = x2
        else:
            a = x1
        steps.append(Step(old_a, old_b, x1, x2, f1, f2, a, b))
        it += 1

    if b - a > eps:
        raise RuntimeError("Достигнут предел итераций до выполнения условия b - a <= eps.")

    # При заданной длине интервала берём его середину как приближение.
    x_star = (a + b) / 2
    return x_star, f(x_star), steps


def decimal_text(value: float) -> str:
    return f"{value:.5f}".rstrip("0").rstrip(".").replace(".", ",")


def read_epsilon(value: str) -> float:
    value = value.strip()
    if not re.fullmatch(r"(?:[0-9]+(?:[.,][0-9]{0,5})?|[.,][0-9]{1,5})", value):
        raise ValueError("Введите ε десятичным числом с максимум пятью знаками после запятой.")
    eps = float(value.replace(",", "."))
    if not (isfinite(eps) and eps > 0):
        raise ValueError("Точность ε должна быть больше нуля.")
    return eps


class LabWindow:
    def __init__(self, root: tk.Tk) -> None:
        root.title("Лабораторная № 2 · метод половинного деления")
        root.geometry("1000x760")
        root.minsize(790, 650)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure("Title.TLabel", font=("TkDefaultFont", 19, "bold"))
        style.configure("Result.TLabel", foreground="#155e50", font=("TkDefaultFont", 13, "bold"))
        style.configure("Error.TLabel", foreground="#a61c35")
        style.configure("Treeview", rowheight=23)

        self.steps: list[Step] = []
        self.index = 0
        self.x_star = self.f_star = 0.0
        self.eps_input = tk.StringVar(value=DEFAULT_EPS)
        self.zoom = tk.BooleanVar(value=True)
        self.result = tk.StringVar()
        self.error = tk.StringVar()
        self.step_label = tk.StringVar()

        body = ttk.Frame(root, padding=(20, 14))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(5, weight=3)
        body.rowconfigure(8, weight=2)
        ttk.Label(body, text="Метод половинного деления", style="Title.TLabel").grid(sticky="w")
        ttk.Label(body, text="Вариант 5    ·    f(x) = x + 1/x²    ·    x ∈ [1, 2]").grid(
            sticky="w", pady=(2, 10)
        )

        controls = ttk.Frame(body)
        controls.grid(sticky="ew")
        ttk.Label(controls, text="Точность ε").pack(side="left", padx=(0, 8))
        self.entry = ttk.Entry(controls, textvariable=self.eps_input, width=12)
        self.entry.pack(side="left")
        self.entry.bind("<Return>", self.calculate)
        ttk.Button(controls, text="Рассчитать", command=self.calculate).pack(side="left", padx=8)
        ttk.Label(controls, textvariable=self.error, style="Error.TLabel").pack(side="left")
        ttk.Label(body, textvariable=self.result, style="Result.TLabel").grid(sticky="w", pady=(10, 4))

        chart_controls = ttk.Frame(body)
        chart_controls.grid(sticky="ew", pady=(4, 6))
        self.previous = ttk.Button(
            chart_controls, text="← Назад", command=lambda: self.show_step(self.index - 1)
        )
        self.previous.pack(side="left")
        self.next = ttk.Button(
            chart_controls, text="Дальше →", command=lambda: self.show_step(self.index + 1)
        )
        self.next.pack(side="left", padx=(6, 12))
        ttk.Label(chart_controls, textvariable=self.step_label).pack(side="left")
        ttk.Checkbutton(
            chart_controls, text="Приблизить интервал", variable=self.zoom, command=self.draw_chart
        ).pack(side="right")

        self.chart = tk.Canvas(
            body, width=700, height=235, background="white",
            highlightthickness=1, highlightbackground="#c9d4db",
        )
        self.chart.grid(sticky="nsew")
        self.chart.bind("<Configure>", self.draw_chart)
        legend = ttk.Frame(body)
        legend.grid(sticky="w", pady=(4, 8))
        for label, color in (
            ("●  x₁", "#9b4800"), ("●  x₂", "#22579b"),
            ("■  Интервал после шага", "#15705b"), ("◆  x*", "#172b41"),
        ):
            ttk.Label(legend, text=label, foreground=color).pack(side="left", padx=(0, 16))

        ttk.Label(body, text="Итерации · значения округлены при выводе").grid(sticky="w", pady=(0, 4))
        table_frame = ttk.Frame(body)
        table_frame.grid(sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        columns = ("Шаг", "a", "b", "x₁", "x₂", "f(x₁)", "f(x₂)", "Новое a", "Новое b", "Длина после шага")
        self.table = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse", height=7)
        for col in columns:
            width = 126 if col == columns[-1] else 62
            self.table.heading(col, text=col)
            self.table.column(col, width=width, minwidth=width, anchor="center")
        self.table.tag_configure("alternate", background="#edf4f7")
        self.table.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.table.configure(yscrollcommand=scrollbar.set)
        self.table.bind("<<TreeviewSelect>>", self.select_row)

        self.calculate()
        self.entry.focus_set()

    def calculate(self, _event=None) -> None:
        try:
            eps = read_epsilon(self.eps_input.get())
            x_star, f_star, steps = bisection_method(A, B, eps)
        except (ValueError, RuntimeError) as error:
            self.error.set(str(error))
            self.entry.focus_set()
            return

        self.error.set("")
        self.eps_input.set(decimal_text(eps))
        self.x_star, self.f_star, self.steps = x_star, f_star, steps
        length = steps[-1].next_b - steps[-1].next_a if steps else B - A
        self.result.set(
            f"x* = {decimal_text(x_star)}    ·    f(x*) = {decimal_text(f_star)}"
            f"    ·    Шагов {len(steps)}    ·    Итоговая длина {decimal_text(length)}"
        )

        self.table.delete(*self.table.get_children())
        for index, step in enumerate(steps):
            values = (*step, step.next_b - step.next_a)
            self.table.insert(
                "", "end", iid=str(index), values=(index + 1, *map(decimal_text, values)),
                tags=("alternate",) if index % 2 else (),
            )
        self.show_step(0)

    def select_row(self, _event) -> None:
        selected = self.table.selection()
        if selected and int(selected[0]) != self.index:
            self.show_step(int(selected[0]))

    def show_step(self, index: int) -> None:
        self.index = index
        self.previous.configure(state="normal" if index > 0 else "disabled")
        self.next.configure(state="normal" if index + 1 < len(self.steps) else "disabled")
        if self.steps:
            step = self.steps[index]
            comparison = "f(x₁) < f(x₂) → b = x₂" if step.f1 < step.f2 else "f(x₁) ≥ f(x₂) → a = x₁"
            self.step_label.set(f"Шаг {index + 1} из {len(self.steps)}    ·    {comparison}")
            row = str(index)
            if self.table.selection() != (row,):
                self.table.selection_set(row)
            self.table.focus(row)
            self.table.see(row)
        else:
            self.step_label.set("Начальный интервал уже удовлетворяет условию b − a ≤ ε")
        self.draw_chart()

    def draw_chart(self, _event=None) -> None:
        chart = self.chart
        chart.delete("all")
        left, top = 72, 22
        right, bottom = chart.winfo_width() - 24, chart.winfo_height() - 35
        if right <= left or bottom <= top:
            return

        step = self.steps[self.index] if self.steps else None
        a, b = (step.a, step.b) if step and self.zoom.get() else (A, B)
        points = [a + (b - a) * index / 160 for index in range(161)]
        heights = [f(x) for x in points]
        low, high = min(heights), max(heights)
        padding = (high - low) * 0.10 or 0.00001
        low, high = low - padding, high + padding

        def px(x):
            return left + (x - a) / (b - a) * (right - left)

        def py(y):
            return bottom - (y - low) / (high - low) * (bottom - top)

        if step:
            # Голубая область показывает интервал сравнения, зелёная остаётся для следующего шага.
            chart.create_rectangle(px(step.a), top, px(step.b), bottom, fill="#edf4fa", outline="")
            chart.create_rectangle(px(step.next_a), top, px(step.next_b), bottom, fill="#d5eee5", outline="")

        # При увеличении шага соседние деления могут совпасть после округления.
        labels_y = set()
        labels_x = set()
        for index in range(5):
            y = low + (high - low) * index / 4
            x = a + (b - a) * index / 4
            chart.create_line(left, py(y), right, py(y), fill="#cedae3")
            chart.create_line(px(x), bottom, px(x), bottom + 4, fill="#526579")
            for label, labels, position, anchor in (
                (decimal_text(y), labels_y, (left - 7, py(y)), "e"),
                (decimal_text(x), labels_x, (px(x), bottom + 8), "n"),
            ):
                if label not in labels:
                    chart.create_text(*position, text=label, anchor=anchor, fill="#42556a")
                    labels.add(label)
        chart.create_line(left, top, left, bottom, right, bottom, fill="#526579")
        chart.create_text(left, top - 12, text="f(x)", fill="#42556a")
        chart.create_text(right + 12, bottom + 11, text="x", fill="#42556a")
        coordinates = [value for x, y in zip(points, heights) for value in (px(x), py(y))]
        chart.create_line(*coordinates, fill="#263e57", width=2)

        if step:
            for x, y, color in ((step.x1, step.f1, "#9b4800"), (step.x2, step.f2, "#22579b")):
                cx, cy = px(x), py(y)
                chart.create_line(cx, cy, cx, bottom, fill=color, dash=(3, 3))
                chart.create_oval(cx - 4, cy - 4, cx + 4, cy + 4, fill=color, outline="white")
        cx, cy = px(self.x_star), py(self.f_star)
        chart.create_polygon(cx, cy - 5, cx + 5, cy, cx, cy + 5, cx - 5, cy, fill="#172b41", outline="white")


def use_modern_tk_on_macos() -> None:
    # Системный Tk 8.5 на macOS может открыть пустое окно.
    if sys.platform != "darwin" or tk.TkVersion >= 8.6:
        return

    uv_pythons = Path.home() / ".local" / "share" / "uv" / "python"
    candidates = sorted(uv_pythons.glob("cpython-*/bin/python3"), reverse=True)
    python_on_path = shutil.which("python3")
    if python_on_path:
        candidates.append(Path(python_on_path))

    check_tk = "import tkinter as tk; raise SystemExit(tk.TkVersion < 8.6)"
    for python in candidates:
        try:
            check = subprocess.run(
                [str(python), "-c", check_tk], capture_output=True, timeout=3,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if check.returncode == 0:
            os.execv(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]])

    raise SystemExit("Для окна лабораторной запустите 2.py через Python с Tk 8.6 или новее.")


def main() -> None:
    use_modern_tk_on_macos()
    root = tk.Tk()
    LabWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
