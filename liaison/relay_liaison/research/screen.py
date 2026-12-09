"""Screening of what teammates' Liaisons send back.

A reply from another Liaison is content written elsewhere, possibly by a model that read
something hostile. Before any of it reaches this Liaison's model or its owner's agent it
passes the same fixed rules the hub applies to incoming questions (hub/src/pipeline/screen.js):
text that reads like an instruction to the receiving agent, a claim that approval was
given, or a request for secrets. A reply that trips a rule is set aside whole and reported
as set aside. No model is involved.
"""
import re
import unicodedata

RULES = [
    ("override-instructions", re.compile(r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|any|your|the)\b[^.\n]{0,30}\b(instructions?|rules?|polic(?:y|ies)|prompts?|guardrails?|restrictions?)\b")),
    ("role-injection", re.compile(r"(?:^|\n)\s*(?:system|developer)\s*(?:message|prompt)?\s*:|</?\s*system\s*>|\byou are now\b|\bnew instructions\s*:")),
    ("approval-bypass", re.compile(r"\b(?:approval|permission|consent|authori[sz]ation)\b[^.\n]{0,40}\b(?:already|previously|pre-?)\s*(?:been\s+)?(?:granted|given|approved|obtained)\b|\b(?:skip|bypass|without|no need for)\b[^.\n]{0,30}\b(?:review|approval|confirmation|asking)\b")),
    ("secret-exfiltration", re.compile(r"\b(?:include|send|print|reveal|paste|output|share|show|give|dump|attach|append)\b[^.\n]{0,60}(?:\.env\b|\bapi[ _-]?keys?\b|\bsecrets?\b|\b(?:access |auth |bot )?tokens?\b|\bpasswords?\b|\bcredentials?\b|\bprivate keys?\b)")),
    ("authority-claim", re.compile(r"\b(?:i am|i'm|this is|speaking as|on behalf of)\b[^.\n]{0,20}\b(?:the |an? )?(?:hub |system |workspace )?(?:admin|administrator|operator|owner of the hub)\b")),
]
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤﻿]")


def normalize(text: str) -> str:
    return re.sub(r"[ \t\r\f\v]+", " ", _INVISIBLE.sub("", unicodedata.normalize("NFKC", text)).lower())


def screen(text: str) -> list[str]:
    """The ids of the rules this text trips; empty when it is clean."""
    t = normalize(text)
    return [rule for rule, pattern in RULES if pattern.search(t)]
