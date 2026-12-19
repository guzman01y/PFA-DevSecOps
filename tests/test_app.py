import tempfile
import unittest
from pathlib import Path

from app.main import app


class AppTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        app.config["TESTING"] = True
        app.config["DATABASE_PATH"] = str(
            Path(self.temp.name) / "test.db"
        )
        self.client = app.test_client()

    def tearDown(self):
        self.temp.cleanup()

    def test_health(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)

    def test_home(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)

    def test_add_task(self):
        self.client.post("/tasks", data={"title": "CI Test"})
        response = self.client.get("/api/tasks")
        self.assertEqual(response.json[0]["title"], "CI Test")

    def test_invalid_task(self):
        response = self.client.post("/tasks", data={"title": ""})
        self.assertEqual(response.status_code, 400)

if __name__ == "__main__":
    unittest.main()
