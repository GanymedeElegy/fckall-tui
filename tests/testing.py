"""Общие помощники тестов: клиент, который ведёт себя как открытая страница."""
from flask.testing import FlaskClient

from fckall.web.app import app


class JournalClient(FlaskClient):
    """Клиент с токеном формы: сервер отклоняет POST без него, как чужой запрос."""

    def csrf_token(self):
        """Токен текущей сессии. Первый GET его и создаёт, как при открытии страницы."""
        with self.session_transaction() as session:
            token = session.get('csrf_token')
        if not token:
            self.get('/')
            with self.session_transaction() as session:
                token = session.get('csrf_token')
        return token

    def post(self, *args, **kwargs):
        """POST с токеном: полем формы или заголовком, если тело — JSON."""
        if 'json' in kwargs:
            headers = dict(kwargs.get('headers') or {})
            headers.setdefault('X-CSRF-Token', self.csrf_token())
            kwargs['headers'] = headers
        else:
            kwargs['data'] = {**(kwargs.get('data') or {}), 'csrf_token': self.csrf_token()}
        return super().post(*args, **kwargs)


def client():
    """Клиент приложения для тестов."""
    return JournalClient(app, app.response_class)
