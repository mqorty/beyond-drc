"""Natural-language -> structured ``board_main_function`` correction JSON.

Deterministic, offline, standard-library only.  The parser only extracts what
the user actually said: the main-function label, explicitly named main-function
devices, excluded devices and the caveat/exclusion clauses (kept as ``note``).
It never invents a label or fills in unmentioned devices; an ambiguous or
incomplete sentence is rejected with the missing part listed instead of being
guessed.

The generated document has exactly the same shape as a hand-written
``corrections.json`` accepted by ``beyond_drc.py correct --corrections`` and is
validated against the given revised ``board_function.confirmed.json`` before it
is returned.
"""
from __future__ import annotations

import re

from .describe import _known_designators, _validate_correction_doc, validate_hypothesis

# Whole clause separators.  A dot only splits at a sentence boundary so values
# such as 3.3V stay inside one clause.
_CLAUSE_SPLIT_RE = re.compile(r"[，,；;。！!？?\n]+|\.(?=\s|$)")
_DESIGNATOR_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]{1,4}\d{1,3})(?![A-Za-z0-9_])")

_LEAD_FILLER_RE = re.compile(
    r"^(?:另外|还有|然后|那|那么|所以|嗯|呃)[，,\s]*"
)

_NOT_ONLY_RE = re.compile(r"不仅|不只|不但|不光")

# Cues that a clause talks about devices implementing the main function.
_INCLUDE_CUE_RE = re.compile(
    r"(?:负责|实现|承担|完成|用于|属于|作为|构成|组成).{0,10}?(?:整板|板子|板)?(?:的)?主功能"
    r"|(?:整板|板子|板)?(?:的)?主功能.{0,8}?(?:由|是|为|包括|含|[:：])"
    r"|(?:主功能|核心功能|关键功能|核心|主要|关键)(?:器件|芯片|电路|模块|部分|元件)"
    r"|(?:main\s+function|core)\s+(?:devices?|chips?|parts?|components?)",
    re.IGNORECASE,
)

# Cues that a clause excludes a device from the main function (power-only,
# auxiliary-only, explicit "not the main function" ...).
_EXCLUDE_CUE_RE = re.compile(
    r"(?:仅|只|只是|仅作为|仅用于|只用于|仅做|只做|仅为|只为|仅仅是|只负责|仅负责)"
    r".{0,12}?(?:供电|电源|辅助|外围|接口|时钟|复位|保护)"
    r"|(?:不代表|不算|不属于|不是|并非|非)(?:整板|板子|板|整块板)?(?:的)?(?:主)?功能"
    r"|(?:不负责|不参与|不实现|不承担|不构成)(?:整板|板子|板)?(?:的)?主功能"
    r"|(?:负责|做|提供).{0,6}?(?:供电|电源)"
    r"|(?:是|为)(?:一颗|一个|一块)?(?:电源|供电)(?:芯片|器件|IC|电路|部分|管理芯片|管理器件)"
    r"|(?:is\s+)?power[- ]only\b|\bonly\s+(?:for\s+)?(?:power|supply)\b"
    r"|\bnot\s+(?:the\s+)?main\s+function\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(r"不是|并非|不算|不属于|不代表|而不是|而非|不叫|不用于|不做")

# Positive label patterns: (regex, group).  "identity" patterns say what the
# board is ("这是一块X板", "主功能是X"); "purpose" patterns ("用于X") are only
# consulted when no identity statement was given.  Two different identity
# statements are ambiguous and rejected instead of picking one.
_LABEL_PATTERNS = [
    (
        r"^(?:整板|整块板|这块板|这块|这板|板子|板|它|该板|本板|此板)?(?:的)?"
        r"(?:(?:主|主要|整板|核心)功能(?!器件|芯片|电路|方案|模块|元件|由)|"
        r"功能(?!器件|芯片|模块)|用途|定位|板子用途)"
        r"(?:其实|实际上|应该|应当)?(?:是|为|[:：])\s*(.+)$",
        "identity",
    ),
    (
        r"^(?:(?:这|它|该|本|此)(?:块|个|款|片)?(?:电路板|板子|板|pcb)?|"
        r"整板|整块板|电路板|板子|板)"
        r"(?:其实|实际上|应该|应当|原本|本来|主要)?"
        r"(?:是|为|属于|叫做|称为|称作)\s*(?:一块|一个|一款|一种|某种)?\s*(.+)$",
        "identity",
    ),
    (
        r"^(?:其实|实际上|准确地说|准确说|正确来说|应该说)\s*(?:是|为)?\s*"
        r"(?:一块|一个|一款|一种|某种)?\s*(.+)$",
        "identity",
    ),
    (
        r"^(?:而)?(?:是|为)\s*(?:一块|一个|一款|一种|某种)?\s*(.+)$",
        "identity",
    ),
    (
        r"^(?:(?:这|它|该|本|此)?(?:块|个|款)?(?:电路板|板子|板|pcb)?|整板|整块板|"
        r"这块板|板子|板)?\s*(?:主要)?(?:用于|用来|用作|用来做|用于做)\s*(.+)$",
        "purpose",
    ),
    (
        r"^(?:this|it|the\s+board)\s+(?:is|should\s+be)\s+(?:an?\s+)?(.+)$",
        "identity",
    ),
    (
        r"^(?:the\s+)?(?:main\s+function|purpose)\s+(?:is|:)\s*(.+)$",
        "identity",
    ),
]
_LABEL_PATTERNS = [(re.compile(p, re.IGNORECASE), group) for p, group in _LABEL_PATTERNS]

_PURPOSE_WRAPPER_RE = re.compile(
    r"^(?:主要)?(?:用于|用来|用作)(.+?)(?:的)?(?:板子|板|电路板|pcb)?$", re.IGNORECASE
)


def _strip_punct(text: str) -> str:
    return text.strip().strip(" \t\r\n,，;；。.!！?？~～:：\"'“”‘’「」『』")


def _strip_lead_fillers(text: str) -> str:
    current = text.strip()
    while True:
        match = _LEAD_FILLER_RE.match(current)
        if not match or not match.group(0):
            return current
        current = current[match.end():].lstrip()


def _clean_label(raw: str):
    text = _strip_punct(raw)
    text = re.sub(r"^(?:一块|一个|一款|一种|某种|某个|的)\s*", "", text)
    text = re.sub(r"[啊呀呢吧哦嘛啦]+$", "", text).strip()
    text = text.strip("\"'“”‘’「」『』").strip()
    match = _PURPOSE_WRAPPER_RE.match(text)
    if match and match.group(1).strip():
        text = match.group(1).strip()
    text = text.strip()
    if not text or not re.search(r"[\w\u4e00-\u9fff]", text):
        return None
    return text


def _designators_in(clause: str):
    return [m.group(1).upper() for m in _DESIGNATOR_RE.finditer(clause)]


def _has_exclusion_cue(clause: str) -> bool:
    if _NOT_ONLY_RE.search(clause):
        return False
    return bool(_EXCLUDE_CUE_RE.search(clause))


def _has_inclusion_cue(clause: str) -> bool:
    # Remove exclusion phrases first so "U7 不负责主功能" is not also counted
    # as an inclusion cue via the "负责主功能" substring.
    remainder = clause
    if not _NOT_ONLY_RE.search(clause):
        remainder = _EXCLUDE_CUE_RE.sub(" ", clause)
    return bool(_INCLUDE_CUE_RE.search(remainder))


def _match_label_patterns(clause: str):
    """Return (label, group) candidates matched by positive label patterns."""
    match_text = _strip_lead_fillers(clause)
    found = []
    for pattern, group in _LABEL_PATTERNS:
        match = pattern.match(match_text)
        if not match:
            continue
        label = _clean_label(match.group(1))
        if label:
            found.append((label, group))
    return found


def parse_main_function_text(text: str, known_designators=None) -> dict:
    """Parse a natural-language main-function correction.

    Returns a JSON-serializable dict with ``ok``, extracted fields, per-clause
    roles, unparsed clauses, warnings and (when ``ok`` is false) errors.
    Unknown designators, conflicting roles, missing or ambiguous main-function
    statements are reported as errors instead of being guessed.
    """
    if not isinstance(text, str):
        raise ValueError("更正原话必须是字符串")
    quote = text.strip()
    result = {
        "ok": False,
        "text": quote,
        "main_function": None,
        "devices": [],
        "excluded_devices": [],
        "note": None,
        "clauses": [],
        "unparsed_clauses": [],
        "warnings": [],
        "errors": [],
    }
    if not quote:
        result["errors"].append("更正原话不能为空：请给出用户对整板主功能的原话")
        return result

    canonical = {}
    for designator in known_designators or ():
        item = str(designator).strip()
        if item:
            canonical.setdefault(item.upper(), item)

    raw_clauses = [part.strip() for part in _CLAUSE_SPLIT_RE.split(quote) if part.strip()]
    included = []
    excluded = []
    unknown = []
    note_clauses = []
    clauses = []
    unparsed = []
    label_candidates = []  # (label, rank, clause_text)

    def add_device(target, raw_token, clause_text):
        if canonical:
            canonical_token = canonical.get(raw_token)
            if canonical_token is None:
                unknown.append({"designator": raw_token, "clause": clause_text})
                return
        else:
            canonical_token = raw_token
        if canonical_token not in target:
            target.append(canonical_token)

    for clause_text in raw_clauses:
        tokens = _designators_in(clause_text)
        has_inc = _has_inclusion_cue(clause_text)
        has_exc = _has_exclusion_cue(clause_text)
        record = {"text": clause_text, "role": None, "devices": []}

        if tokens and has_inc and has_exc:
            result["errors"].append(
                f"分句同时包含主功能器件与排除表述，无法判断各位号属于哪一类：{clause_text}"
                "（请用逗号分开两类说明）"
            )
            record["role"] = "ambiguous"
            clauses.append(record)
            continue

        if tokens and has_inc:
            for raw_token in tokens:
                add_device(included, raw_token, clause_text)
            record["role"] = "include_devices"
            record["devices"] = list(dict.fromkeys(tokens))
            clauses.append(record)
            continue

        if has_exc and not tokens and _NEGATION_RE.search(clause_text):
            # Device-less negation such as "不代表整板主功能" is a caveat only.
            note_clauses.append(clause_text)
            record["role"] = "negation"
            clauses.append(record)
            continue

        if has_exc and tokens:
            for raw_token in tokens:
                add_device(excluded, raw_token, clause_text)
            note_clauses.append(clause_text)
            record["role"] = "exclude_devices"
            record["devices"] = list(dict.fromkeys(tokens))
            clauses.append(record)
            continue

        # No device-role cue: try to read the clause as a main-function statement.
        consumed = False
        # Contrast: "不是 A 而是 B" -> B is the positive label, A is caveat.
        if "而是" in clause_text:
            before, after = clause_text.split("而是", 1)
            if _NEGATION_RE.search(before):
                before_clean = _strip_punct(before)
                if before_clean:
                    note_clauses.append(before_clean)
            for label, group in _match_label_patterns(after):
                label_candidates.append((label, group, clause_text))
                consumed = True
            if not consumed:
                label = _clean_label(after)
                if label:
                    label_candidates.append((label, "identity", clause_text))
                    consumed = True
            if consumed:
                record["role"] = "main_function"
                record["label"] = label_candidates[-1][0]
                clauses.append(record)
                continue

        # "A 而不是 B" / "A 而非 B" -> A is the label, the remainder is caveat.
        tail_note = None
        head = clause_text
        for connector in ("而不是", "而非"):
            position = head.find(connector)
            if position > 0:
                tail_note = head[position:]
                head = head[:position]
                break

        if not _NEGATION_RE.search(head):
            matches = _match_label_patterns(head)
            if matches:
                for label, group in matches:
                    label_candidates.append((label, group, clause_text))
                label, _group = matches[0]
                record["role"] = "main_function"
                record["label"] = label
                if tail_note:
                    note_clauses.append(tail_note)
                clauses.append(record)
                continue

        if tail_note is None and not tokens and (
            _NEGATION_RE.search(clause_text) or has_exc or has_inc
        ):
            # A pure negation / device-less caveat (e.g. "不是通用核心板",
            # "仅负责供电", "主功能器件是核心芯片") is not a positive label.
            note_clauses.append(clause_text)
            record["role"] = "negation"
            clauses.append(record)
            continue

        # Nothing matched: keep the clause visible instead of guessing.
        record["role"] = "unparsed"
        clauses.append(record)
        unparsed.append(clause_text)

    if unknown:
        seen = []
        for item in unknown:
            if item["designator"] not in [x["designator"] for x in seen]:
                seen.append(item)
        listed = "、".join(f"{item['designator']}（{item['clause']}）" for item in seen)
        result["errors"].append(
            f"原话提到不在功能假设器件清单中的位号：{listed}；请核对位号或重新 describe"
        )

    overlap = [d for d in included if d in excluded]
    if overlap:
        result["errors"].append(
            "位号同时被说成主功能器件和不承担主功能/仅负责供电："
            + "、".join(overlap)
            + "；请只保留一种说法"
        )

    if label_candidates:
        identity = []
        for label, group, _ in label_candidates:
            if group == "identity" and label not in identity:
                identity.append(label)
        chosen = identity
        if not chosen:
            for label, _group, _ in label_candidates:
                if label not in chosen:
                    chosen.append(label)
        if len(chosen) > 1:
            result["errors"].append(
                "原话解析出多个不同的主功能表述：" + " / ".join(chosen)
                + "；不猜测，请只保留一个明确的主功能表述（如「这是一块X板」）"
            )
        else:
            result["main_function"] = chosen[0]

    if result["main_function"] is None and not any(
        "多个不同的主功能" in error for error in result["errors"]
    ):
        hint = "；未解析分句：" + " / ".join(unparsed) if unparsed else ""
        result["errors"].append(
            "未能从原话解析出整板主功能：请使用明确表述，如「这是一块X板」「主功能是X」"
            f"「用于X」；未生成更正 JSON，不猜测{hint}"
        )

    if unparsed and not any("未解析分句" in error for error in result["errors"]):
        result["warnings"].append("以下分句未解析，不会写入更正 JSON：" + " / ".join(unparsed))

    deduped_note = []
    for item in note_clauses:
        item = _strip_punct(item)
        if item and item not in deduped_note:
            deduped_note.append(item)

    result["clauses"] = clauses
    result["unparsed_clauses"] = unparsed
    result["devices"] = included
    result["excluded_devices"] = excluded
    result["note"] = "；".join(deduped_note) if deduped_note else None
    if not included and result["main_function"]:
        result["warnings"].append("原话未指明主功能器件；value.devices 为空数组")
    result["ok"] = not result["errors"]
    return result


def _top_block_id(bf):
    top_block = None
    for block in bf.get("blocks") or []:
        if block.get("area") == "topology" and block.get("title") == "整板功能":
            top_block = block.get("id")
            break
    if top_block is None and bf.get("blocks"):
        top_block = bf["blocks"][0].get("id")
    return top_block


def build_main_function_correction_doc(bf: dict, text: str) -> dict:
    """Convert a natural-language main-function correction into corrections JSON.

    The returned ``corrections_doc`` is already bound to ``bf`` (revised
    confirmation) and passes the same validation as hand-written corrections.
    Raises ValueError with an actionable message when parsing fails or when the
    revised confirmation has no unresolved whole-board-function question.
    """
    if not isinstance(text, str):
        raise ValueError("更正原话必须是字符串")
    quote = text.strip()
    if not quote:
        raise ValueError("更正原话不能为空：请给出用户对整板主功能的原话")
    validate_hypothesis(bf)
    confirmation = bf.get("confirmation") or {}
    if not bf.get("confirmed") or confirmation.get("status") != "revised":
        raise ValueError(
            "需要已答复且尚未达成一致（status=revised）的 board_function.confirmed.json："
            "当前记录不是 revised 状态，无法应用主功能更正。请先让用户在 confirm 答复中对"
            "整板功能问题回答 corrected（或 no）并保留不一致记录，再提交更正；未生成 JSON。"
        )

    parsed = parse_main_function_text(text, _known_designators(bf))
    if not parsed["ok"]:
        raise ValueError("；".join(parsed["errors"]))

    top_block = _top_block_id(bf)
    questions = {q.get("id"): q for q in bf.get("questions") or []}
    mismatches = []
    for mismatch in confirmation.get("mismatches") or []:
        question = questions.get(mismatch.get("question")) or {}
        if question.get("block") == top_block:
            mismatches.append(mismatch)
    if not mismatches:
        raise ValueError(
            f"本次修订没有整板功能块 {top_block!r} 的不一致项，无法把主功能更正关联到用户答复："
            "请先让用户对整板功能问题回答 corrected（或 no）并重新 confirm；未生成 JSON。"
        )
    mismatch_questions = list(dict.fromkeys(m.get("question") for m in mismatches))
    if len(mismatch_questions) > 1:
        raise ValueError(
            f"整板功能块 {top_block!r} 存在多个不一致问题 {mismatch_questions}，无法确定关联对象；"
            "请分别处理，未生成 JSON"
        )
    question_id = mismatch_questions[0]

    value = {"main_function": parsed["main_function"], "devices": list(parsed["devices"])}
    if parsed.get("note"):
        value["note"] = parsed["note"]
    entry = {
        "question": question_id,
        "block": top_block,
        "kind": "board_main_function",
        "target": {"field": "main_function"},
        "value": value,
        "quote": quote,
        "source": "user",
    }
    doc = {
        "schema_version": "1.0",
        "project": {"digest": (bf.get("project") or {}).get("digest")},
        "board_function": {"confirmation_digest": confirmation.get("digest")},
        "corrections": [entry],
    }
    _validate_correction_doc(bf, doc)
    return {"corrections_doc": doc, "parsed": parsed}
