from wacbooker import live, session
from wacbooker.config import Config, Login


class _Site:
    member_name = ""

    def __init__(self):
        self.closed = False

    async def login(self):
        return "ok"

    async def close(self):
        self.closed = True


def test_a_new_session_signs_in_and_runs(monkeypatch):
    started = []

    async def start(cfg, login, log):
        log("starting")  # the log is a real tagged logger
        started.append(login.username)
        return _Site()
    monkeypatch.setattr(session, "start", start)
    lv = live.Live()
    try:
        async def fn(site):
            return "read"
        lg = Login("me", "jsmith")
        assert lv.run(Config(), lg, fn, lambda m: None, timeout=10) == "read"
        assert lv.run(Config(), lg, fn, lambda m: None, timeout=10) == "read"
        assert started == ["jsmith"]  # the second call reuses the session
    finally:
        lv.close()
