from redis.exceptions import ConnectionError

from helpers import client, login_as
from server import main


def try_login(email, password):
    return client.post("/login", json={"email": email, "password": password})


def test_too_many_wrong_passwords_are_blocked():
    login_as("limit-a@test.com")
    for _ in range(main.MAX_LOGIN_FAILS):
        assert try_login("limit-a@test.com", "wrong").status_code == 401

    # Now even the right password has to wait.
    blocked = try_login("limit-a@test.com", "password-123")
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= main.LOGIN_WAIT_SECONDS

    # Another user is not affected.
    login_as("limit-b@test.com")


def test_can_log_in_again_after_the_wait():
    login_as("limit-c@test.com")
    for _ in range(main.MAX_LOGIN_FAILS + 1):
        response = try_login("limit-c@test.com", "wrong")
    assert response.status_code == 429

    # Don't wait 15 minutes: make the counter expire now, like Redis does at the end.
    main.redis_client.expire(main.login_key("limit-c@test.com"), 0)
    assert try_login("limit-c@test.com", "password-123").status_code == 200


def test_a_good_login_starts_the_count_again():
    login_as("limit-d@test.com")
    for _ in range(2):
        for _ in range(main.MAX_LOGIN_FAILS - 1):
            assert try_login("limit-d@test.com", "wrong").status_code == 401
        assert try_login("limit-d@test.com", "password-123").status_code == 200


def test_an_unknown_email_is_blocked_too():
    # Same answers as for a real user, so nobody can find out which emails exist.
    for _ in range(main.MAX_LOGIN_FAILS):
        assert try_login("nobody@test.com", "wrong").status_code == 401
    assert try_login("nobody@test.com", "wrong").status_code == 429


def test_login_works_when_redis_is_down(monkeypatch):
    login_as("limit-e@test.com")

    class BrokenRedis:
        def pipeline(self):
            raise ConnectionError

        def delete(self, key):
            raise ConnectionError

    monkeypatch.setattr(main, "redis_client", BrokenRedis())
    assert try_login("limit-e@test.com", "password-123").status_code == 200
