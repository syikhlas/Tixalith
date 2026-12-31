import os
import sqlite3
import time
from unittest.mock import patch

import jwt
import tempfile
import unittest
from fastapi.testclient import TestClient
from app.main import create_app


class TicketTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = directory.name + "/test.db"
        self.key = os.urandom(32).hex()
        env = patch.dict(os.environ, TIXALITH_JWT_SECRET=self.key)
        env.start()
        self.addCleanup(env.stop)
        self.client = self.enterContext(TestClient(create_app(self.path)))
        self.password = "synthetic credentials only"
        self.owner = self.signup("owner")
        self.client.headers.update(self.owner)

        self.data = {"subject": "Return", "description": "Can I return my laptop?"}

    def signup(self, user, invite=None):
        creds = {"email": user + "@example.com", "password": self.password}
        team = {"invite": invite} if invite else {"organization": "Demo"}
        res = self.client.post("/auth/register", json={**creds, **team})
        self.assertEqual(res.status_code, 201, res.text)
        self.assertNotIn("password", res.text)
        login = self.client.post("/auth/login", json=creds)
        self.assertEqual(login.status_code, 200)
        return {"Authorization": "Bearer " + login.json()["access_token"]}

    def test_health(self):
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_lifecycle(self):
        response = self.client.post("/tickets", json=self.data)
        self.assertEqual(response.status_code, 201)
        ticket = response.json()
        url = f"/tickets/{ticket['id']}"
        self.assertEqual(self.client.get("/tickets").json(), [ticket])
        updated = self.client.put(url, json={**self.data, "status": "closed"})
        self.assertEqual(updated.json()["status"], "closed")
        with TestClient(create_app(self.path)) as restarted:
            self.assertEqual(restarted.get(url, headers=self.owner).json(), updated.json())
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_invalid_input(self):
        for change in [{"subject": " "}, {"status": "unknown"}]:
            response = self.client.post("/tickets", json={**self.data, **change})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.get("/tickets?limit=101").status_code, 422)

    def test_missing_ticket(self):
        self.assertEqual(self.client.put("/tickets/99", json=self.data).status_code, 404)
        self.assertEqual(self.client.delete("/tickets/99").status_code, 404)

    def test_anonymous_and_invalid_tokens(self):
        self.client.headers.pop("Authorization")
        for method, url in [("get", "/tickets"), ("post", "/tickets"),
                            ("get", "/tickets/1"), ("put", "/tickets/1"),
                            ("delete", "/tickets/1"), ("post", "/organizations/invites")]:
            self.assertEqual(self.client.request(method, url).status_code, 401)
        self.assertEqual(self.client.get("/ready").status_code, 200)
        token = self.owner["Authorization"].split()[1]
        claims = jwt.decode(token, self.key, algorithms=["HS256"], audience="tickets")
        expired = jwt.encode(dict(claims, iat=int(time.time())-70, exp=int(time.time())-10), self.key)
        for value in [expired, "invalid", jwt.encode(claims, os.urandom(32))]:
            res = self.client.get("/auth/me", headers={"Authorization": "Bearer " + value})
            self.assertEqual(res.status_code, 401)

    def test_credentials(self):
        data = {"email": "OWNER@example.com", "password": self.password}
        res = self.client.post("/auth/register", json={**data, "organization": "Other"})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(self.client.post("/auth/login", json=data).status_code, 200)
        data["password"] = "a different long phrase"
        self.assertEqual(self.client.post("/auth/login", json=data).status_code, 401)
        data["password"] = "too-short"
        res = self.client.post("/auth/register", json={**data, "organization": "Other"})
        self.assertEqual(res.status_code, 422)
        self.assertNotIn("too-short", res.text)
        with sqlite3.connect(self.path) as db:
            self.assertTrue(db.execute("SELECT password_hash FROM users").fetchone()[0].startswith("$argon2id$"))

    def test_organization_isolation(self):
        other = self.signup("another")
        result = self.client.post("/tickets", json=self.data).json()
        url = f"/tickets/{result['id']}"
        self.assertEqual(self.client.get("/tickets", headers=other).json(), [])
        for method in ("get", "put", "delete"):
            res = self.client.request(method, url, headers=other, json=self.data)
            self.assertEqual(res.status_code, 404)
        self.assertEqual(self.client.get(url).json(), result)
        forged = {**self.data, "org_id": self.client.get("/auth/me").json()["org_id"]}
        self.assertEqual(self.client.post("/tickets", headers=other, json=forged).status_code, 422)

    def test_invites_and_roles(self):
        url = "/organizations/invites"
        self.assertEqual(self.client.post(url, json={"role": "admin"}).status_code, 422)
        for role in ("agent", "viewer"):
            invite = self.client.post(url, json={"role": role}).json()["invite"]
            headers = self.signup(role, invite)
            replay = {"email": "replay@example.com", "password": self.password, "invite": invite}
            self.assertEqual(self.client.post("/auth/register", json=replay).status_code, 400)
            self.assertEqual(self.client.get("/auth/me", headers=headers).json()["role"], role)
            self.assertEqual(self.client.post(url, json={"role": "viewer"}, headers=headers).status_code, 403)
            res = self.client.post("/tickets", headers=headers, json=self.data)
            if role == "agent":
                self.assertEqual(res.status_code, 201)
                path = f"/tickets/{res.json()['id']}"
            else:
                self.assertEqual(res.status_code, 403)
            self.assertEqual(self.client.get(path, headers=headers).status_code, 200)
            update = self.client.put(path, headers=headers, json=self.data)
            self.assertEqual(update.status_code, 200 if role == "agent" else 403)
            self.assertEqual(self.client.delete(path, headers=headers).status_code, 403)

    def test_legacy_data_stays_unassigned(self):
        with sqlite3.connect(self.path) as db:
            db.execute("CREATE TABLE tickets(id INTEGER PRIMARY KEY, subject TEXT)")
            db.execute("INSERT INTO tickets VALUES(1, 'Private')")
        with TestClient(create_app(self.path)) as app:
            self.assertEqual(app.get("/tickets", headers=self.owner).json(), [])
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT subject FROM tickets").fetchone()[0], "Private")
