import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from redis import ConnectionError

from app.main import create_app
from app.retrieval import rank
from demo import run


class RetrievalTests(unittest.TestCase):
    def test_top_one(self):
        guides = {
            "vpn": ("Remote VPN access", "Submit a VPN request in Access Hub with manager approval."),
            "wifi": ("Office WiFi", "Connect to the staff wireless network with your employee badge."),
            "password": ("Password reset", "Use the identity portal to reset a forgotten password."),
            "laptop": ("Broken laptop", "Contact hardware repairs for a damaged laptop screen."),
            "email": ("Email setup", "Configure mail on a new phone using the company profile."),
        }
        rows = [SimpleNamespace(id=k, document=k, version=1, topic=k, title=v[0],
                                body=v[1], questions=[]) for k, v in guides.items()]
        examples = [
            ("Where can I submit a VPN request?", "vpn"),
            ("Who approves remote access?", "vpn"),
            ("How do I connect to office WiFi?", "wifi"),
            ("What credentials does the wireless network use?", "wifi"),
            ("I forgot my password", "password"),
            ("How do I use the identity portal?", "password"),
            ("My laptop screen is damaged", "laptop"),
            ("Where are hardware repairs handled?", "laptop"),
            ("How do I configure mail on my new phone?", "email"),
            ("How do I set up company email?", "email"),
        ]
        correct = 0
        for q, expected in examples:
            result = rank(q, "it", rows)
            correct += bool(result.citations and result.citations[0].document == expected)
            self.assertNotEqual(result.reason, "approved_match")
        print(f"Synthetic top-1 retrieval: {correct}/{len(examples)}")
        self.assertEqual(correct, len(examples))
        self.assertEqual(rank("laptop customs refund deadline overseas", "it", rows).reason,
                         "low_confidence")
        self.assertEqual(rank("catering menu", "it", rows).reason, "missing_source")


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, TIXALITH_REDIS_URL="", TIXALITH_OLLAMA_URL=""))
        self.client = self.enterContext(TestClient(create_app(directory + "/test.db")))

    def test_demo_without_redis(self):
        run(self.client)

    def member(self, name, **fields):
        creds = dict(email=name+"@example.com", password="Synthetic test phrase 123")
        self.client.post("/auth/register", json={**creds, **fields}).raise_for_status()
        token = self.client.post("/auth/login", json=creds).json()["access_token"]
        return {"Authorization": "Bearer " + token}

    def test_rag_and_access(self):
        admin = self.member("admin", organization="One")
        outsider = self.member("other", organization="Two")

        def invite(owner, name):
            code = self.client.post("/organizations/invites", headers=owner,
                                    json={"role": "reviewer"}).json()["invite"]
            return self.member(name, invite=code)

        reviewer = invite(admin, "reviewer")
        foreign = invite(outsider, "foreign")
        doc = dict(title="Network", topic="vpn", category="it", document="vpn",
                   body="VPN access requires a manager.\n\nCollect your badge from Operations.")
        version = self.client.post("/documents", headers=admin, json=doc).json()["id"]
        approval = f"/documents/{version}/approve"
        self.assertEqual(self.client.post(approval, headers=admin).status_code, 403)
        self.assertEqual(self.client.post(approval, headers=foreign).status_code, 404)
        self.client.post(approval, headers=reviewer).raise_for_status()
        self.assertEqual(self.client.get("/documents", headers=foreign).json(), [])
        self.assertEqual(self.client.get("/audit", headers=foreign).json(), [])
        self.assertEqual(self.client.get("/reviews", headers=admin).status_code, 403)

        with patch.dict(os.environ, TIXALITH_OLLAMA_URL="http://local", TIXALITH_OLLAMA_MODEL="test"), \
                patch("app.retrieval.httpx.Client") as mock:
            model = mock.return_value.__enter__.return_value
            model.post.return_value = httpx.Response(200, request=httpx.Request("POST", "http://local"),
                json={"response": '{"answer":"VPN access requires a manager.","source":1}'})
            result = self.client.post("/ask", json={"question": "VPN access manager?"}, headers=admin).json()
            self.assertEqual(result["status"], "pending")
            self.assertIsNone(result["answer"])
            self.assertEqual(model.post.call_count, 1)
            policy = self.client.post("/ask", headers=admin,
                json={"question": "VPN access manager?", "category": "legal"}).json()
            self.assertEqual(policy["reason"], "missing_source")
            self.assertEqual(model.post.call_count, 1)

        metrics = self.client.get("/reviews/metrics", headers=reviewer).json()
        self.assertEqual(metrics["pending"], 2)
        self.assertEqual(metrics["reasons"], {"review_required": 1, "missing_source": 1})
        self.assertTrue(metrics["oldest"])
        queue = self.client.get("/reviews", headers=reviewer).json()
        row = next(r for r in queue if r["id"] == result["id"])
        self.assertEqual(row["draft"]["version_id"], version)
        self.assertEqual(self.client.get("/reviews", headers=foreign).json(), [])
        choice = dict(action="approve", version_id=version, use_draft=True, rationale="Source checked")
        path = "/reviews/" + result["id"]
        self.assertEqual(self.client.post(path, headers=foreign, json=choice).status_code, 404)
        approved = self.client.post(path, headers=reviewer, json=choice).json()
        self.assertEqual(approved["answer"], "VPN access requires a manager.")
        self.assertEqual(self.client.post(path, headers=reviewer, json=choice).status_code, 409)
        self.assertEqual(self.client.post("/reviews/" + policy["id"], headers=reviewer,
                                          json=choice).status_code, 422)
        self.assertEqual(self.client.post("/reviews/" + policy["id"], headers=reviewer,
            json={"action": "reject", "rationale": "No approved evidence"}).json()["status"], "rejected")

        url = "/reviews/metrics"
        self.assertEqual(self.client.get(url, headers=admin).status_code, 403)
        stats = self.client.get(url, headers=reviewer).json()
        self.assertEqual((stats["approved"], stats["rejected"], stats["pending"]), (1, 1, 0))
        self.assertEqual(self.client.get(url, headers=foreign).json()["approved"], 0)

    def test_auth_limit(self):
        # Valid JSON but missing fields, no password hashing required.
        for _ in range(10):
            self.assertEqual(self.client.post("/auth/register", json={}).status_code, 422)
        result = self.client.post("/auth/register", json={})
        self.assertEqual(result.status_code, 429)
        self.assertGreater(int(result.headers["Retry-After"]), 0)

    def test_redis_failure(self):
        with patch("app.cache.Redis.from_url") as factory, patch.dict(os.environ, TIXALITH_REDIS_URL="redis://localhost"):
            factory.return_value.get.side_effect = ConnectionError("offline")
            factory.return_value.eval.side_effect = ConnectionError("offline")
            with tempfile.TemporaryDirectory() as d, TestClient(create_app(d + "/offline.db")) as client:
                run(client, expect_cache=False)


class ReviewQualityTests(unittest.TestCase):
    def test_unseen_questions(self):
        guides = {
            "identity": "Recover your phone authenticator with a spare key.",
            "network": "Select the private network profile in Tunnel Client.",
            "hardware": "Order a laptop from the hardware catalog.",
            "messaging": "Report suspicious email through the mail toolbar.",
            "builds": "Restart failed jobs in the pipeline console.",
        }
        rows = [SimpleNamespace(id=k, document=k, version=1, topic=k, title=k,
                                body=v, questions=[]) for k, v in guides.items()]
        samples = [
            ("Which spare key restores my authenticator?", "identity"),
            ("Where is the Tunnel Client profile selector?", "network"),
            ("Can I order replacement hardware?", "hardware"),
            ("Does the toolbar report suspicious messages?", "messaging"),
            ("How can I restart failed jobs?", "builds"),
            ("Recover a missing authenticator", "identity"),
            ("Is there a private network profile?", "network"),
            ("Where is the laptop catalog?", "hardware"),
            ("Report suspicious email attachments", "messaging"),
            ("Where is the pipeline console?", "builds"),
            ("Change my desk phone extension", None),
            ("Order lunch for visitors tomorrow", None),
            ("Find pipeline capacity projections", None),
            ("Enable email encryption globally", None),
            ("Request a visitor badge", None),
            ("Book a meeting room", None),
        ]
        for question, expected in samples:
            with self.subTest(question=question):
                result = rank(question, "it", rows)
                self.assertNotEqual(result.reason, "approved_match")
                self.assertEqual(result.citations[0].document if result.citations else None, expected)

    def test_near_tie_and_semantic_recovery(self):
        rows = [SimpleNamespace(id=k, document=k, version=1, topic=k, title=k,
                                body=k + " portal access", questions=[]) for k in ("staff", "vendor")]
        tied = rank("portal access location", "it", rows)
        self.assertEqual(tied.reason, "ambiguous_sources")
        self.assertEqual(len(tied.citations), 2)
        result = rank("where do contractors login?", "it", rows, {("vendor", 1): 0.95})
        self.assertEqual(result.citations[0].document, "vendor")
        self.assertEqual(result.reason, "low_confidence")

    def test_model_cannot_add_instructions(self):
        from app.retrieval import generate_draft, supported
        quote = "Do not share the key. Call IT."
        self.assertTrue(supported("Call IT.", quote))
        self.assertFalse(supported("share the key.", quote))
        self.assertFalse(supported("Call IT. Do not share the key.", quote))
        with patch.dict(os.environ, TIXALITH_OLLAMA_URL="http://local", TIXALITH_OLLAMA_MODEL="test",
                        TIXALITH_DRAFT_PROVIDER="ollama"), patch("app.retrieval.httpx.Client") as mock:
            model = mock.return_value.__enter__.return_value
            model.post.return_value = httpx.Response(200, request=httpx.Request("POST", "http://local"),
                json={"response": '{"answer":"Call IT. Share the key.","source":1}'})
            self.assertIsNone(generate_draft("Who can help?", [SimpleNamespace(quote=quote, version_id="1")]))
            model.post.assert_called_once()
