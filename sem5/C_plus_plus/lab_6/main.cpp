#include <cstring>
#include <iostream>

#ifdef _WIN32
#include <windows.h>
#endif

using namespace std;

class Patient {
private:
    // У каждого пациента свой возраст и свой указатель на текст диагноза.
    // Пока диагноз отсутствует, указатель хранит nullptr.
    char* diagnose;
    int age;
    // static создаёт один счётчик на весь класс. Он показывает число живых пациентов.
    static int objectCount;

    // Конструктор закрыт. В main пациента создают через разрешённые классом функции.
    // В age(age) первое age — поле объекта, а внутри скобок — переданный возраст.
    // explicit требует явно указать, что из числа создаётся пациент.
    explicit Patient(int age) : diagnose(nullptr), age(age) {
        ++objectCount;
    }

    // Обычная копия указателя дала бы двум пациентам адрес одного массива.
    // Оба деструктора попытались бы его освободить. Поэтому запрещены и создание
    // копии, и присваивание одного существующего пациента другому.
    Patient(const Patient&) = delete;
    Patient& operator=(const Patient&) = delete;

    // Деструктор вызывается при уничтожении пациента, в том числе элемента массива.
    ~Patient() {
        clearDiagnosis();
        --objectCount;
    }

    void clearDiagnosis() {
        // Диагноз выделен через new char[...], поэтому освобождаем его через delete[].
        // После обнуления повторная очистка безопасна: delete[] допустим для nullptr.
        delete[] diagnose;
        diagnose = nullptr;
    }

public:
    void Diagnose(const char* text) {
        // text указывает на переданную строку. Пациент сохраняет собственную копию.
        // strlen считает байты текста до '\0'. Ещё один байт нужен для самого '\0'.
        char* newDiagnosis = new char[strlen(text) + 1];
        strcpy(newDiagnosis, text);
        // Новая строка уже готова. Удаляем прежнюю и сохраняем адрес новой в поле.
        // Когда локальная переменная newDiagnosis исчезнет, массив останется у пациента.
        clearDiagnosis();
        diagnose = newDiagnosis;
    }

    void checkOut() {
        // Выписка удаляет диагноз. Объект ещё жив, поэтому его возраст можно вывести.
        clearDiagnosis();
    }

    static int getObjectCount() {
        // Для чтения общего поля экземпляр не нужен. Вызов возможен даже при счётчике 0.
        return objectCount;
    }

    // Статические методы принадлежат классу и имеют доступ к его закрытым членам.
    // new вызывает конструктор и возвращает адрес созданного пациента.
    static Patient* create(int age) {
        return new Patient(age);
    }

    static void destroy(Patient* patient) {
        // delete вызывает ~Patient(), а затем освобождает память самого объекта.
        delete patient;
    }

    static void demonstrateObjectCount();

    // Это три внешние функции. Объявление friend разрешает первым двум вызывать
    // закрытые конструктор и деструктор, а функции печати — читать закрытые поля.
    friend Patient* createPatient(int age);
    friend void destroyPatient(Patient* patient);
    friend void printPatient(const Patient& patient);
};

// Здесь для общего поля выделяется память и задаётся начальное значение.
int Patient::objectCount = 0;

void printPatient(const Patient& patient) {
    // const Patient& даёт доступ к исходному пациенту по ссылке только для чтения.
    // Условное выражение выбирает строку диагноза, а при nullptr — слово «нет».
    cout << "Возраст: " << patient.age << ", диагноз: "
              << (patient.diagnose ? patient.diagnose : "нет") << '\n';
}

Patient* createPatient(int age) {
    return new Patient(age);
}

void destroyPatient(Patient* patient) {
    delete patient;
}

void Patient::demonstrateObjectCount() {
    // Метод класса вправе создать локальный массив даже с закрытым конструктором.
    // У каждого из двух элементов вызывается конструктор. Общий счётчик становится 2.
    Patient patients[] = {Patient(20), Patient(35)};
    cout << "После создания массива: " << getObjectCount() << '\n';
    printPatient(patients[0]);
    printPatient(patients[1]);

    // Третий пациент создан динамически. Его адрес нужен для явного удаления.
    Patient* patient = create(42);
    cout << "После создания объекта через статический метод: " << getObjectCount() << '\n';
    destroy(patient);
    cout << "После удаления объекта через статический метод: " << getObjectCount() << '\n';
    // Здесь заканчивается жизнь массива. Оба деструктора вызываются автоматически.
}

int main() {
#ifdef _WIN32
    // В Windows выбираем UTF-8 для вывода русских надписей в консоль.
    SetConsoleOutputCP(CP_UTF8);
#endif

    cout << "При входе в main: " << Patient::getObjectCount() << '\n';
    Patient::demonstrateObjectCount();
    cout << "После выхода из функции с массивом: " << Patient::getObjectCount() << '\n';

    // Теперь создаём пациента через внешнюю дружественную функцию. Счётчик равен 1.
    Patient* patient = createPatient(30);
    cout << "\nПосле создания через дружественную функцию: "
              << Patient::getObjectCount() << '\n';
    // patient хранит адрес. Через -> вызываем метод, а *patient передаёт в функцию
    // печати сам объект по ссылке. Печать не создаёт ещё одного пациента.
    patient->Diagnose("Грипп");
    printPatient(*patient);
    // Второй вызов заменяет текст у того же пациента. В следующей строке увидим «Бронхит».
    patient->Diagnose("Бронхит");
    printPatient(*patient);
    patient->checkOut();
    printPatient(*patient);

    // Удаляем последнего пациента. После этого читаем только счётчик класса:
    // адрес в переменной patient уже нельзя использовать для обращения к объекту.
    destroyPatient(patient);
    cout << "После удаления через дружественную функцию: "
              << Patient::getObjectCount() << '\n';
}
