# Промпт для Claude (генерация ЛР2–ЛР5)

Скопируй блок ниже целиком и отправь Claude в этом репозитории:

```text
Прочитай ТОЛЬКО 4 файла в sem4/optimization_methods_in_data_analysis/CLAUDE_CONTEXT/:
1. CLAUDE_RULES.md
2. PANTELEEV_ALGORITHMS.md
3. VARIANTS_AND_FUNCTIONS.md
4. LABS_SPECS_AND_ALGORITHMS.md

Папку ALL_FROM_DANEK_LEGA и PDF-книгу не открывай.
Реализуй по этим правилам lab2.py, lab3.py, lab4.py, lab5.py (все методы каждого раздела, консольное меню с пресетами + ручной ввод + графики matplotlib, сравнение со SciPy, отчёты .docx не нужны).
После написания прогони каждую лабу через .venv/bin/python с флагом --test-all в режиме MPLBACKEND=Agg и проверь совпадение со SciPy по чек-листу из CLAUDE_RULES.md.
```
