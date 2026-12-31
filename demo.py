"""Synthetic Northstar Labs walkthrough. Run on an isolated demo database."""
import os
import secrets
import httpx


def run(client, expect_cache=None):
    def post(path, headers=None, **body):
        response = client.post(path, headers=headers, json=body)
        response.raise_for_status()
        return response.json()

    def account(**fields):
        creds = dict(email=secrets.token_hex(10) + "@example.com", password=secrets.token_urlsafe(24))
        post("/auth/register", **creds, **fields)
        token = post("/auth/login", **creds)["access_token"]
        return {"Authorization": "Bearer " + token}

    admin = account(organization="Northstar Labs")
    reviewer = account(invite=post("/organizations/invites", admin, role="reviewer")["invite"])
    employee = account(invite=post("/organizations/invites", admin, role="viewer")["invite"])
    other = account(organization="Southstar Labs")
    question = "How do I request VPN access?"
    guide = dict(document="network-guide", title="Remote access", topic="vpn-access", category="it",
                 questions=[question], body="Request VPN access in Service Desk under Network. Your manager must approve it.")
    draft = post("/documents", admin, **guide)

    def ask(q=question, who=employee, **fields):
        r = client.post("/ask", headers=who, json=dict(question=q, **fields))
        r.raise_for_status()
        data = r.json()
        print(q, data["reason"], data["confidence"], r.headers["X-Cache"])
        return data, r.headers["X-Cache"]

    assert ask()[0]["reason"] == "missing_source"
    post(f"/documents/{draft['id']}/approve", reviewer)
    answer, first = ask()
    assert answer["answer"] == guide["body"]
    assert answer["citations"][0]["version"] == 1
    print(answer["answer"], "[Remote access v1, paragraph 1]")
    cached, second = ask()
    assert cached["answer"] == answer["answer"]
    if expect_cache is True or (expect_cache is None and os.getenv("TIXALITH_REDIS_URL")):
        assert (first, second) == ("MISS", "HIT")
    assert ask(who=other)[0]["reason"] == "missing_source"
    paraphrase = ask("VPN access request manager?")[0]
    assert paraphrase["status"] == "pending"
    items = client.get("/reviews", headers=reviewer).raise_for_status().json()
    item = next(item for item in items if item["id"] == paraphrase["id"])
    assert item["citations"][0]["version_id"] == draft["id"]
    print("Reviewer draft available:", bool(item["draft"]))
    reviewed = post("/reviews/" + item["id"], reviewer, action="approve",
                    version_id=draft["id"], rationale="Return the original approved instructions.")
    assert reviewed["answer"] == guide["body"]
    assert client.get("/cases/" + answer["id"], headers=other).status_code == 404
    assert ask("Where is the laptop repair depot?")[0]["reason"] == "missing_source"

    rival = post("/documents", admin, **dict(guide, document="vpn-note",
                 body="Request VPN access through the facilities portal instead."))
    post(f"/documents/{rival['id']}/approve", reviewer)
    conflict = ask()[0]
    assert conflict["reason"] == "possible_conflict" and conflict["answer"] is None
    choice = dict(action="approve", version_id=draft["id"], rationale="Network guide governs access.")
    path = "/reviews/" + conflict["id"]
    assert client.post(path, headers=admin, json=choice).status_code == 403
    assert post(path, reviewer, **choice)["answer"] == guide["body"]
    pending = ask()[0]
    post(f"/documents/{rival['id']}/withdraw", reviewer)

    replacement = "Request VPN access in Access Hub. Approval from IT is required."
    v2 = post("/documents", admin, **dict(guide, body=replacement))
    assert ask()[0]["answer"] == guide["body"]
    assert client.get("/cases/" + answer["id"], headers=employee).json()["status"] == "stale"
    post(f"/documents/{v2['id']}/approve", reviewer)
    updated, state = ask()
    assert updated["answer"] == replacement and updated["citations"][0]["version"] == 2
    assert state != "HIT"
    assert client.get("/cases/" + answer["id"], headers=employee).json()["status"] == "stale"
    assert client.post("/reviews/" + pending["id"], headers=reviewer, json=choice).status_code == 409

    policy = post("/documents", admin, category="compliance", document="vpn-privacy",
                  title="VPN log retention", topic="log-retention",
                  body="Northstar Labs routes VPN log retention requests to its Privacy team.")
    post(f"/documents/{policy['id']}/approve", reviewer)
    legal = ask("What is the legal retention policy for VPN logs?")[0]
    assert legal["status"] == "pending" and not legal["citations"] and not legal["answer"]
    approved = post("/reviews/" + legal["id"], reviewer, action="approve",
                    version_id=policy["id"], rationale="Verified the approved privacy policy.")
    assert approved["answer"] == policy["body"]
    events = client.get("/audit", headers=admin).raise_for_status().json()
    assert any(e["target"] == legal["id"] and e["action"] == "approve" for e in events)
    print("Passed: publication, citations, isolation, conflict, human review, updates and audit.")


if __name__ == "__main__":
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False, timeout=35) as client:
        run(client)
