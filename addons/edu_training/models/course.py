from odoo import api, fields, models
from odoo.exceptions import AccessError, ValidationError


class TrainingCourse(models.Model):
    _name = 'edu.training.course'
    _description = 'Курс обучения'
    _order = 'start_date desc, name'

    name = fields.Char(string='Название курса', required=True)
    description = fields.Text(string='Описание')
    start_date = fields.Date(string='Дата начала', required=True)
    end_date = fields.Date(string='Дата окончания', required=True)
    max_participants = fields.Integer(
        string='Макс. участников',
        default=20,
        required=True,
    )
    trainer_id = fields.Many2one(
        'res.users',
        string='Тренер',
        domain=lambda self: self._trainer_domain(),
    )
    state = fields.Selection(
        [
            ('draft', 'Черновик'),
            ('open', 'Открыт для записи'),
            ('ongoing', 'Идёт'),
            ('closed', 'Закрыт'),
        ],
        string='Статус',
        default='draft',
        required=True,
        readonly=True,
        copy=False,
    )
    enrollment_ids = fields.One2many(
        'edu.training.enrollment',
        'course_id',
        string='Записи',
    )
    enrollment_count = fields.Integer(
        string='Записано',
        compute='_compute_enrollment_stats',
        store=True,
    )
    available_seats = fields.Integer(
        string='Свободных мест',
        compute='_compute_enrollment_stats',
        store=True,
    )
    average_score = fields.Float(
        string='Средний балл',
        compute='_compute_enrollment_stats',
        store=True,
        digits=(5, 2),
    )
    active = fields.Boolean(string='Активно', default=True)

    @api.model
    def _trainer_domain(self):
        """Домен: только пользователи с ролью Тренер или Менеджер обучения."""
        try:
            group_ids = [
                self.env.ref('edu_training.group_training_trainer').id,
                self.env.ref('edu_training.group_training_manager').id,
            ]
            return [('groups_id', 'in', group_ids)]
        except ValueError:
            # Группы ещё не загружены (например, при установке модуля)
            return []

    @api.depends('enrollment_ids', 'enrollment_ids.state', 'enrollment_ids.score',
                 'max_participants')
    def _compute_enrollment_stats(self):
        """Подсчёт записавшихся, свободных мест и среднего балла."""
        for course in self:
            active_enrollments = course.enrollment_ids.filtered(
                lambda e: e.state not in ('cancelled',)
            )
            course.enrollment_count = len(active_enrollments)
            course.available_seats = max(
                0, course.max_participants - course.enrollment_count
            )
            completed = active_enrollments.filtered(
                lambda e: e.state == 'completed' and e.score is not False
            )
            if completed:
                course.average_score = sum(completed.mapped('score')) / len(completed)
            else:
                course.average_score = 0.0

    @api.constrains('start_date', 'end_date')
    def _check_dates(self):
        """Дата окончания не может быть раньше даты начала."""
        for course in self:
            if course.start_date and course.end_date:
                if course.end_date < course.start_date:
                    raise ValidationError(
                        'Дата окончания должна быть не раньше даты начала.'
                    )

    @api.constrains('max_participants')
    def _check_max_participants(self):
        """Лимит участников — минимум 1."""
        for course in self:
            if course.max_participants < 1:
                raise ValidationError('Максимум участников должен быть не меньше 1.')

    @api.constrains('trainer_id')
    def _check_trainer_is_trainer(self):
        """Тренером можно назначить только пользователя с ролью Тренер/Менеджер."""
        for course in self:
            if not course.trainer_id:
                continue
            if not (
                course.trainer_id.has_group('edu_training.group_training_trainer')
                or course.trainer_id.has_group('edu_training.group_training_manager')
            ):
                raise ValidationError(
                    'Тренером можно назначить только пользователя с ролью '
                    '«Тренер» или «Менеджер обучения».'
                )

    def _is_manager(self):
        """Текущий пользователь — менеджер обучения."""
        return self.env.user.has_group('edu_training.group_training_manager')

    def _is_trainer(self):
        """Текущий пользователь — тренер."""
        return self.env.user.has_group('edu_training.group_training_trainer')

    def _check_can_edit_course(self):
        """Менеджер редактирует любые курсы; тренер — только свои."""
        if self.env.su or self._is_manager():
            return
        if not self._is_trainer():
            raise AccessError('Только тренеры и менеджеры могут изменять курсы.')
        for course in self:
            if course.trainer_id and course.trainer_id != self.env.user:
                raise AccessError(
                    'Вы можете редактировать только свои курсы. '
                    'Этот курс ведёт другой тренер.'
                )

    @api.model_create_multi
    def create(self, vals_list):
        """Создание курса. Тренер автоматически становится тренером курса."""
        if not self.env.su:
            if not self._is_manager() and not self._is_trainer():
                raise AccessError('Только тренеры и менеджеры могут создавать курсы.')
            for vals in vals_list:
                vals.setdefault('state', 'draft')
                # Тренер при создании курса становится его тренером по умолчанию
                if not self._is_manager() and not vals.get('trainer_id'):
                    vals['trainer_id'] = self.env.uid
        else:
            for vals in vals_list:
                vals.setdefault('state', 'draft')
        return super().create(vals_list)

    def write(self, vals):
        """Изменение курса с проверкой прав на «свои» курсы."""
        if not self.env.su:
            self._check_can_edit_course()
            # Тренер не может переназначить курс другому тренеру
            if 'trainer_id' in vals and not self._is_manager():
                new_trainer = vals.get('trainer_id')
                if new_trainer and new_trainer != self.env.uid:
                    raise AccessError(
                        'Только менеджер может назначить другого тренера на курс.'
                    )
        return super().write(vals)

    def action_open(self):
        """Открыть курс для записи."""
        self._check_can_edit_course()
        for course in self:
            if course.state != 'draft':
                raise ValidationError(
                    'Открыть для записи можно только курс в статусе «Черновик».'
                )
            if not course.trainer_id:
                raise ValidationError('Назначьте тренера перед открытием записи.')
        self.write({'state': 'open'})

    def action_start(self):
        """Начать проведение курса."""
        self._check_can_edit_course()
        for course in self:
            if course.state != 'open':
                raise ValidationError(
                    'Начать можно только курс в статусе «Открыт для записи».'
                )
        self.write({'state': 'ongoing'})

    def action_close(self):
        """Закрыть курс."""
        self._check_can_edit_course()
        for course in self:
            if course.state not in ('open', 'ongoing'):
                raise ValidationError(
                    'Закрыть можно только открытый или идущий курс.'
                )
        self.write({'state': 'closed'})

    def action_reopen(self):
        """Повторно открыть закрытый курс (только менеджер)."""
        if not self.env.su and not self._is_manager():
            raise AccessError('Только менеджер может повторно открыть курс.')
        for course in self:
            if course.state != 'closed':
                raise ValidationError('Повторно открыть можно только закрытый курс.')
        self.write({'state': 'open'})
