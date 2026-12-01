import os
import tkinter as tk
from contextlib import closing
from pathlib import Path
from tkinter import messagebox, ttk

import psycopg2


def show_tariff_window(root, connection):
    root.title("Аренда самокатов — тарифы")
    panel = ttk.Frame(root, padding=12)
    panel.grid()
    ttk.Label(panel, text="Название тарифа").grid(row=0, column=0, sticky="w")
    ttk.Label(panel, text="Цена, ₽/мин (целое)").grid(row=0, column=1, sticky="w")
    name_entry = ttk.Entry(panel)
    price_entry = ttk.Entry(panel)
    name_entry.grid(row=1, column=0)
    price_entry.grid(row=1, column=1)

    table = ttk.Treeview(panel, columns=("name", "price"), show="headings", height=8)
    table.heading("name", text="Тариф")
    table.heading("price", text="₽/мин")
    table.grid(row=3, column=0, columnspan=2, pady=8)

    def refresh():
        try:
            with connection, connection.cursor() as cursor:
                cursor.execute(
                    "SELECT name, price_per_minute FROM tariffs ORDER BY price_per_minute ASC, name"
                )
                rows = cursor.fetchall()
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка чтения", str(error), parent=root)
            return
        for item in table.get_children():
            table.delete(item)
        for row in rows:
            table.insert("", "end", values=row)

    def add_tariff():
        name = name_entry.get().strip()
        try:
            price = int(price_entry.get())
            if not name or price <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror("Проверь ввод", "Введи название и целую цену больше нуля.", parent=root)
            return
        try:
            # Выход из with фиксирует INSERT. При исключении драйвер откатит транзакцию.
            with connection, connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO tariffs (name, price_per_minute) VALUES (%s, %s)",
                    (name, price),
                )
        except psycopg2.errors.UniqueViolation:
            messagebox.showerror("Ошибка записи", "Тариф с таким названием уже есть.", parent=root)
            return
        except psycopg2.Error as error:
            messagebox.showerror("Ошибка записи", str(error), parent=root)
            return
        name_entry.delete(0, tk.END)
        price_entry.delete(0, tk.END)
        refresh()

    ttk.Button(panel, text="Добавить", command=add_tariff).grid(row=2, column=0, pady=6)
    ttk.Button(panel, text="Обновить список", command=refresh).grid(row=2, column=1, pady=6)
    refresh()


def main():
    root = tk.Tk()
    ddl_path = Path(__file__).resolve().parents[1] / "sql" / "tariffs.sql"
    try:
        with closing(psycopg2.connect(dbname=os.getenv("PGDATABASE", "scooter_labs"))) as connection:
            with connection, connection.cursor() as cursor:
                cursor.execute("SELECT version()")
                print(cursor.fetchone()[0])
                cursor.execute(ddl_path.read_text(encoding="utf-8"))
            show_tariff_window(root, connection)
            root.mainloop()
    except psycopg2.Error as error:
        messagebox.showerror("PostgreSQL", str(error), parent=root)
        root.destroy()


if __name__ == "__main__":
    main()
