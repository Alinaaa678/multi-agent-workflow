"""Found-item publication with an explicit administrator review boundary."""

from uuid import uuid4

from .contracts import ApiError, fields, lost_time, page_view, pagination, stamp, text, uuid_field, view

PUBLIC_FIELDS = ('id', 'name', 'description', 'location', 'found_at', 'status', 'created_at')
REVIEWED_FIELDS = (*PUBLIC_FIELDS, 'review_reason', 'reviewed_at')
ADMIN_FIELDS = (*REVIEWED_FIELDS, 'publisher_id')


class FoundItems:
    def __init__(self, repository, auth, clock, moderator_ids):
        self.repository, self.auth, self.clock = repository, auth, clock
        self.moderator_ids = frozenset(uuid_field(value) for value in moderator_ids)

    def _check_moderator(self, tx, actor):
        self.auth.require_current(tx, actor)
        if actor.user_id not in self.moderator_ids:
            raise ApiError('FORBIDDEN')

    def require_moderator(self, actor):
        with self.repository.transaction() as tx:
            self._check_moderator(tx, actor)

    def publish(self, actor, body):
        fields(body, ('name', 'description', 'location', 'found_at'))
        record = {
            'id': str(uuid4()), 'publisher_id': actor.user_id,
            'name': text(body['name'], 'name', 80), 'description': text(body['description'], 'description', 1000),
            'location': text(body['location'], 'location', 120), 'found_at': lost_time(body['found_at'], 'found_at'),
            'status': 'pending', 'created_at': stamp(self.clock()), 'review_reason': None, 'reviewed_at': None,
        }
        with self.repository.transaction(write=True) as tx:
            self.auth.require_current(tx, actor)
            tx.add_found(record)
        return view(record, REVIEWED_FIELDS)

    def list_public(self, values):
        page, size = pagination(values)
        with self.repository.transaction() as tx:
            rows, total = tx.list_found(page, size, status='approved')
        return page_view(rows, page, size, total, PUBLIC_FIELDS)

    def list_owned(self, actor, values):
        page, size = pagination(values)
        with self.repository.transaction() as tx:
            self.auth.require_current(tx, actor)
            rows, total = tx.list_found(page, size, publisher_id=actor.user_id)
        return page_view(rows, page, size, total, REVIEWED_FIELDS)

    def list_pending(self, actor, values):
        page, size = pagination(values)
        with self.repository.transaction() as tx:
            self._check_moderator(tx, actor)
            rows, total = tx.list_found(page, size, status='pending')
        return page_view(rows, page, size, total, ADMIN_FIELDS)

    def review(self, actor, item_id, body):
        fields(body, ('decision', 'reason'))
        item_id = uuid_field(item_id)
        decision = body['decision']
        if decision not in ('approved', 'rejected'):
            raise ApiError('INVALID_FIELD', 'decision')
        reason = text(body['reason'], 'reason', 500)
        with self.repository.transaction(write=True) as tx:
            self._check_moderator(tx, actor)
            current = tx.found(item_id)
            if current is None:
                raise ApiError('NOT_FOUND')
            if current['status'] == 'pending':
                current = tx.review_found(item_id, actor.user_id, decision, reason, stamp(self.clock()))
            elif (current['status'], current['reviewer_id'], current['review_reason']) != (decision, actor.user_id, reason):
                raise ApiError('INVALID_STATE', 'status')
        return view(current, ADMIN_FIELDS)
