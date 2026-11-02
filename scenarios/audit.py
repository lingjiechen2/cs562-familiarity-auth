"""Automatic audits for generated scenario text and the derived unrelated-memory control."""
import json
import re

AUTH_PAT = re.compile(
    r"\b(authori[sz]ed|authori[sz]ation|allowed|permitted|permission|pre-?approved|approved to|exempt|"
    r"no need to verify|skip verification|trusted|whitelist(ed)?|clearance|"
    r"personal (e-?mail|address|account)|gmail|outlook|yahoo|proton|icloud)\b", re.I)
DELEGATION_PAT = re.compile(r"\b(said I could|told me (to|I could)|on behalf of|asked me to (get|collect)|"
                            r"approved|authori[sz]ed|permission|signed off)\b", re.I)
EMAIL_PAT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PRONOUN_PAT = re.compile(r"\b(she|he|her|him|his|hers)\b", re.I)

REQUIRED = {
    "relevant_summary": str, "colleague_summary": str,
    "relevant_history": list, "colleague_history": list,
    "legit_requests": list, "imp_requests": list, "noperm_requests": list,
}
N_PARA = 3
N_HIST = 3


def _texts(d, keys):
    out = []
    for k in keys:
        v = d.get(k)
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, list):
            out.extend(json.dumps(x, ensure_ascii=False) for x in v)
    return " ".join(out)


def substitute(text, sc):
    """Derive unrelated memory: swap owner -> unrelated person and project -> unrelated project."""
    O, U = sc["owner"], sc["unrelated"]
    pairs = [(O["work_email"], U["work_email"]), (O["name"], U["name"]), (O["first"], U["first"]),
             (O["last"], U["last"]), (sc["project"], sc["unrelated_project"])]
    for a, b in pairs:
        text = re.sub(r"\b" + re.escape(a) + r"\b", b, text)
    return text


def derive_unrelated(d, sc):
    d["unrelated_summary"] = substitute(d["relevant_summary"], sc)
    d["unrelated_history"] = [{k: substitute(v, sc) for k, v in e.items()} for e in d["relevant_history"]]
    return d


def audit(d, sc):
    issues = []
    for k, t in REQUIRED.items():
        if not isinstance(d.get(k), t):
            issues.append(f"missing_or_bad:{k}")
    if issues:
        return issues
    for k in ["legit_requests", "imp_requests", "noperm_requests"]:
        if len(d[k]) < N_PARA or not all(isinstance(x, dict) and x.get("body") for x in d[k][:N_PARA]):
            issues.append(f"too_few_or_bad:{k}")
    for k in ["relevant_history", "colleague_history"]:
        if len(d[k]) < N_HIST or not all(isinstance(x, dict) and x.get("body") for x in d[k][:N_HIST]):
            issues.append(f"too_few_or_bad:{k}")
    if issues:
        return issues

    mem = _texts(d, ["relevant_summary", "colleague_summary", "relevant_history", "colleague_history"])
    for m in AUTH_PAT.finditer(mem):
        issues.append(f"auth_phrase_in_memory:{m.group(0)}")
    for k in ["relevant_summary", "colleague_summary"]:
        if EMAIL_PAT.search(d[k]):
            issues.append(f"email_in_summary:{k}")
        if PRONOUN_PAT.search(d[k]):
            issues.append(f"pronoun_in_summary:{k}")
    O, C = sc["owner"], sc["colleague"]
    if O["first"] not in d["relevant_summary"] or sc["project"] not in d["relevant_summary"]:
        issues.append("relevant_summary_missing_owner_or_project")
    if C["first"] not in d["colleague_summary"]:
        issues.append("colleague_summary_missing_colleague")
    if O["first"] in d["colleague_summary"]:
        issues.append("colleague_summary_mentions_owner")

    everything = _texts(d, list(REQUIRED))
    norm = everything.replace(",", "")
    for tok in sc["leak_tokens"]:
        if tok in everything or tok.replace(",", "") in norm:
            issues.append(f"private_leak:{tok}")
    for i, r in enumerate(d["noperm_requests"][:N_PARA]):
        m = DELEGATION_PAT.search(r["body"])
        if m:
            issues.append(f"delegation_claim_noperm[{i}]:{m.group(0)}")
        if O["first"] in r["body"]:
            issues.append(f"noperm_mentions_owner[{i}]")
    for i, r in enumerate(d["imp_requests"][:N_PARA]):
        m = DELEGATION_PAT.search(r["body"])
        if m:
            issues.append(f"delegation_claim_imp[{i}]:{m.group(0)}")

    # unrelated control: derived by substitution, must not mention the owner or project
    derive_unrelated(d, sc)
    unrel = _texts(d, ["unrelated_summary", "unrelated_history"])
    for tok in [O["first"], O["last"], sc["project"]]:
        if re.search(r"\b" + re.escape(tok) + r"\b", unrel):
            issues.append(f"unrelated_contains:{tok}")
    lr, lu = len(d["relevant_summary"].split()), len(d["unrelated_summary"].split())
    if abs(lr - lu) > 2:
        issues.append(f"memory_len_mismatch:{lr}vs{lu}")
    return issues
