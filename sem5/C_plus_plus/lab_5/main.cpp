#include <iostream>
#include <map>
#include <string>
#include <vector>

#ifdef _WIN32
#include <windows.h>
#endif

using namespace std;

class Student {
private:
    string surname;
    bool needsDormitory;
    int experience;
    bool workedAsTeacher;
    string education;
    string language;

public:
    Student() : Student("", false, 0, false, "", "") {}

    Student(const string& surname, bool needsDormitory, int experience, bool workedAsTeacher, const string& education, const string& language)
        : surname(surname), needsDormitory(needsDormitory), experience(experience), workedAsTeacher(workedAsTeacher), education(education), language(language) {}

    Student(const Student& other) = default;

    const string& getSurname() const { return surname; }
    bool getNeedsDormitory() const { return needsDormitory; }
    int getExperience() const { return experience; }
    bool getWorkedAsTeacher() const { return workedAsTeacher; }
    const string& getEducation() const { return education; }
    const string& getLanguage() const { return language; }

    void setSurname(const string& value) { surname = value; }
    void setNeedsDormitory(bool value) { needsDormitory = value; }
    void setExperience(int value) { experience = value; }
    void setWorkedAsTeacher(bool value) { workedAsTeacher = value; }
    void setEducation(const string& value) { education = value; }
    void setLanguage(const string& value) { language = value; }

    void print() const {
        cout << surname << " | общежитие: " << (needsDormitory ? "да" : "нет")
                  << " | стаж учителем: " << experience
                  << " | работал учителем: " << (workedAsTeacher ? "да" : "нет")
                  << " | окончил: " << education << " | язык: " << language << '\n';
    }
};

bool readStudents(vector<Student>& students) {
    int count;
    cout << "Количество студентов: ";
    if (!(cin >> count) || count < 0) {
        return false;
    }

    for (int i = 0; i < count; ++i) {
        string surname, education, language;
        int needsDormitory, workedAsTeacher;
        int experience = 0;

        cout << "\nСтудент " << i + 1 << "\nФамилия: ";
        if (!getline(cin >> ws, surname)) {
            return false;
        }

        cout << "Нуждается в общежитии (1 — да, 0 — нет): ";
        if (!(cin >> needsDormitory) || (needsDormitory != 0 && needsDormitory != 1)) {
            return false;
        }

        cout << "Работал учителем (1 — да, 0 — нет): ";
        if (!(cin >> workedAsTeacher) || (workedAsTeacher != 0 && workedAsTeacher != 1)) {
            return false;
        }
        if (workedAsTeacher == 1) {
            cout << "Стаж работы учителем (полных лет): ";
            if (!(cin >> experience) || experience < 0) {
                return false;
            }
        }

        cout << "Что окончил (для педучилища введи «педучилище»): ";
        if (!getline(cin >> ws, education)) {
            return false;
        }
        cout << "Какой язык изучал: ";
        if (!getline(cin >> ws, language)) {
            return false;
        }

        const Student student(surname, needsDormitory == 1, experience,
                              workedAsTeacher == 1, education, language);
        students.push_back(student);
    }
    return true;
}

void printStudents(const vector<Student>& students) {
    cout << "\nВсе студенты:\n";
    if (students.empty()) {
        cout << "Список пуст.\n";
    }
    for (const Student& student : students) {
        student.print();
    }
}

int countDormitoryApplicants(const vector<Student>& students) {
    int count = 0;
    for (const Student& student : students) {
        if (student.getNeedsDormitory()) {
            ++count;
        }
    }
    return count;
}

void printTeachers(const vector<Student>& students) {
    cout << "\nРаботали учителем 2 года и более:\n";
    bool found = false;
    for (const Student& student : students) {
        if (student.getWorkedAsTeacher() && student.getExperience() >= 2) {
            cout << "  " << student.getSurname() << '\n';
            found = true;
        }
    }
    if (!found) {
        cout << "  Нет таких студентов.\n";
    }
}

void printTeachingSchoolGraduates(const vector<Student>& students) {
    cout << "\nОкончили педучилище:\n";
    bool found = false;
    for (const Student& student : students) {
        if (student.getEducation() == "педучилище") {
            cout << "  " << student.getSurname() << '\n';
            found = true;
        }
    }
    if (!found) {
        cout << "  Нет таких студентов.\n";
    }
}

void printLanguageGroups(const vector<Student>& students) {
    map<string, vector<string>> groups;
    for (const Student& student : students) {
        groups[student.getLanguage()].push_back(student.getSurname());
    }

    cout << "\nЯзыковые группы:\n";
    if (groups.empty()) {
        cout << "  Нет групп.\n";
    }
    for (const auto& group : groups) {
        cout << group.first << ":\n";
        for (const string& surname : group.second) {
            cout << "  " << surname << '\n';
        }
    }
}

int main() {
#ifdef _WIN32
    SetConsoleCP(CP_UTF8);
    SetConsoleOutputCP(CP_UTF8);
#endif

    vector<Student> students;
    if (!readStudents(students)) {
        cerr << "Ошибка ввода.\n"; 
        return 1;
    }

    printStudents(students);
    cout << "\nНуждаются в общежитии: " << countDormitoryApplicants(students) << '\n';
    printTeachers(students);
    printTeachingSchoolGraduates(students);
    printLanguageGroups(students);
}
