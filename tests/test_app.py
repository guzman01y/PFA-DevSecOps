import re
import tempfile
import unittest
from pathlib import Path

from app.main import app


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        app.config["TESTING"] = True
        app.config["DATABASE_PATH"] = str(Path(self.temp.name) / "test.db")
        self.client = app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)

    def test_home(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def token(self):
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def test_missing_token(self):
        self.assertEqual(
            self.client.post("/tasks", data={"title": "x"}).status_code, 400
        )
        self.assertEqual(self.client.get("/api/tasks").json, [])

    def test_invalid_token(self):
        self.token()
        for token in ("invalid", "é"):
            response = self.client.post(
                "/tasks", data={"title": "x", "csrf_token": token}
            )
            self.assertEqual(response.status_code, 400)

    def test_other_session(self):
        token = self.token()
        other = app.test_client()
        other.get("/")
        self.assertEqual(
            other.post("/tasks", data={"title": "x", "csrf_token": token}).status_code,
            400,
        )

    def test_headers(self):
        for path in ("/", "/health", "/api/tasks", "/missing"):
            h = self.client.get(path).headers
            self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
            self.assertEqual(h["X-Frame-Options"], "DENY")
            self.assertEqual(h["X-Content-Type-Options"], "nosniff")
            for key in (
                "Permissions-Policy",
                "Cross-Origin-Opener-Policy",
                "Cross-Origin-Embedder-Policy",
                "Cross-Origin-Resource-Policy",
            ):
                self.assertIn(key, h)

    def test_stylesheet(self):
        with self.client.get("/static/tasks.css") as response:
            self.assertEqual(response.mimetype, "text/css")

    def test_escaping(self):
        title = "<b>exemple</b>"
        self.client.post("/tasks", data={"title": title, "csrf_token": self.token()})
        self.assertIn(
            "&lt;b&gt;exemple&lt;/b&gt;", self.client.get("/").get_data(as_text=True)
        )
        self.assertEqual(self.client.get("/api/tasks").mimetype, "application/json")

    def test_add_task(self):
        self.client.post(
            "/tasks", data={"title": "CI Test", "csrf_token": self.token()}
        )
        response = self.client.get("/api/tasks")
        self.assertEqual(response.json[0]["title"], "CI Test")

    def test_invalid_task(self):
        response = self.client.post(
            "/tasks", data={"title": "", "csrf_token": self.token()}
        )
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
