"""Проверки дружбы в изолированной базе, без браузера и отправки почты."""

import pytest
from flask import g

from app.extensions import db
from app.models.notification import Notification
from app.models.social import ActivityLog, Friendship
from app.models.user import User
from app.routes.social import get_friends


@pytest.fixture
def people(app, user):
    user.is_public = True
    other = User(email='friend@example.test', username='second_friend',
                 password_hash=user.password_hash, is_public=True)
    outsider = User(email='outsider@example.test', username='outsider',
                    password_hash=user.password_hash, is_public=True)
    db.session.add_all([other, outsider])
    db.session.commit()
    return user, other, outsider


def as_user(client, user):
    # Фикстура приложения держит контекст: очищаем кеш Flask-Login между клиентами.
    g.pop('_login_user', None)
    with client.session_transaction() as session:
        session['_user_id'] = user.get_id()
        session['_fresh'] = True


def test_friend_request_accept_and_remove_from_both_accounts(app, people):
    sender, recipient, _ = people
    first, second = app.test_client(), app.test_client()
    as_user(first, sender)
    assert first.post(f'/social/add/{recipient.id}').status_code == 302
    relation = Friendship.query.one()
    assert relation.status == 'pending'
    assert get_friends(sender.id) == get_friends(recipient.id) == []
    assert Notification.query.filter_by(user_id=recipient.id).count() == 1

    as_user(second, recipient)
    assert sender.username in second.get('/social/').get_data(as_text=True)
    assert second.post(f'/social/accept/{relation.id}').status_code == 302
    assert relation.status == 'accepted'
    assert [u.id for u in get_friends(sender.id)] == [recipient.id]
    assert [u.id for u in get_friends(recipient.id)] == [sender.id]
    assert ActivityLog.query.filter_by(action='friend').count() == 2
    assert Notification.query.filter_by(user_id=sender.id).count() == 1
    assert sender.username in second.get('/social/').get_data(as_text=True)

    as_user(first, sender)
    assert recipient.username in first.get('/social/').get_data(as_text=True)
    assert first.post(f'/social/remove/{recipient.id}').status_code == 302
    assert Friendship.query.count() == 0
    assert get_friends(sender.id) == get_friends(recipient.id) == []


def test_duplicate_and_reverse_requests_do_not_create_second_relation(app, people):
    sender, recipient, _ = people
    first, second = app.test_client(), app.test_client()
    as_user(first, sender)
    first.post(f'/social/add/{recipient.id}')
    first.post(f'/social/add/{recipient.id}')
    as_user(second, recipient)
    second.post(f'/social/add/{sender.id}')
    assert Friendship.query.count() == 1
    assert Notification.query.count() == 1


def test_only_recipient_can_accept_or_reject(app, people):
    sender, recipient, outsider = people
    relation = Friendship(user_id=sender.id, friend_id=recipient.id)
    db.session.add(relation)
    db.session.commit()
    client = app.test_client()
    for actor in (sender, outsider):
        as_user(client, actor)
        client.post(f'/social/accept/{relation.id}')
        client.post(f'/social/reject/{relation.id}')
        assert db.session.get(Friendship, relation.id).status == 'pending'
    assert ActivityLog.query.count() == Notification.query.count() == 0


def test_rejection_allows_new_request(app, people):
    sender, recipient, _ = people
    first, second = app.test_client(), app.test_client()
    as_user(first, sender)
    first.post(f'/social/add/{recipient.id}')
    relation_id = Friendship.query.one().id
    as_user(second, recipient)
    assert second.post(f'/social/reject/{relation_id}').status_code == 302
    assert Friendship.query.count() == 0
    as_user(first, sender)
    first.post(f'/social/add/{recipient.id}')
    assert Friendship.query.one().status == 'pending'


def test_search_and_requests_exclude_private_and_blocked_targets(app, people):
    sender, recipient, outsider = people
    recipient.is_public = False
    outsider.is_active_user = False
    db.session.commit()
    client = app.test_client()
    as_user(client, sender)
    for target in (recipient, outsider):
        response = client.get('/social/search', query_string={'q': target.username})
        assert f'/social/add/{target.id}' not in response.get_data(as_text=True)
        assert client.post(f'/social/add/{target.id}').status_code == 404
    assert client.post(f'/social/add/{sender.id}').status_code == 302
    assert client.post('/social/add/999999').status_code == 404
    assert Friendship.query.count() == 0


def test_outsider_cannot_remove_other_users_friendship(app, people):
    sender, recipient, outsider = people
    db.session.add(Friendship(user_id=sender.id, friend_id=recipient.id, status='accepted'))
    db.session.commit()
    client = app.test_client()
    as_user(client, outsider)
    assert client.post(f'/social/remove/{recipient.id}').status_code == 404
    assert Friendship.query.one().status == 'accepted'


def test_social_forms_require_csrf_token(app, people):
    sender, recipient, _ = people
    app.config['WTF_CSRF_ENABLED'] = True
    client = app.test_client()
    as_user(client, sender)
    assert client.post(f'/social/add/{recipient.id}').status_code == 400
    assert Friendship.query.count() == 0
    page = client.get('/social/search', query_string={'q': recipient.username})
    assert 'name="csrf_token"' in page.get_data(as_text=True)
