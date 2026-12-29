from starlette.datastructures import URL, Headers


def cookie_headers(cookies: dict[str, str]) -> Headers:
    return Headers({"cookie": "; ".join(f"{name}={value}" for name, value in cookies.items())})


class Request:
    def __init__(self, url="http://localhost", query_params=None, cookies=None):
        self.url = URL(url)
        self.query_params = query_params or {}
        self.headers = cookie_headers(cookies or {})


class Response:
    def __init__(self, url="http://localhost", json_content=None, text=None, headers=None, status_code=200):
        self.url = URL(url)
        self.json_content = json_content or {}
        self.text = "{}" if text is None else text
        self.headers = headers or {}
        self.status_code = status_code
        self.is_success = 200 <= status_code < 300

    def json(self):
        return self.json_content


class AnythingDict:
    def __init__(self, data=None):
        self.data = data or {}

    def __getitem__(self, key):
        return self.data.get(key, "test")

    def __contains__(self, key):
        return True

    def __repr__(self):
        return "<AnythingDict>"

    def get(self, key, default=None):
        return self.data.get(key, default) or "test"


def make_fake_async_client(returns_post: Response, returns_get: Response):
    class FakeAsyncClient:
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            self.headers = {}
            return None

        async def get(self, *args, **kwargs) -> Response:
            return returns_get

        async def post(self, *args, **kwargs) -> Response:
            return returns_post

    return FakeAsyncClient
