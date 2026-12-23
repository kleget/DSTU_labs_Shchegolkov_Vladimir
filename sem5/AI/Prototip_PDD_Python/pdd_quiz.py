"""Локальный учебный тест по ПДД России. Запуск: python3 pdd_quiz.py."""

from dataclasses import dataclass
from html import escape
from secrets import token_urlsafe
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server


@dataclass(frozen=True)
class Question:
    prompt: str
    options: tuple[str, str, str]
    answer: int
    clause: str
    explanation: str


QUESTIONS = (
    Question(
        "Что означает круглый зелёный мигающий сигнал светофора?",
        ("Движение запрещено.",
         "Движение разрешено, скоро включится запрещающий сигнал.",
         "Движение разрешено только направо."),
        2, "6.2", "Мигающий зелёный разрешает движение и предупреждает, что время его действия заканчивается.",
    ),
    Question(
        "Когда водитель легкового автомобиля, оборудованного ремнями безопасности, обязан быть пристёгнут?",
        ("Только при движении за пределами населённого пункта.",
         "Только при движении со скоростью выше 60 км/ч.",
         "При движении независимо от скорости и места."),
        3, "2.1.2", "Водитель автомобиля с ремнями обязан быть пристёгнут во время движения.",
    ),
    Question(
        "Пешеход уже переходит дорогу по нерегулируемому пешеходному переходу. Что должен сделать приближающийся водитель?",
        ("Уступить дорогу пешеходу.",
         "Подать звуковой сигнал и проехать первым.",
         "Продолжить движение, если его автомобиль прибыл к переходу раньше."),
        1, "14.1", "При приближении к нерегулируемому переходу водитель уступает тому, кто уже переходит дорогу.",
    ),
    Question(
        "Должен ли водитель, ставший участником ДТП, включить аварийную сигнализацию?",
        ("Да, только в тёмное время суток.",
         "Да, при ДТП аварийную сигнализацию нужно включить.",
         "Да, только после прибытия сотрудников полиции."),
        2, "7.1", "ДТП входит в перечень случаев, когда требуется включить аварийную сигнализацию.",
    ),
    Question(
        "В какой момент водитель должен включить указатель поворота, если собирается перестроиться?",
        ("Сразу после окончания перестроения.",
         "Одновременно с началом перестроения.",
         "Заблаговременно до начала перестроения."),
        3, "8.2", "Сигнал указателем поворота подают заранее, до начала манёвра.",
    ),
)

PASS_SCORE = 4
CHOICES = (1, 2, 3)
SELECT_MESSAGE = "Выберите один вариант ответа."
FORMAT_MESSAGE = "Допустим один вариант с номером от 1 до 3."


def parse_choice(values: list[str]) -> int:
    """Проверить количество значений поля choice и формат ответа."""
    if not values or values == [""]:
        raise ValueError(SELECT_MESSAGE)
    if len(values) != 1 or values[0] not in ("1", "2", "3"):
        raise ValueError(FORMAT_MESSAGE)
    return int(values[0])


def is_correct(question_index: int, choice: int) -> bool:
    return choice == QUESTIONS[question_index].answer


def evaluate(answers: tuple[int, ...]) -> tuple[int, bool]:
    """Вернуть балл и признак достижения учебного порога."""
    if len(answers) != len(QUESTIONS):
        raise ValueError("Для результата нужны ответы на все пять вопросов.")
    if any(type(choice) is not int or choice not in CHOICES for choice in answers):
        raise ValueError(FORMAT_MESSAGE)
    score = sum(is_correct(index, choice) for index, choice in enumerate(answers))
    return score, score >= PASS_SCORE


STYLE = """
* { box-sizing: border-box; }
body { margin: 0; background: #eef2f4; color: #172524; font: 1.06rem/1.5 system-ui, sans-serif; }
main { max-width: 46rem; margin: clamp(1rem, 5vw, 3rem) auto; padding: 0 1rem; }
.card { background: #fff; padding: clamp(1.25rem, 4vw, 2.25rem); border: 1px solid #d5dfde;
        border-top: 0.3rem solid #216558; border-radius: 0.7rem; }
h1 { margin: 0 0 0.65rem; font-size: clamp(1.65rem, 4vw, 2.1rem); line-height: 1.15; }
h2 { font-size: 1.18rem; margin: 1.2rem 0 0.45rem; }
p { margin: 0.45rem 0 0.8rem; }
.progress { margin: 0 0 0.45rem; color: #395651; font-weight: 650; }
.choices { border: 0; margin: 0; padding: 0; min-width: 0; }
legend { padding: 0; margin-bottom: 0.85rem; font-size: 1.2rem; font-weight: 650; }
label { display: flex; align-items: baseline; gap: 0.6rem; padding: 0.6rem 0.8rem; margin-bottom: 0.45rem;
        border: 1px solid #9db5b0; border-radius: 0.45rem; cursor: pointer; }
label:has(input:checked) { background: #e2f2eb; border-color: #216558; }
input { accent-color: #185b4e; flex: none; }
button { margin-top: 0.55rem; padding: 0.62rem 1rem; border: 0; border-radius: 0.4rem; cursor: pointer;
         background: #185b4e; color: #fff; font: inherit; font-weight: 650; }
:focus-visible { outline: 3px solid #205fba; outline-offset: 3px; }
.error { color: #801d25; background: #fff1f1; padding: 0.5rem 0.75rem; border-radius: 0.35rem; }
.mistakes { margin: 0; padding-left: 1.35rem; }
.mistakes li { margin-bottom: 0.65rem; }
.mistakes p { margin: 0.18rem 0; }
"""


def page(title: str, content: str) -> str:
    return (
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{escape(title)} — Тест по ПДД</title><style>{STYLE}</style></head>'
        f'<body><main><div class="card">{content}</div></main></body></html>'
    )


def action_button(path: str, label: str) -> str:
    return f'<form method="post" action="{path}"><button type="submit">{label}</button></form>'


class QuizApplication:
    """Хранит одну попытку в памяти локального приложения."""

    def __init__(self) -> None:
        self.started = False
        self.answers: list[int] = []
        self.turn_token = ""

    @property
    def finished(self) -> bool:
        return len(self.answers) == len(QUESTIONS)

    def screen(self, error: str = "") -> str:
        notice = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
        if not self.started:
            return page("Старт", f"""
                <h1>Учебный тест по ПДД</h1>{notice}
                <p>Проверьте знание основных правил дорожного движения России.</p>
                <p>В тесте {len(QUESTIONS)} вопросов, в каждом один правильный ответ.
                Учебный порог — {PASS_SCORE} из {len(QUESTIONS)}. Время прохождения свободное.</p>
                <p>После последнего вопроса вы увидите балл и разбор ошибок.</p>
                {action_button('/start', 'Начать тест')}
            """)
        if self.finished:
            return self.result_screen(notice)

        number = len(self.answers) + 1
        question = QUESTIONS[number - 1]
        options = "".join(
            f'<label><input type="radio" name="choice" value="{index}">'
            f'<span>{index}. {escape(option)}</span></label>'
            for index, option in enumerate(question.options, 1)
        )
        submit_label = "Показать результат" if number == len(QUESTIONS) else "Далее"
        return page(f"Вопрос {number}", f"""
            <p class="progress">Вопрос {number} из {len(QUESTIONS)}</p>
            <h1>Тест по ПДД</h1>
            {notice}
            <form method="post" action="/answer">
                <input type="hidden" name="turn" value="{self.turn_token}">
                <fieldset class="choices"><legend>{escape(question.prompt)}</legend>{options}</fieldset>
                <button type="submit">{submit_label}</button>
            </form>
        """)

    def result_screen(self, notice: str) -> str:
        score, passed = evaluate(tuple(self.answers))
        mistakes = []
        for index, choice in enumerate(self.answers):
            if is_correct(index, choice):
                continue
            question = QUESTIONS[index]
            mistakes.append(
                f'<li><strong>Вопрос {index + 1}. {escape(question.prompt)}</strong>'
                f'<p>Ваш ответ: {escape(question.options[choice - 1])}</p>'
                f'<p>Верный ответ: {escape(question.options[question.answer - 1])}</p>'
                f'<p>Пункт {question.clause} ПДД. {escape(question.explanation)}</p></li>'
            )
        review = (
            '<h2>Разбор ошибок</h2><ul class="mistakes">' + "".join(mistakes) + "</ul>"
            if mistakes else "<p>Все ответы верны.</p>"
        )
        verdict = "Учебный порог достигнут." if passed else "Учебный порог не достигнут."
        return page("Результат", f"""
            <h1>Результат: {score} из {len(QUESTIONS)}</h1>{notice}
            <p>{verdict} Порог — {PASS_SCORE} из {len(QUESTIONS)}.</p>
            {review}{action_button('/restart', 'Пройти заново')}
        """)

    def __call__(self, environ, start_response):
        method = environ["REQUEST_METHOD"]
        path = environ["PATH_INFO"]
        status = "200 OK"
        redirect = False
        error = ""

        if method == "POST" and path in ("/start", "/answer", "/restart"):
            if path == "/start" and not self.started:
                self.started = True
                self.turn_token = token_urlsafe(12)
                redirect = True
            elif path == "/restart" and self.finished:
                self.answers.clear()
                self.turn_token = token_urlsafe(12)
                redirect = True
            elif path == "/answer" and self.started and not self.finished:
                size = environ.get("CONTENT_LENGTH") or "0"
                if size.isascii() and size.isdecimal() and len(size) <= 4 and (length := int(size)) <= 2048:
                    body = environ["wsgi.input"].read(length).decode("ascii", errors="replace")
                    form = parse_qs(body, keep_blank_values=True)
                    if form.get("turn") != [self.turn_token]:
                        status, error = "409 Conflict", "Этот вопрос уже сменился. Ответьте на текущий вопрос."
                    else:
                        try:
                            choice = parse_choice(form.get("choice", []))
                        except ValueError as exc:
                            status, error = "400 Bad Request", str(exc)
                        else:
                            self.answers.append(choice)
                            self.turn_token = token_urlsafe(12)
                            redirect = True
                else:
                    status, error = "400 Bad Request", FORMAT_MESSAGE
            else:
                status, error = "409 Conflict", "Действие недоступно на текущем экране."
        elif method != "GET" or path != "/":
            start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
            return ["Страница не найдена.".encode("utf-8")]

        if redirect:
            start_response("303 See Other", [("Location", "/"), ("Cache-Control", "no-store")])
            return [b""]

        start_response(status, [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-store")])
        return [self.screen(error).encode("utf-8")]


if __name__ == "__main__":
    address, port = "127.0.0.1", 8765
    with make_server(address, port, QuizApplication()) as server:
        print(f"Откройте http://{address}:{port} в браузере. Остановка: Ctrl+C.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
