#!/usr/bin/env python3
"""Stop hook: refuse to end a turn on a question that only asks approval for an in-scope step,
or on a step announced but not done.

~/.ashborn/AGENTS.md (Autonomy) lists the ask-gates; anything else is done, then reported.
The second stop in a row always passes, so a real gate costs one extra model turn at most."""

import json
import re
import sys

QUESTION = re.compile(
    r"\b(should i|shall i|want me to|would you like me to|ok to|okay to)\b[^?]*\?|\breply\W+go\b", re.I
)
GATE = re.compile(
    r"\b(merg\w*|deploy\w*|prod|production|main|master|staging|business rules?|delet\w*|"
    r"remov\w*|drop\w*|overwrit\w*|archiv\w*|post\w*|ticket|wiki|slack|e-?mail|assum\w*|irreversibl\w*|"
    r"push\w*|forc(?:e|es|ed|ing)|publish\w*|send\w*|shar(?:e|es|ed|ing)|upload\w*|truncat\w*|reset\w*|"
    r"wip(?:e|es|ed|ing)|rotat\w*|revok\w*|keys?|credentials?|pay(?:s|ing|ments?)?|purchas\w*|install\w*|"
    r"permissions?)\b",
    re.I,
)
CONTEXT_GATE = re.compile(r"\b(business rules?|assum\w*)\b", re.I)
PR_TARGET = re.compile(r"\bPRs?\b[^.?!]{0,20}?\b(?:to|into|against)\s+`?(?:main|master)\b", re.I)
ASK_GATE = re.compile(r"\b(public(?:ly)?|releas\w*|purg\w*|migrat\w*|live|rm|kill\w*|grant\w*)\b", re.I)
# only for questions: "answering the comment now" is an announced step, not a gate
TALK_GATE = re.compile(r"\b(repl(?:y|ies|ying|ied)|comment\w*)\b", re.I)
REPLY_GO = re.compile(r"\breply\W+go\b", re.I)
OPEN_QUESTION = re.compile(r"\b(what|which|where|who|how|when)\b[^?]*\bshould i\b", re.I)
READ_ONLY = re.compile(r"\bread-only\b", re.I)
WRITES = re.compile(r"\b(re-?run|write|update|insert|trigger|regenerate|push)\w*\b", re.I)
PROD = re.compile(r"\b(prod|production)\b", re.I)
ANNOUNCED = re.compile(r"\bnext\b\W*\bI['’]ll\b|\bI['’]m \w+ing\b[^.?!]*\bnow\W*$", re.I)
WAITS = re.compile(
    r"\b(after|when|once|until|unless|finish\w*|tomorrow|tonight|if you|your (?:answer|reply|ok|approval))\b|\d\d:\d\d",
    re.I,
)
ANNOUNCED_REASON = (
    "Your last paragraph announces a step you have not done. Continue only if the rules you were given "
    "already allow that step without approval. If they do not, or you are unsure, ask and name the "
    "ask-gate. If it waits on something, say what it waits for, then stop."
)
REASON = (
    "Your last paragraph asks the user to approve a step, but names no ask-gate (merge, deploy, prod, "
    "shared branch, business rule, delete, external post, assumption). Continue only if the rules you were given "
    "(~/.ashborn/AGENTS.md Autonomy) already allow this step without approval. If they do not, or you are unsure, "
    "ask again and name the ask-gate, then stop."
)


def last_paragraph(transcript_path: str) -> str:
    text = ''
    with open(transcript_path, errors='ignore') as transcript:
        lines = transcript.readlines()
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        msg = entry.get('message') if isinstance(entry, dict) else None
        if entry.get('isSidechain') or not isinstance(msg, dict) or msg.get('role') not in ('user', 'assistant'):
            continue
        blocks = msg.get('content')
        blocks = blocks if isinstance(blocks, list) else []
        if msg['role'] == 'user' and not any(isinstance(b, dict) and b.get('type') == 'tool_result' for b in blocks):
            text = ''
        for block in blocks:
            if (
                msg['role'] == 'assistant'
                and isinstance(block, dict)
                and block.get('type') == 'text'
                and block.get('text', '').strip()
            ):
                text = block['text']
    paras = [p for p in re.split(r'\n\s*\n', text.strip()) if p.strip()]
    return paras[-1] if paras else ''


def asks_without_gate(para: str) -> bool:
    if CONTEXT_GATE.search(para):
        return False
    asked = [s for s in re.split(r'(?<=[.?!])\s+', para) if QUESTION.search(s) and not OPEN_QUESTION.search(s)]
    for sentence in asked:
        sentence = REPLY_GO.sub('', PR_TARGET.sub('PR', sentence))
        if READ_ONLY.search(sentence) and not WRITES.search(sentence):
            sentence = PROD.sub('', sentence)
        if GATE.search(sentence) or ASK_GATE.search(sentence) or TALK_GATE.search(sentence):
            return False
    return bool(asked)


def main() -> None:
    data = json.load(sys.stdin)
    if data.get('stop_hook_active') or not data.get('transcript_path'):
        return
    para = last_paragraph(data['transcript_path'])
    if asks_without_gate(para):
        print(json.dumps({'decision': 'block', 'reason': REASON}))
    elif ANNOUNCED.search(para) and not WAITS.search(para) and not (GATE.search(para) or ASK_GATE.search(para)):
        print(json.dumps({'decision': 'block', 'reason': ANNOUNCED_REASON}))


if __name__ == '__main__':
    main()
