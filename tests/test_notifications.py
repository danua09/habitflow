"""Счётчик уведомлений: изоляция, актуальность и доступ по сессии."""

from flask import g

from app.extensions import db
from app.models.notification import Notification
from app.models.user import User


def sign_in(client, user):
    g.pop('_login_user', None)
    with client.session_transaction() as session:
        session['_user_id'] = user.get_id()
        session['_fresh'] = True


def test_notification_count_requires_login(client):
    response = client.get('/notifications/count')
    assert response.status_code == 302
    assert '/auth/login' in response.location
    assert response.get_json(silent=True) is None
    assert 'js/notifications.js' not in client.get('/auth/login').get_data(as_text=True)


def test_count_is_private_and_changes_after_reading_and_deletion(client, user):
    other = User(email='other@example.test', username='other', password_hash=user.password_hash)
    db.session.add(other)
    db.session.flush()
    first = Notification(user_id=user.id, title='Первая')
    second = Notification(user_id=user.id, title='Вторая')
    db.session.add_all([
        first, second,
        Notification(user_id=user.id, title='Прочитано', is_read=True),
        Notification(user_id=other.id, title='Чужая'),
    ])
    db.session.commit()
    sign_in(client, user)
    response = client.get('/notifications/count')
    assert response.get_json() == {'unread_count': 2}
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'js/notifications.js' in client.get('/tracking/today').get_data(as_text=True)

    client.post(f'/notifications/read/{first.id}')
    assert client.get('/notifications/count').get_json() == {'unread_count': 1}
    client.post(f'/notifications/delete/{second.id}')
    assert client.get('/notifications/count').get_json() == {'unread_count': 0}


def test_friend_request_updates_recipient_count_without_reloading_page(app, user):
    other = User(email='friend@example.test', username='friend',
                 password_hash=user.password_hash, is_public=True)
    db.session.add(other)
    db.session.commit()
    sender, recipient = app.test_client(), app.test_client()
    sign_in(recipient, other)
    assert recipient.get('/notifications/count').get_json() == {'unread_count': 0}
    sign_in(sender, user)
    assert sender.post(f'/social/add/{other.id}').status_code == 302
    sign_in(recipient, other)
    assert recipient.get('/notifications/count').get_json() == {'unread_count': 1}


def test_blocked_account_cannot_poll_notifications(client, user):
    sign_in(client, user)
    user.is_active_user = False
    db.session.commit()
    g.pop('_login_user', None)
    assert client.get('/notifications/count').status_code == 302
