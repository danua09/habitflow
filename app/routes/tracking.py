from datetime import timedelta
from flask import Blueprint, render_template, redirect, url_for, flash, jsonify, request
from flask_login import login_required, current_user
from app.extensions import db
from app.models.habit import Habit
from app.models.habit_log import HabitLog
from app.clock import today as local_today

tracking_bp = Blueprint('tracking', __name__, url_prefix='/tracking')


@tracking_bp.route('/today')
@login_required
def today():
    today_date = local_today()
    habits = current_user.habits.filter_by(is_archived=False).all()
    today_habits = []
    for h in habits:
        if h.is_scheduled_on(today_date):
            today_habits.append({
                'habit': h,
                'completed': h.is_completed_on(today_date),
                'streak': h.current_streak(),
            })

    completed_count = sum(1 for h in today_habits if h['completed'])
    total_count = len(today_habits)

    return render_template('tracking/today.html', habits=today_habits,
                           today=today_date, completed=completed_count, total=total_count,
                           has_any_habits=bool(habits))


@tracking_bp.route('/check/<int:habit_id>', methods=['POST'])
@login_required
def check(habit_id):
    habit = Habit.query.filter_by(id=habit_id, user_id=current_user.id).first_or_404()
    check_date = local_today()
    if habit.is_archived or not habit.is_scheduled_on(check_date):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return jsonify(success=False, error='Сегодня привычка не запланирована.'), 400
        flash('Сегодня привычка не запланирована.', 'warning')
        return redirect(url_for('tracking.today'))

    existing = HabitLog.query.filter_by(habit_id=habit.id, date=check_date).first()
    if not existing:
        log = HabitLog(habit_id=habit.id, date=check_date, completed=True)
        db.session.add(log)
        db.session.commit()

        from app.services import check_achievements_on_complete, log_activity
        check_achievements_on_complete(current_user.id)
        log_activity(current_user.id, 'check', f'выполнил(а) привычку «{habit.name}»')
        db.session.commit()

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify(success=True, streak=habit.current_streak())
    return redirect(url_for('tracking.today'))


@tracking_bp.route('/uncheck/<int:habit_id>', methods=['POST'])
@login_required
def uncheck(habit_id):
    habit = Habit.query.filter_by(id=habit_id, user_id=current_user.id).first_or_404()
    check_date = local_today()

    log = HabitLog.query.filter_by(habit_id=habit.id, date=check_date).first()
    if log:
        db.session.delete(log)
        db.session.commit()

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return jsonify(success=True, streak=habit.current_streak())
    return redirect(url_for('tracking.today'))


@tracking_bp.route('/calendar/<int:habit_id>')
@login_required
def calendar(habit_id):
    habit = Habit.query.filter_by(id=habit_id, user_id=current_user.id).first_or_404()

    end_date = local_today()
    start_date = end_date - timedelta(days=364)

    logs = HabitLog.query.filter(
        HabitLog.habit_id == habit.id,
        HabitLog.date >= start_date,
        HabitLog.date <= end_date,
        HabitLog.completed == True,
    ).all()

    completed_dates = {log.date.isoformat() for log in logs}

    calendar_data = []
    current = start_date
    while current <= end_date:
        calendar_data.append({
            'date': current.isoformat(),
            'completed': current.isoformat() in completed_dates,
            'weekday': current.weekday(),
        })
        current += timedelta(days=1)

    return render_template('tracking/calendar.html', habit=habit,
                           calendar_data=calendar_data, streak=habit.current_streak(),
                           best_streak=habit.best_streak())
