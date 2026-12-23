from fastapi.testclient import TestClient

from server.main import app
from server.seed import seed

# Shared by all test files: fill the test database with the demo data once,
# and make one test client that sends requests to the app without a real server.
seed()
client = TestClient(app)


def login_as(email):
    # Make a user and log in. Returns the header that protected routes need.
    client.post("/signup", json={"name": "Test", "email": email, "password": "password-123"})
    response = client.post("/login", json={"email": email, "password": "password-123"})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
