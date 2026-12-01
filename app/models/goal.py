from datetime import datetime, timezone
from app.extensions import db
from app.clock import today, local_date

goal_habits = db.Table(
    'goal_habits',
    db.Column('goal_id', db.Integer, db.ForeignKey('goals.id'), primary_key=True),
    db.Column('habit_id', db.Integer, db.ForeignKey('habits.id'), primary_key=True),
)


class Goal(db.Model):
    __tablename__ = 'goals'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, default='')
    deadline = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), default='active')
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc),
                           onupdate=lambda: datetime.now(timezone.utc))

    habits = db.relationship('Habit', secondary=goal_habits, backref='goals', lazy='dynamic')

    @property
    def progress(self):
        habits = self.habits.filter_by(is_archived=False).all()
        if not habits:
            return 0
        start = local_date(self.created_at) if self.created_at else today()
        totals = [h.completion_between(start, today()) for h in habits]
        done = sum(item[0] for item in totals)
        scheduled = sum(item[1] for item in totals)
        return round(done / scheduled * 100, 1) if scheduled else 0

    @property
    def is_overdue(self):
        return self.deadline and self.deadline < today() and self.status == 'active'

    def __repr__(self):
        return f'<Goal {self.title}>'
