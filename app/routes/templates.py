from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
import re
from app.extensions import db
from app.models.template import HabitTemplate, TemplateHabit
from app.models.habit import Habit
from app.models.category import Category

templates_bp = Blueprint('templates', __name__, url_prefix='/templates')


def _submitted_template():
    name = request.form.get('name', '').strip()
    description = request.form.get('description', '').strip()
    icon = request.form.get('icon', 'collection').strip()
    color = request.form.get('color', '#f59e0b')
    if (not name or len(name) > 100 or len(description) > 500 or
            len(icon) > 50 or not re.fullmatch(r'#[0-9a-fA-F]{6}', color)):
        flash('Проверьте название, описание, иконку и цвет шаблона.', 'danger')
        return None

    names = request.form.getlist('habit_name')
    frequencies = request.form.getlist('habit_frequency')
    colors = request.form.getlist('habit_color')
    if not 1 <= sum(bool(item.strip()) for item in names) <= 20:
        flash('Добавьте от 1 до 20 привычек.', 'danger')
        return None

    items = []
    for i, item_name in enumerate(names):
        item_name = item_name.strip()
        if not item_name:
            continue
        frequency = frequencies[i] if i < len(frequencies) else 'daily'
        days = request.form.getlist(f'habit_days_{i}')
        item_color = colors[i] if i < len(colors) else '#0d6efd'
        if (len(item_name) > 100 or not re.fullmatch(r'#[0-9a-fA-F]{6}', item_color) or
                frequency not in ('daily', 'weekly') or
                (frequency == 'weekly' and (not days or len(days) != len(set(days)) or
                 any(day not in ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun') for day in days)))):
            flash('Проверьте название, цвет и расписание привычки.', 'danger')
            return None
        items.append(dict(name=item_name, frequency=frequency, color=item_color,
                          target_days=days if frequency == 'weekly' else []))

    return dict(name=name, description=description, icon=icon, color=color), items


@templates_bp.route('/')
@login_required
def index():
    public_templates = HabitTemplate.query.filter_by(is_public=True).all()
    my_templates = HabitTemplate.query.filter_by(
        created_by=current_user.id, is_public=False
    ).all()

    return render_template('templates/index.html',
                           public_templates=public_templates,
                           my_templates=my_templates)


@templates_bp.route('/create', methods=['GET', 'POST'])
@login_required
def create():
    if request.method == 'POST':
        submitted = _submitted_template()
        if submitted is None:
            return redirect(url_for('templates.create'))
        details, items = submitted

        template = HabitTemplate(
            **details, is_public='is_public' in request.form and current_user.is_moderator,
            created_by=current_user.id,
        )
        db.session.add(template)
        db.session.flush()
        db.session.add_all(TemplateHabit(template_id=template.id, **item) for item in items)

        db.session.commit()
        flash('Шаблон создан!', 'success')
        return redirect(url_for('templates.index'))

    return render_template('templates/form.html', title='Новый шаблон', template=None)


@templates_bp.route('/<int:template_id>/edit', methods=['GET', 'POST'])
@login_required
def edit(template_id):
    template = HabitTemplate.query.filter_by(id=template_id, created_by=current_user.id).first_or_404()
    if request.method == 'POST':
        submitted = _submitted_template()
        if submitted is None:
            return redirect(url_for('templates.edit', template_id=template.id))
        details, items = submitted
        for key, value in details.items():
            setattr(template, key, value)
        if current_user.is_moderator:
            template.is_public = 'is_public' in request.form
        for old_item in template.items.all():
            db.session.delete(old_item)
        db.session.add_all(TemplateHabit(template_id=template.id, **item) for item in items)
        db.session.commit()
        flash('Шаблон обновлён!', 'success')
        return redirect(url_for('templates.view', template_id=template.id))
    return render_template('templates/form.html', title='Редактирование шаблона', template=template)


@templates_bp.route('/<int:template_id>')
@login_required
def view(template_id):
    template = HabitTemplate.query.get_or_404(template_id)
    if not template.is_public and template.created_by != current_user.id:
        flash('Шаблон не найден.', 'danger')
        return redirect(url_for('templates.index'))

    habits = template.items.all()
    return render_template('templates/view.html', template=template, habits=habits)


@templates_bp.route('/<int:template_id>/apply', methods=['POST'])
@login_required
def apply(template_id):
    template = HabitTemplate.query.get_or_404(template_id)
    if not template.is_public and template.created_by != current_user.id:
        flash('Шаблон не найден.', 'danger')
        return redirect(url_for('templates.index'))

    default_category = current_user.categories.first()
    items = template.items.all()
    created = 0

    for item in items:
        habit = Habit(
            user_id=current_user.id,
            category_id=default_category.id if default_category else None,
            name=item.name,
            description=item.description,
            frequency=item.frequency,
            target_days=item.target_days,
            color=item.color,
        )
        db.session.add(habit)
        created += 1

    db.session.commit()

    from app.services import check_achievements_on_habit_create
    check_achievements_on_habit_create(current_user.id)

    flash(f'Добавлено {created} привычек из шаблона «{template.name}»!', 'success')
    return redirect(url_for('habits.index'))


@templates_bp.route('/<int:template_id>/delete', methods=['POST'])
@login_required
def delete(template_id):
    template = HabitTemplate.query.get_or_404(template_id)
    if template.created_by != current_user.id and not current_user.is_admin:
        flash('Нет прав для удаления.', 'danger')
        return redirect(url_for('templates.index'))

    db.session.delete(template)
    db.session.commit()
    flash('Шаблон удалён.', 'info')
    return redirect(url_for('templates.index'))
