{
    'name': 'Обучение сотрудников',
    'version': '18.0.1.0.0',
    'summary': 'Курсы обучения, записи сотрудников и результаты',
    'description': """
Обучение сотрудников
====================
Учебный модуль для управления обучением персонала.

Возможности:
- Управление курсами (черновик → открыт → идёт → закрыт)
- Запись сотрудников на курсы
- Контроль заполняемости (лимит мест)
- Выставление оценок и автоматический результат (Сдал / Не сдал)
- Роли: Сотрудник, Тренер, Менеджер обучения
- List / Form / Kanban / Search
- ACL и Record Rules
    """,
    'author': 'Student',
    'category': 'Human Resources',
    'license': 'LGPL-3',
    'depends': ['base'],
    'data': [
        'security/training_security.xml',
        'security/ir.model.access.csv',
        'data/course_data.xml',
        'views/course_views.xml',
        'views/enrollment_views.xml',
        'views/training_menus.xml',
    ],
    'application': True,
    'installable': True,
    'auto_install': False,
}
