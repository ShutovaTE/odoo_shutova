from datetime import date, timedelta

from odoo.tests import TransactionCase, tagged
from odoo.exceptions import AccessError, ValidationError


@tagged('post_install', '-at_install')
class TestTraining(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Группы
        cls.group_employee = cls.env.ref('edu_training.group_training_employee')
        cls.group_trainer = cls.env.ref('edu_training.group_training_trainer')
        cls.group_manager = cls.env.ref('edu_training.group_training_manager')
        cls.group_user = cls.env.ref('base.group_user')

        # Пользователи
        cls.employee = cls.env['res.users'].create({
            'name': 'Test Employee',
            'login': 'test_employee_training',
            'groups_id': [(6, 0, [cls.group_user.id, cls.group_employee.id])],
        })
        cls.trainer = cls.env['res.users'].create({
            'name': 'Test Trainer',
            'login': 'test_trainer_training',
            'groups_id': [(6, 0, [cls.group_user.id, cls.group_trainer.id])],
        })
        cls.manager = cls.env['res.users'].create({
            'name': 'Test Manager',
            'login': 'test_manager_training',
            'groups_id': [(6, 0, [cls.group_user.id, cls.group_manager.id])],
        })

        # Курс
        cls.course = cls.env['edu.training.course'].with_user(cls.manager).create({
            'name': 'Test Course',
            'description': 'Test description',
            'start_date': date.today(),
            'end_date': date.today() + timedelta(days=30),
            'max_participants': 5,
            'trainer_id': cls.trainer.id,
            'state': 'open',
        })

    def test_01_initial_course_state(self):
        """Создание курса с верными параметрами"""
        self.assertEqual(self.course.state, 'open')
        self.assertEqual(self.course.enrollment_count, 0)
        self.assertEqual(self.course.available_seats, 5)

    def test_02_employee_can_enroll(self):
        """Сотрудник создаёт запись на курс на себя"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        self.assertEqual(enrollment.state, 'registered')
        self.assertEqual(enrollment.employee_id, self.employee)
        self.assertEqual(self.course.enrollment_count, 1)
        self.assertEqual(self.course.available_seats, 4)

    def test_03_unique_enrollment(self):
        """Нельзя дважды записать одного и того же человека на курс"""
        self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        with self.assertRaises(ValidationError):
            self.env['edu.training.enrollment'].with_user(self.employee).create({
                'course_id': self.course.id,
                'employee_id': self.employee.id,
            })

    def test_04_capacity_limit(self):
        """Нельзя записаться, если нет мест"""
        course = self.env['edu.training.course'].with_user(self.manager).create({
            'name': 'Full Course',
            'start_date': date.today(),
            'end_date': date.today() + timedelta(days=10),
            'max_participants': 1,
            'trainer_id': self.trainer.id,
            'state': 'open',
        })
        self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': course.id,
            'employee_id': self.employee.id,
        })
        other = self.env['res.users'].create({
            'name': 'Other Employee',
            'login': 'other_emp_training',
            'groups_id': [(6, 0, [self.group_user.id, self.group_employee.id])],
        })
        with self.assertRaises(ValidationError):
            self.env['edu.training.enrollment'].with_user(other).create({
                'course_id': course.id,
                'employee_id': other.id,
            })

    def test_05_state_transitions_and_score(self):
        """Допустимое изменение состояния и вычисление результата"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        # Подтверждено и начато тренером
        enrollment.with_user(self.trainer).action_confirm()
        self.assertEqual(enrollment.state, 'confirmed')
        enrollment.with_user(self.trainer).action_start()
        self.assertEqual(enrollment.state, 'in_progress')
        # Завершено с оценкой
        enrollment.with_user(self.trainer).write({'score': 85.0})
        enrollment.with_user(self.trainer).action_complete()
        self.assertEqual(enrollment.state, 'completed')
        self.assertEqual(enrollment.result, 'pass')
        self.assertTrue(enrollment.completion_date)

    def test_06_employee_cannot_set_score(self):
        """Сотрудник не может поставить оценку"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        with self.assertRaises(AccessError):
            enrollment.with_user(self.employee).write({'score': 90.0})

    def test_07_invalid_state_transition(self):
        """Нельзя перескочить через состояния"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        with self.assertRaises(ValidationError):
            enrollment.with_user(self.trainer).write({'state': 'completed', 'score': 70})

    def test_08_date_constraint(self):
        """Конец курса не может быть раньше его начала"""
        with self.assertRaises(ValidationError):
            self.env['edu.training.course'].with_user(self.manager).create({
                'name': 'Bad Dates',
                'start_date': date.today() + timedelta(days=10),
                'end_date': date.today(),
                'max_participants': 10,
            })

    def test_09_score_range(self):
        """Оценка должна быть от 0 до 100"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        with self.assertRaises(ValidationError):
            enrollment.with_user(self.trainer).write({'score': 150.0})

    def test_10_result_fail(self):
        """Провал при оценке ниже 60"""
        enrollment = self.env['edu.training.enrollment'].with_user(self.employee).create({
            'course_id': self.course.id,
            'employee_id': self.employee.id,
        })
        enrollment.with_user(self.trainer).action_confirm()
        enrollment.with_user(self.trainer).action_start()
        enrollment.with_user(self.trainer).write({'score': 45.0})
        enrollment.with_user(self.trainer).action_complete()
        self.assertEqual(enrollment.result, 'fail')
