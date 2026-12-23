"""Модульные проверки M01–M20 из отчёта. Запуск: python3 -m unittest -v."""

import unittest

from pdd_quiz import FORMAT_MESSAGE, SELECT_MESSAGE, evaluate, is_correct, parse_choice


class QuizTests(unittest.TestCase):
    def test_M01_correct_q1(self):
        self.assertTrue(is_correct(0, parse_choice(["2"])))

    def test_M02_correct_q2(self):
        self.assertTrue(is_correct(1, parse_choice(["3"])))

    def test_M03_correct_q3(self):
        self.assertTrue(is_correct(2, parse_choice(["1"])))

    def test_M04_correct_q4(self):
        self.assertTrue(is_correct(3, parse_choice(["2"])))

    def test_M05_correct_q5(self):
        self.assertTrue(is_correct(4, parse_choice(["3"])))

    def test_M06_incorrect_q1(self):
        self.assertFalse(is_correct(0, parse_choice(["3"])))

    def test_M07_incorrect_q4(self):
        self.assertFalse(is_correct(3, parse_choice(["1"])))

    def test_M08_missing_choice(self):
        for values in ([], [""]):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, SELECT_MESSAGE):
                parse_choice(values)

    def test_M09_letter(self):
        with self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
            parse_choice(["x"])

    def test_M10_decimal(self):
        with self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
            parse_choice(["2.0"])

    def test_M11_leading_zero_or_space(self):
        for value in ("02", " 2"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
                parse_choice([value])

    def test_M12_two_choices(self):
        with self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
            parse_choice(["1", "2"])

    def test_M13_non_ascii_digit(self):
        with self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
            parse_choice(["２"])

    def test_M14_choice_boundaries(self):
        for value, expected in (("1", 1), ("3", 3)):
            with self.subTest(value=value):
                self.assertEqual(parse_choice([value]), expected)
        for value in ("0", "4"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
                parse_choice([value])

    def test_M15_score_0(self):
        self.assertEqual(evaluate((1, 1, 2, 1, 1)), (0, False))

    def test_M16_score_3(self):
        self.assertEqual(evaluate((2, 3, 1, 1, 1)), (3, False))

    def test_M17_score_4(self):
        self.assertEqual(evaluate((2, 3, 2, 2, 3)), (4, True))

    def test_M18_score_5(self):
        self.assertEqual(evaluate((2, 3, 1, 2, 3)), (5, True))

    def test_M19_attempt_length(self):
        for answers in ((2, 3, 1, 2), (2, 3, 1, 2, 3, 1)):
            with self.subTest(answers=answers), self.assertRaisesRegex(ValueError, "все пять вопросов"):
                evaluate(answers)

    def test_M20_invalid_attempt_choice(self):
        for value in (0, 4, True, "2"):
            answers = (value, 3, 1, 2, 3)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, FORMAT_MESSAGE):
                evaluate(answers)


if __name__ == "__main__":
    unittest.main()
