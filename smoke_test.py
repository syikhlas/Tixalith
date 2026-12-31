"""Exercise a local Tixalith demo, deleting only the ticket created here."""
import httpx


def check():
    with httpx.Client(base_url="http://127.0.0.1:8000", trust_env=False) as client:
        client.get("/ready").raise_for_status()
        data = {"subject": "Smoke test", "description": "Synthetic ticket"}
        result = client.post("/tickets", json=data).raise_for_status().json()
        path = f"/tickets/{result['id']}"
        try:
            assert client.get(path).raise_for_status().json() == result
            data["status"] = "closed"
            client.put(path, json=data).raise_for_status()
            assert client.get(path).raise_for_status().json()["status"] == "closed"
            client.get("/tickets?limit=1").raise_for_status()
        finally:
            client.delete(path).raise_for_status()
        assert client.get(path).status_code == 404
        print("Ticket API checks passed")


if __name__ == "__main__":
    check()
