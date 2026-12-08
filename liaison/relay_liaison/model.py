"""The language model behind a Liaison.

MockModel is deterministic and offline: the same question over the same evidence always
gives the same text, so scenarios and CI can run without a key or a bill. Real providers
arrive with the retrieval work; they implement the same one-method interface.
"""
from typing import Protocol


class Model(Protocol):
    name: str

    async def answer(self, owner: str, question: str, evidence: list[str]) -> str: ...


class MockModel:
    name = "mock"

    async def answer(self, owner: str, question: str, evidence: list[str]) -> str:
        if not evidence:
            return f"I have no record of {owner} working on that."
        return f"From {owner}'s notes: " + " ".join(evidence)


def make_model(name: str) -> Model:
    if name == "mock":
        return MockModel()
    raise ValueError(f"unknown model {name!r}; only 'mock' is wired in so far")
