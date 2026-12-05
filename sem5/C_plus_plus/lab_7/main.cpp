#include <cstddef>
#include <iostream>
#include <map>
#include <string>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

using namespace std;

// Один Student — одна анкета. У struct поля и методы по умолчанию открыты.
struct Student {
    string surname;
    bool needsDormitory = false;
    // Стаж учителем хранится в полных годах. Отдельный флаг хранит сам факт работы.
    int experience = 0;
    bool workedAsTeacher = false;
    string education;
    string language;

    // Когда пишем Student copy;, строки создаются пустыми, а числа и флаги
    // получают начальные значения из объявлений полей выше.
    Student() = default;
    // Этот конструктор заполняет анкету шестью значениями. В surname(surname)
    // первое имя обозначает поле, а в скобках указано значение параметра.
    Student(const string& surname, bool needsDormitory, int experience, bool workedAsTeacher,
            const string& education, const string& language)
        : surname(surname), needsDormitory(needsDormitory), experience(experience),
          workedAsTeacher(workedAsTeacher), education(education), language(language) {}
    // Student b(a) создаёт новую анкету b по образцу a. Если b уже существует,
    // выражение b = a вызывает оператор присваивания. В обоих случаях = default
    // поручает компилятору скопировать значения всех полей, включая строки.
    Student(const Student&) = default;
    Student& operator=(const Student&) = default;

    // В a < b левый операнд a вызывает метод, а other обозначает b.
    // const Student& позволяет читать b без копии. Завершающий const означает,
    // что метод только читает и левую анкету. Сравниваем студентов по годам стажа.
    bool operator<(const Student& other) const { return experience < other.experience; }
    // a + 1 возвращает число лет после ещё одного года работы. Результат имеет тип int.
    int operator+(int years) const { return experience + years; }
    // a - b возвращает разность стажей. Порядок анкет определяет знак результата.
    int operator-(const Student& other) const { return experience - other.experience; }
};

// В записи cout << s слева находится поток. Поэтому перегрузка — внешняя функция,
// которая получает поток и анкету. Возвращаем ссылку на тот же поток, чтобы
// следующее << могло допечатать, например, перевод строки.
ostream& operator<<(ostream& out, const Student& s) {
    // Для каждого флага выражение с ? выбирает «да» при true и «нет» при false.
    return out << s.surname << " | общежитие: " << (s.needsDormitory ? "да" : "нет")
               << " | работал учителем: " << (s.workedAsTeacher ? "да" : "нет")
               << " | стаж: " << s.experience << " | " << s.education << " | " << s.language;
}

struct StudentGroup {
    vector<Student> students;

    // group[i] вызывает этот метод. at(i) проверяет границы вектора, а тип
    // результата Student& даёт ссылку на саму анкету в группе. Индексы идут с нуля.
    Student& operator[](size_t index) { return students.at(index); }
};

int main() {
#ifdef _WIN32
    // В Windows включаем UTF-8 для вывода фамилий и названий языков в консоль.
    SetConsoleOutputCP(CP_UTF8);
#endif

    // Внешние скобки инициализируют группу, внутренние — её вектор анкет.
    // Порядок полей в строке: фамилия, нужно ли общежитие, стаж в годах,
    // работал ли учителем, что окончил, какой язык изучал.
    StudentGroup group{{
        {"Иванов",   true,  2, true,  "педучилище", "английский"},
        {"Петрова",  false, 1, true,  "школа",      "немецкий"},
        {"Сидоров",  true,  0, false, "школа",      "английский"}
    }};

    // Сначала создаём пустую анкету. Затем group[0] даёт ссылку на Иванова,
    // и присваивание переносит его данные в отдельный объект copy.
    Student copy;
    copy = group[0];
    // У Иванова 2 года стажа, у Петровой 1. После вывода анкеты увидим
    // три результата: 2 + 1 даёт 3, 2 - 1 даёт 1, сравнение 1 < 2 даёт «да».
    cout << "Копия первой записи: " << copy << '\n'
         << "Стаж Иванова ещё через год работы: " << copy + 1 << '\n'
         << "Разница в стаже Иванова и Петровой: " << copy - group[1] << '\n'
         << "У Петровой стаж меньше: " << (group[1] < copy ? "да" : "нет") << '\n';

    int dormitoryCount = 0;
    // В словаре ключом служит язык, а значением — список фамилий изучавших его студентов.
    map<string, vector<string>> groupsByLanguage;
    // s по очереди ссылается на каждую из трёх исходных анкет. Отдельная copy в группу не входит.
    for (const Student& s : group.students) {
        if (s.needsDormitory) ++dormitoryCount;
        // При первом появлении языка [] создаёт для него пустой вектор.
        // push_back добавляет фамилию. Для английского Сидоров добавится после Иванова.
        // Эта строка выполняется для каждого студента, независимо от потребности в общежитии.
        groupsByLanguage[s.language].push_back(s.surname);
    }
    cout << "\nНуждаются в общежитии: " << dormitoryCount << '\n';

    cout << "Работали учителем 2 года и более:\n";
    for (const Student& s : group.students) {
        // && требует выполнения обоих условий. Иванов с ровно двумя годами проходит по >=.
        if (s.workedAsTeacher && s.experience >= 2) cout << s.surname << '\n';
    }
    cout << "Окончили педучилище:\n";
    for (const Student& s : group.students) {
        // Для string оператор == сравнивает содержимое. Здесь совпадение есть у Иванова.
        if (s.education == "педучилище") cout << s.surname << '\n';
    }
    cout << "Языковые группы:\n";
    // Каждую пару из словаря разбираем на language (ключ) и surnames (вектор фамилий).
    // Внешний цикл начинает строку для языка, внутренний печатает всех студентов этой группы.
    for (const auto& [language, surnames] : groupsByLanguage) {
        cout << language << ':';
        for (const string& surname : surnames) cout << ' ' << surname;
        cout << '\n';
    }
}
