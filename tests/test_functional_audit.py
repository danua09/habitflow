import json
import re
from datetime import datetime, timedelta, timezone

from flask import g

from app.clock import local_date, today
from app.extensions import bcrypt, db
from app.models.habit_log import HabitLog
from app.models.habit import Habit
from app.models.goal import Goal
from app.models.social import ActivityLog, Friendship
from app.models.template import HabitTemplate
from app.models.user import User


def login(client, user):
    g.pop('_login_user', None)
    return client.post('/auth/login', data={'email': user.email, 'password': 'password123'})


def test_calendar_day_uses_minsk_timezone(app):
    assert local_date(datetime(2026, 12, 1, 22, 30, tzinfo=timezone.utc)).isoformat() == '2026-12-02'
    assert local_date(datetime(2026, 12, 1, 22, 30)).isoformat() == '2026-12-02'


def test_calendar_contains_exactly_365_days(client, user, habit):
    login(client, user)
    response = client.get(f'/tracking/calendar/{habit.id}')
    assert response.status_code == 200
    days = json.loads(re.search(r'const data = (\[.*?\]);', response.get_data(as_text=True)).group(1))
    assert len(days) == 365
    assert days[0]['date'] == (today() - timedelta(days=364)).isoformat()
    assert days[-1]['date'] == today().isoformat()


def test_statistics_rejects_invalid_period_and_excludes_future_days(client, user, habit):
    login(client, user)
    for value in ('abc', '-1', '1000000'):
        assert client.get('/stats/habit/%s?days=%s' % (habit.id, value)).status_code == 400

    response = client.get('/stats/')
    assert response.status_code == 200
    week = json.loads(re.search(r'const weekData = (\[.*?\]);', response.get_data(as_text=True)).group(1))
    assert all(day['total'] == 0 for day in week if day['date'] > today().isoformat())


def test_check_only_for_scheduled_current_or_past_dates(client, user, habit):
    login(client, user)
    token = user.generate_api_token()
    db.session.commit()
    headers = {'Authorization': f'Bearer {token}'}

    other_day = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')[(today().weekday() + 1) % 7]
    habit.change_schedule('weekly', [other_day])
    db.session.commit()
    assert client.post(f'/tracking/check/{habit.id}').status_code == 302
    assert client.post(f'/api/v1/habits/{habit.id}/check', headers=headers, json={}).status_code == 400
    assert HabitLog.query.filter_by(habit_id=habit.id).count() == 0

    habit.change_schedule('daily', [])
    db.session.commit()
    future = (today() + timedelta(days=1)).isoformat()
    assert client.post(f'/api/v1/habits/{habit.id}/check', headers=headers, json={'date': future}).status_code == 400
    assert client.post(f'/api/v1/habits/{habit.id}/check', headers=headers, json={'date': None}).status_code == 400
    habit.is_archived = True
    db.session.commit()
    assert client.post(f'/api/v1/habits/{habit.id}/check', headers=headers, json={}).status_code == 400


def test_template_rejects_invalid_data_before_database_write(client, user):
    login(client, user)
    for data in (
        {'name': 'x' * 101, 'habit_name': 'Walk'},
        {'name': 'Plan', 'habit_name': 'x' * 101},
        {'name': 'Plan', 'habit_name': 'Walk', 'habit_color': 'bad'},
        {'name': 'Plan', 'habit_name': 'Walk', 'habit_frequency': 'weekly', 'habit_days_0': ['invalid']},
        {'name': 'Plan'},
    ):
        assert client.post('/templates/create', data=data).status_code == 302
    assert HabitTemplate.query.count() == 0


def test_template_can_be_edited_without_losing_weekly_days(client, user):
    login(client, user)
    response = client.post('/templates/create', data={
        'name': 'План', 'habit_name': 'Чтение', 'habit_frequency': 'weekly',
        'habit_color': '#123456', 'habit_days_0': ['mon', 'fri'],
    })
    assert response.status_code == 302
    template = HabitTemplate.query.filter_by(created_by=user.id).one()

    response = client.get(f'/templates/{template.id}/edit')
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'value="Чтение"' in page
    assert 'name="habit_days_0" value="mon"' in page
    assert 'name="habit_days_0" value="fri"' in page

    response = client.post(f'/templates/{template.id}/edit', data={
        'name': 'Новый план', 'habit_name': ['Прогулка', 'Вода'],
        'habit_frequency': ['weekly', 'daily'],
        'habit_color': ['#123456', '#abcdef'], 'habit_days_0': ['tue', 'sat'],
    })
    assert response.status_code == 302
    db.session.refresh(template)
    assert template.name == 'Новый план'
    assert [(item.name, item.target_days) for item in template.items.order_by('id')] == [
        ('Прогулка', ['tue', 'sat']), ('Вода', []),
    ]


def test_template_edit_rejects_foreign_owner_and_invalid_changes(client, user):
    login(client, user)
    client.post('/templates/create', data={'name': 'Мой план', 'habit_name': 'Чтение'})
    template = HabitTemplate.query.filter_by(created_by=user.id).one()
    response = client.post(f'/templates/{template.id}/edit', data={
        'name': 'Неверный', 'habit_name': 'Чтение', 'habit_frequency': 'weekly',
        'habit_days_0': ['bad'],
    })
    assert response.status_code == 302
    assert template.name == 'Мой план'

    other = User(email='template-other@example.com', username='template-other',
                 password_hash=bcrypt.generate_password_hash('password123').decode())
    db.session.add(other)
    db.session.commit()
    client.get('/auth/logout')
    login(client, other)
    assert client.get(f'/templates/{template.id}/edit').status_code == 404
    assert client.post(f'/templates/{template.id}/edit', data={
        'name': 'Чужой', 'habit_name': 'Чтение',
    }).status_code == 404
    assert template.name == 'Мой план'


def test_friend_request_requires_public_active_profile_and_pending_status(client, app, user):
    other = User(email='friend@example.com', username='friend',
                 password_hash=bcrypt.generate_password_hash('password123').decode())
    db.session.add(other)
    db.session.commit()
    login(client, user)
    assert client.post(f'/social/add/{other.id}').status_code == 404
    other.is_public = True
    db.session.commit()
    assert client.post(f'/social/add/{other.id}').status_code == 302
    friendship = Friendship.query.one()
    g.pop('_login_user', None)
    client.get('/auth/logout')
    login(client, other)
    assert client.post(f'/social/accept/{friendship.id}').status_code == 302
    before = ActivityLog.query.count()
    assert client.post(f'/social/accept/{friendship.id}').status_code == 302
    assert ActivityLog.query.count() == before


def test_pdf_export_returns_pdf(client, user, habit):
    login(client, user)
    response = client.get('/reports/pdf')
    assert response.status_code == 200
    assert response.data.startswith(b'%PDF')


def test_core_user_journey(client):
    response = client.post('/auth/register', data={
        'email': 'journey@example.com', 'username': 'journey',
        'password': 'password123', 'confirm_password': 'password123',
    })
    assert response.status_code == 302
    user = User.query.filter_by(email='journey@example.com').one()

    response = client.post('/habits/create', data={
        'name': 'Read daily', 'frequency': 'daily', 'category_id': '0', 'color': '#123456',
    })
    assert response.status_code == 302
    habit = Habit.query.filter_by(user_id=user.id, name='Read daily').one()
    assert client.post(f'/tracking/check/{habit.id}').status_code == 302
    assert HabitLog.query.filter_by(habit_id=habit.id, date=today()).count() == 1

    response = client.post('/goals/create', data={'title': 'Read more', 'habit_ids': [str(habit.id)]})
    assert response.status_code == 302
    goal = Goal.query.filter_by(user_id=user.id, title='Read more').one()
    assert goal.progress == 100
    assert client.get('/stats/').status_code == 200
    assert client.get('/reports/').status_code == 200
    assert client.get('/stats/export').status_code == 200
    assert client.get('/reports/pdf').data.startswith(b'%PDF')

    assert client.post(f'/goals/{goal.id}/complete').status_code == 302
    assert db.session.get(Goal, goal.id).status == 'completed'
    assert client.post(f'/habits/{habit.id}/archive').status_code == 302
    assert db.session.get(Habit, habit.id).is_archived


def test_active_goal_excludes_archived_habit_from_progress(app, user, habit):
    habit.created_at = datetime.now(timezone.utc)
    goal = Goal(user_id=user.id, title='Active goal')
    goal.habits.append(habit)
    db.session.add_all([goal, HabitLog(habit_id=habit.id, date=today())])
    db.session.commit()
    assert goal.progress == 100
    habit.is_archived = True
    db.session.commit()
    assert goal.progress == 0


def test_edit_goal_preserves_link_to_archived_habit(client, user, habit):
    goal = Goal(user_id=user.id, title='Keep reading')
    goal.habits.append(habit)
    habit.is_archived = True
    db.session.add(goal)
    db.session.commit()
    login(client, user)

    response = client.get(f'/goals/{goal.id}/edit')
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert 'Утренняя зарядка (в архиве)' in page
    assert re.search(rf'value="{habit.id}"[^>]*checked', page)

    response = client.post(f'/goals/{goal.id}/edit', data={
        'title': 'Keep reading daily', 'habit_ids': [str(habit.id)],
    })
    assert response.status_code == 302
    assert db.session.get(Goal, goal.id).title == 'Keep reading daily'
    assert [h.id for h in db.session.get(Goal, goal.id).habits.all()] == [habit.id]


def test_api_create_habit_honors_archive_and_rejects_bad_days(client, user):
    token = user.generate_api_token()
    db.session.commit()
    headers = {'Authorization': f'Bearer {token}'}
    assert client.post('/api/v1/habits', headers=headers,
                       json={'name': 'Invalid', 'target_days': None}).status_code == 400
    response = client.post('/api/v1/habits', headers=headers,
                           json={'name': 'Archived', 'is_archived': True})
    assert response.status_code == 201
    assert response.get_json()['is_archived'] is True


def test_theme_endpoint_rejects_non_object_json(client, user):
    login(client, user)
    assert client.post('/profile/theme', json=[]).status_code == 400
    assert client.post('/profile/theme', data='invalid', content_type='application/json').status_code == 400


def test_login_form_with_production_style_csrf(client, app, user):
    app.config['WTF_CSRF_ENABLED'] = True
    response = client.get('/auth/login', base_url='https://localhost')
    token = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"',
                      response.get_data(as_text=True)).group(1)
    response = client.post('/auth/login', base_url='https://localhost',
                           headers={'Referer': 'https://localhost/auth/login'},
                           data={'email': user.email, 'password': 'password123', 'csrf_token': token})
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/tracking/today')
