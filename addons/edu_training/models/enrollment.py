from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class TrainingEnrollment(models.Model):
    _name = 'edu.training.enrollment'
    _description = 'Запись на курс'
    _order = 'registration_date desc, id desc'
    _rec_name = 'display_name'

    course_id = fields.Many2one(
        'edu.training.course',
        string='Курс',
        required=True,
        ondelete='restrict',
    )
    employee_id = fields.Many2one(
        'res.users',
        string='Сотрудник',
        required=True,
        default=lambda self: self.env.user,
        ondelete='restrict',
    )
    state = fields.Selection(
        [
            ('registered', 'Записан'),
            ('confirmed', 'Подтверждён'),
            ('in_progress', 'В процессе'),
            ('completed', 'Завершён'),
            ('cancelled', 'Отменён'),
        ],
        string='Статус',
        default='registered',
        required=True,
        readonly=True,
        copy=False,
    )
    score = fields.Float(
        string='Оценка',
        digits=(5, 2),
        help='Оценка от 0 до 100',
    )
    result = fields.Selection(
        [
            ('pass', 'Сдал'),
            ('fail', 'Не сдал'),
            ('pending', 'Ожидает'),
        ],
        string='Результат',
        compute='_compute_result',
        store=True,
    )
    notes = fields.Text(string='Заметки')
    registration_date = fields.Datetime(
        string='Дата записи',
        default=fields.Datetime.now,
        readonly=True,
        copy=False,
    )
    completion_date = fields.Datetime(
        string='Дата завершения',
        readonly=True,
        copy=False,
    )
    display_name = fields.Char(
        string='Отображаемое имя',
        compute='_compute_display_name',
        store=True,
    )
    course_state = fields.Selection(
        related='course_id.state',
        string='Статус курса',
        store=True,
    )
    trainer_id = fields.Many2one(
        related='course_id.trainer_id',
        string='Тренер',
        store=True,
    )

    @api.depends('course_id', 'employee_id')
    def _compute_display_name(self):
        """Имя записи: «Курс — Сотрудник»."""
        for rec in self:
            course_name = rec.course_id.name or ''
            emp_name = rec.employee_id.name or ''
            rec.display_name = f'{course_name} - {emp_name}'

    @api.depends('score', 'state')
    def _compute_result(self):
        """Результат: Сдал (≥60), Не сдал (<60), Ожидает."""
        for rec in self:
            if rec.state != 'completed' or rec.score is False:
                rec.result = 'pending'
            elif rec.score >= 60.0:
                rec.result = 'pass'
            else:
                rec.result = 'fail'

    @api.constrains('score')
    def _check_score(self):
        """Оценка должна быть в диапазоне 0–100."""
        for rec in self:
            if rec.score is not False and (rec.score < 0 or rec.score > 100):
                raise ValidationError('Оценка должна быть от 0 до 100.')

    @api.constrains('course_id', 'employee_id')
    def _check_unique_enrollment(self):
        """Нельзя записаться на один курс дважды."""
        for rec in self:
            if rec.state == 'cancelled':
                continue
            domain = [
                ('course_id', '=', rec.course_id.id),
                ('employee_id', '=', rec.employee_id.id),
                ('state', '!=', 'cancelled'),
                ('id', '!=', rec.id),
            ]
            if self.search_count(domain):
                raise ValidationError(
                    'Этот сотрудник уже записан на данный курс.'
                )

    @api.constrains('course_id', 'employee_id')
    def _check_trainer_not_enroll_own_course(self):
        """Тренер не может записаться на курс, который сам ведёт."""
        for rec in self:
            if rec.state == 'cancelled':
                continue
            if rec.course_id.trainer_id and rec.employee_id == rec.course_id.trainer_id:
                raise ValidationError(
                    'Тренер не может записаться на курс, который сам ведёт. '
                    'Можно записаться на курсы других тренеров.'
                )

    def _is_manager(self):
        """Текущий пользователь — менеджер обучения."""
        return self.env.user.has_group('edu_training.group_training_manager')

    def _is_trainer(self):
        """Текущий пользователь — тренер."""
        return self.env.user.has_group('edu_training.group_training_trainer')

    def _is_course_trainer(self, enrollment=None):
        """Текущий пользователь — тренер курса данной записи."""
        records = enrollment or self
        return all(
            e.course_id.trainer_id == self.env.user for e in records
        )

    def _check_can_manage_enrollment(self):
        """Управлять записью может менеджер или тренер именно этого курса."""
        if self.env.su or self._is_manager():
            return
        if not self._is_trainer():
            raise AccessError('Недостаточно прав для управления записями.')
        if not self._is_course_trainer():
            raise AccessError(
                'Вы можете управлять записями только на курсах, которые ведёте сами. '
                'Этот курс ведёт другой тренер.'
            )

    @api.model_create_multi
    def create(self, vals_list):
        """Создание записи на курс с проверками мест и прав."""
        for vals in vals_list:
            if not self.env.su:
                if not self._is_manager() and not self._is_trainer():
                    # Обычный сотрудник может записать только себя
                    vals['employee_id'] = self.env.uid

            course = self.env['edu.training.course'].browse(vals.get('course_id'))
            employee_id = vals.get('employee_id') or self.env.uid

            if not self.env.su:
                if course.state not in ('open',):
                    raise ValidationError(
                        'Запись возможна только на курсы со статусом «Открыт для записи».'
                    )
                if course.available_seats <= 0:
                    raise ValidationError('На этом курсе не осталось свободных мест.')
                # Тренер не может записаться на свой курс
                if course.trainer_id and course.trainer_id.id == employee_id:
                    raise ValidationError(
                        'Тренер не может записаться на курс, который сам ведёт.'
                    )

            vals.setdefault('state', 'registered')
            vals.setdefault('registration_date', fields.Datetime.now())
        return super().create(vals_list)

    def write(self, vals):
        """Изменение записи: проверки ролей, переходов и оценки."""
        if self.env.su:
            return super().write(vals)

        manager = self._is_manager()
        is_course_trainer = self._is_trainer() and self._is_course_trainer()

        # Менять сотрудника может только менеджер
        if 'employee_id' in vals and not manager:
            raise AccessError('Сотрудника после записи менять нельзя.')

        # Признак: сотрудник отменяет свою собственную запись
        # (только state/notes, state == 'cancelled', запись принадлежит ему)
        is_own_cancel = (
            set(vals.keys()) <= {'state', 'notes'}
            and vals.get('state') == 'cancelled'
            and all(e.employee_id == self.env.user for e in self)
        )

        # Управляющие поля (оценка, статус) — только менеджер или тренер
        # этого курса. Исключение — собственная отмена записи сотрудником.
        management_fields = {'score', 'state'}
        if (management_fields & set(vals.keys())) and not manager and not is_own_cancel:
            self._check_can_manage_enrollment()

        # Сотрудник (не менеджер и не тренер ЭТОГО курса) может только
        # отменить свою запись или изменить заметки.
        if not manager and not is_course_trainer:
            if set(vals.keys()) - {'state', 'notes'}:
                raise AccessError(
                    'Сотрудник может только отменить свою запись или изменить заметки.'
                )
            if any(e.employee_id != self.env.user for e in self):
                raise AccessError('Можно изменять только свои записи.')
            if 'state' in vals:
                if vals['state'] != 'cancelled':
                    raise AccessError('Сотрудник может только отменить запись.')
                for e in self:
                    if e.state == vals['state']:
                        continue  # уже в этом состоянии — no-op
                    if e.state == 'completed':
                        raise ValidationError(
                            'Нельзя отменить запись в состоянии «Завершён».'
                        )
                    if e.state not in ('registered', 'confirmed', 'in_progress'):
                        raise AccessError(
                            'Отменить можно только запись в состоянии '
                            '«Записан», «Подтверждён» или «В процессе».'
                        )

        # Проверка допустимых переходов состояний + проверка прав
        # на подтверждение/начало/завершение
        records_to_complete = self.browse()
        for enrollment in self:
            new_state = vals.get('state', enrollment.state)
            if new_state == enrollment.state:
                continue

            # Отдельная явная проверка для «Завершён»
            if enrollment.state == 'completed' and new_state == 'cancelled':
                raise ValidationError(
                    'Нельзя отменить запись в состоянии «Завершён».'
                )

            allowed = {
                'registered': ['confirmed', 'cancelled'],
                'confirmed': ['in_progress', 'cancelled'],
                'in_progress': ['completed', 'cancelled'],
                'completed': [],
                'cancelled': [],
            }
            if new_state not in allowed.get(enrollment.state, []):
                raise ValidationError(
                    f'Недопустимый переход: {enrollment.state} → {new_state}.'
                )

            # Подтверждать/начинать/завершать может только тренер этого
            # курса или менеджер
            if new_state in ('confirmed', 'in_progress', 'completed'):
                if not manager and not is_course_trainer:
                    raise AccessError(
                        'Подтверждать, начинать и завершать запись может '
                        'только тренер этого курса или менеджер.'
                    )

            if new_state == 'completed':
                score = vals.get('score', enrollment.score)
                if score is False:
                    raise ValidationError(
                        'Чтобы завершить запись, нужно выставить оценку.'
                    )
                records_to_complete |= enrollment

        res = super().write(vals)

        # completion_date проставляем только тем записям, которые реально
        # перешли в completed (чтобы не перезаписывать дату у уже завершённых)
        if records_to_complete:
            records_to_complete.sudo().write(
                {'completion_date': fields.Datetime.now()}
            )
        return res

    def action_confirm(self):
        """Подтвердить запись."""
        self._check_can_manage_enrollment()
        self.write({'state': 'confirmed'})

    def action_start(self):
        """Начать обучение по записи."""
        self._check_can_manage_enrollment()
        self.write({'state': 'in_progress'})

    def action_complete(self):
        """Завершить запись (нужна оценка)."""
        self._check_can_manage_enrollment()
        for rec in self:
            if rec.score is False:
                raise ValidationError('Сначала выставьте оценку.')
        self.write({'state': 'completed'})

    def action_cancel(self):
        """Отменить запись (свою или на своём курсе)."""
        if not self.env.su and not self._is_manager():
            if self._is_trainer() and self._is_course_trainer():
                pass  # тренер курса может отменять
            elif all(e.employee_id == self.env.user for e in self):
                pass  # своя запись
            else:
                raise AccessError('Недостаточно прав для отмены этой записи.')
        self.write({'state': 'cancelled'})
