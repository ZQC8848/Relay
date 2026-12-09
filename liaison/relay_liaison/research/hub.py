"""The Researcher's only way out: the hub.

A Liaison never calls another Liaison. It sends an A2A message to the hub with its own
credential (`qcl.<member>.<secret>`); the hub runs its pipeline (identity, who may ask whom,
hop and rate limits, screening, audit), owns the task, and calls the teammate's Liaison.
"""
import json
import uuid

import httpx


class HubError(Exception):
    pass


class HubClient:
    def __init__(self, hub_url: str, workspace: str, token: str, http: httpx.AsyncClient | None = None, timeout: float = 90) -> None:
        parts = token.split(".")
        if len(parts) != 3 or parts[0] != "qcl":
            raise ValueError("LIAISON_TOKEN must be a Liaison credential (qcl.<member>.<secret>)")
        self.member_id = parts[1]
        self.workspace = workspace
        self._base = hub_url.rstrip("/")
        self._headers = {"x-qca2a-token": token, "content-type": "application/json"}
        self._http = http or httpx.AsyncClient()
        self._timeout = timeout

    async def directory(self) -> list[dict]:
        """Who in the workspace has a Liaison, and what each card says it can answer."""
        r = await self._http.get(f"{self._base}/ws/{self.workspace}/liaisons", headers=self._headers, timeout=10)
        if r.status_code != 200:
            raise HubError(f"the hub answered HTTP {r.status_code} for the Liaison directory")
        return [row for row in r.json().get("liaisons", []) if isinstance(row, dict) and isinstance(row.get("member"), str) and isinstance(row.get("name"), str)]

    async def ledger(self) -> list[dict]:
        """The team's approved decisions. Used to choose whom to ask; an unreachable ledger is an empty one."""
        try:
            r = await self._http.get(f"{self._base}/ws/{self.workspace}/ledger", headers=self._headers, timeout=10)
            rows = r.json().get("entries", []) if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError):
            return []
        return [e for e in rows if isinstance(e, dict) and isinstance(e.get("memberId"), str) and isinstance(e.get("text"), str)][:200]

    async def publish_card(self, fields: dict) -> None:
        r = await self._http.put(f"{self._base}/ws/{self.workspace}/liaison/card", headers=self._headers, content=json.dumps(fields), timeout=10)
        if r.status_code != 200:
            raise HubError(f"the hub answered HTTP {r.status_code} for the card update")

    async def ask(self, member_id: str, text: str) -> dict:
        """One question to one member's Liaison, as a new A2A task. Returns the task as the hub reports it."""
        body = {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": {"messageId": str(uuid.uuid4()), "role": "ROLE_USER", "parts": [{"text": text}]}}}
        try:
            r = await self._http.post(f"{self._base}/a2a/{self.workspace}/{member_id}", headers=self._headers, content=json.dumps(body), timeout=self._timeout)
            out = r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise HubError(f"the hub could not be reached ({type(e).__name__})") from e
        if r.status_code != 200 or "error" in out:
            raise HubError(str((out.get("error") or {}).get("message") or out.get("error") or f"HTTP {r.status_code}")[:200])
        task = (out.get("result") or {}).get("task")
        if not isinstance(task, dict):
            raise HubError("the hub returned no task")
        return task
