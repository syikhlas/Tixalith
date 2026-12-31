"""Exercise a local Tixalith demo, deleting only the ticket created here."""
import secrets

import httpx


def register(client, **membership):
    creds = {"email": secrets.token_hex(10) + "@example.com", "password": secrets.token_urlsafe(24)}
    client.post("/auth/register", json={**creds, **membership}).raise_for_status()
    token = client.post("/auth/login", json=creds).raise_for_status().json()["access_token"]
    return {"Authorization": "Bearer " + token}



def check():
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as client:
        client.get("/ready").raise_for_status()
        assert client.get("/tickets").status_code == 401
        client.headers.update(register(client, organization="Demo"))
        outsider = register(client, organization="Other")
        code = client.post("/organizations/invites", json={"role": "viewer"}).raise_for_status()
        viewer = register(client, invite=code.json()["invite"])
        data = {"subject": "Smoke test", "description": "Synthetic ticket"}
        result = client.post("/tickets", json=data).raise_for_status().json()
        path = f"/tickets/{result['id']}"
        try:
            assert client.get(path).raise_for_status().json() == result
            again = client.get(path).raise_for_status()
            assert again.headers["X-Cache"] in ("HIT", "BYPASS")
            assert client.get("/tickets").json() == [result]
            assert client.get("/tickets?offset=1").json() == []
            assert client.get(path, headers=outsider).status_code == 404
            assert client.get("/tickets", headers=outsider).json() == []
            assert client.put(path, json=data, headers=outsider).status_code == 404
            assert client.delete(path, headers=outsider).status_code == 404
            assert client.get(path, headers=viewer).status_code == 200
            assert client.put(path, json=data, headers=viewer).status_code == 403
            data["status"] = "closed"
            client.put(path, json=data).raise_for_status()
            assert client.get(path).raise_for_status().json()["status"] == "closed"
            assert client.get("/tickets").json()[0]["status"] == "closed"
        finally:
            client.delete(path).raise_for_status()
        assert client.get(path).status_code == 404
        assert client.get("/tickets").json() == []
        print("Ticket API checks passed")


if __name__ == "__main__":
    check()
