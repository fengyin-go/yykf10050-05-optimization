"""分句语境关键词命中裁定引擎。

旧词库的做法是“子串见到就计分”：只要条款里出现关键词子串，无论它处在
免责表述还是明确承担表述中，都计入风险分。本引擎把条款先按约定边界切成
分句，再对每一处关键词命中做语境裁定：

* 命中处在免责表述（免、免除、豁免、免责、不承担……）的覆盖范围内 ->
  裁定为“排除”，不参与本次计分；免责效力只覆盖它所在的分句，不能跨越
  下一个约定（转折/标点边界之后的分句独立判断）。
* 命中处在明确承担表述（仍须、应当、必须、承担、负责……）的覆盖范围内 ->
  裁定为“有效”，真正承担的赔偿/担保仍参与判定与计分。
* 没有任何辖制语境的裸命中，按词库裁定版本的“适用范围策略”处理。

每一处裁定都带回原文偏移、所在分句原文、命中上下文和实际依据（规则编号、
词库裁定版本、关键词规则快照），保证同一术语在各分句的判断都能回到原文
和当时的实际依据。
"""
from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------------------
# 分句切分
# ---------------------------------------------------------------------------

# 边界词按“最长优先”排列：转折连词与句读标点都代表一个约定/分句的边界。
# 免责条件的作用范围到边界为止，不跨越到下一个分句。
_BOUNDARY_PATTERN = (
    r"但是|然而|可是|不过|反之|但书|纵然|即使|即便|"
    r"但|却|"
    r"[，,。；;！!？?、\n\r]"
)
BOUNDARY_RE = re.compile(_BOUNDARY_PATTERN)

# 转折类边界（但书）：后一分句通常是对前句一般规则的例外/特别约定。
TURN_BOUNDARIES = {"但是", "然而", "可是", "不过", "反之", "但书", "但", "却", "纵然", "即使", "即便"}
PUNCT_BOUNDARIES = {"，", ",", "。", "；", ";", "！", "!", "？", "?", "、", "\n", "\r"}


def split_clauses(text: str) -> list[dict[str, Any]]:
    """把原文切成分句，返回带全局偏移的分句列表。

    每个分句：``index`` 序号、``text`` 分句原文（去掉首尾空白）、
    ``start``/``end`` 在原文中的全局起止（不含边界词）、
    ``boundary`` 分句之后的边界词、``boundary_start`` 边界词起始偏移、
    ``is_turn`` 后的边界是否为转折但书；
    ``leading_boundary``/``leading_is_turn`` 记录引出本分句的前一边界
    （例如“但”之后的但书分句）。
    """
    segments: list[dict[str, Any]] = []
    cursor = 0
    index = 0
    leading_boundary = ""
    for match in BOUNDARY_RE.finditer(text):
        raw_start, raw_end = cursor, match.start()
        raw = text[raw_start:raw_end]
        lead = len(raw) - len(raw.lstrip())
        trail = len(raw) - len(raw.rstrip())
        seg_start = raw_start + lead
        seg_end = raw_end - trail
        seg_text = text[seg_start:seg_end] if seg_end >= seg_start else ""
        if seg_text:
            boundary = match.group(0)
            segments.append(
                {
                    "index": index,
                    "text": seg_text,
                    "start": seg_start,
                    "end": seg_end,
                    "leading_boundary": leading_boundary,
                    "leading_is_turn": leading_boundary in TURN_BOUNDARIES,
                    "boundary": boundary,
                    "boundary_start": match.start(),
                    "boundary_end": match.end(),
                    "is_turn": boundary in TURN_BOUNDARIES,
                }
            )
            index += 1
            leading_boundary = boundary
        cursor = match.end()
    raw = text[cursor:]
    lead = len(raw) - len(raw.lstrip())
    trail = len(raw) - len(raw.rstrip())
    seg_start = cursor + lead
    seg_end = len(text) - trail
    seg_text = text[seg_start:seg_end] if seg_end >= seg_start else ""
    if seg_text:
        segments.append(
            {
                "index": index,
                "text": seg_text,
                "start": seg_start,
                "end": seg_end,
                "leading_boundary": leading_boundary,
                "leading_is_turn": leading_boundary in TURN_BOUNDARIES,
                "boundary": "",
                "boundary_start": len(text),
                "boundary_end": len(text),
                "is_turn": False,
            }
        )
    return segments


# ---------------------------------------------------------------------------
# 语境词表
# ---------------------------------------------------------------------------

# 免责方向辖制词（长词在前，扫描时先匹配长词）。
EXEMPT_MARKERS: tuple[str, ...] = (
    "免除", "豁免", "免责", "免予", "免于", "免收", "免交",
    "不承担", "不予承担", "不负担", "不负责", "不负有", "不予赔偿",
    "不予", "不给予", "无需", "无须", "不用", "免",
)

# 明确承担方向辖制词。
AFFIRM_MARKERS: tuple[str, ...] = (
    "仍须", "仍应", "仍需", "仍要", "仍然应当", "依然应当", "仍得",
    "应当", "应该", "理应", "必须", "务必", "一定要",
    "承担", "负责", "负担", "给付", "支付", "偿付", "予以", "给予",
    "须", "需", "应",
)

# 对免责词的否定反转：“不得免除 / 不能免 / 不免”等于不允许免责，
# 该命中回到承担方向。
NEGATION_PREFIXES: tuple[str, ...] = ("不得", "不能", "不应", "不可", "不准", "并非", "不")

# 适用范围策略归一化。
POLICY_CONTEXT = "clause_context"      # 分句语境分流（新规则）
POLICY_SUBSTRING = "substring_all"     # 全条款子串命中（旧规则）
POLICY_AFFIRM_ONLY = "affirm_only"     # 仅明确承担表述计分

SCOPE_ALIASES: dict[str, str] = {
    "分句语境裁定": POLICY_CONTEXT,
    "分句语境": POLICY_CONTEXT,
    "语境分流": POLICY_CONTEXT,
    "clause_context": POLICY_CONTEXT,
    "全条款子串命中": POLICY_SUBSTRING,
    "全条款子串": POLICY_SUBSTRING,
    "子串命中": POLICY_SUBSTRING,
    "见到就计分": POLICY_SUBSTRING,
    "substring_all": POLICY_SUBSTRING,
    "仅明确承担": POLICY_AFFIRM_ONLY,
    "仅承担表述": POLICY_AFFIRM_ONLY,
    "affirm_only": POLICY_AFFIRM_ONLY,
}

# 计分等级阈值（按有效命中计入分值合计）。
LEVEL_HIGH = 10
LEVEL_MEDIUM = 5


def normalize_policy(scope: Any, default: str = POLICY_CONTEXT) -> str:
    """把词库里的“适用范围”中文标签/英文键归一为策略键。"""
    if scope is None or str(scope).strip() == "":
        return default
    key = str(scope).strip()
    if key in SCOPE_ALIASES:
        return SCOPE_ALIASES[key]
    lowered = key.casefold()
    for label, policy in SCOPE_ALIASES.items():
        if label.casefold() in lowered:
            return policy
    return default


def level_for_score(score: float) -> str:
    if score >= LEVEL_HIGH:
        return "高风险"
    if score >= LEVEL_MEDIUM:
        return "中风险"
    if score > 0:
        return "低风险"
    return "无风险"


# ---------------------------------------------------------------------------
# 命中扫描与语境裁定
# ---------------------------------------------------------------------------

def _find_all(haystack: str, needle: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    start = 0
    while True:
        pos = haystack.find(needle, start)
        if pos < 0:
            return spans
        spans.append((pos, pos + len(needle)))
        start = pos + max(1, len(needle))


def _scan_markers(segment_text: str) -> list[dict[str, Any]]:
    """扫描分句内的免责/承担辖制词，返回带相对偏移和方向的标记列表。"""
    markers: list[dict[str, Any]] = []
    for phrase in EXEMPT_MARKERS:
        for start, end in _find_all(segment_text, phrase):
            flipped = False
            neg_prefix = ""
            for neg in NEGATION_PREFIXES:
                prefix_start = start - len(neg)
                if prefix_start >= 0 and segment_text[prefix_start:start] == neg:
                    flipped = True
                    neg_prefix = neg
                    break
            markers.append(
                {
                    "phrase": phrase,
                    "direction": "承担" if flipped else "免责",
                    "raw_direction": "免责",
                    "start": start,
                    "end": end,
                    "negated": flipped,
                    "negation": neg_prefix,
                }
            )
    for phrase in AFFIRM_MARKERS:
        for start, end in _find_all(segment_text, phrase):
            markers.append(
                {
                    "phrase": phrase,
                    "direction": "承担",
                    "raw_direction": "承担",
                    "start": start,
                    "end": end,
                    "negated": False,
                    "negation": "",
                }
            )
    markers.sort(key=lambda m: (m["start"], -(m["end"] - m["start"])))
    return markers


def _governing_marker(
    occ_start: int, occ_end: int, markers: list[dict[str, Any]], max_gap: int = 3
) -> dict[str, Any] | None:
    """找覆盖该命中的最近辖制词（辖制词在关键词前或后均可）。"""
    candidates: list[tuple[int, dict[str, Any]]] = []
    for marker in markers:
        if marker["end"] <= occ_start:  # 辖制词在命中之前
            gap = occ_start - marker["end"]
            if gap <= max_gap:
                candidates.append((gap, marker))
        elif marker["start"] >= occ_end:  # 辖制词在命中之后（如“赔偿由乙方承担”）
            gap = marker["start"] - occ_end
            if gap <= max_gap:
                candidates.append((gap, marker))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return candidates[0][1]


def _rule_weight(rule: dict[str, Any]) -> float:
    try:
        return float(rule.get("风险权重", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def _rule_matches(rule: dict[str, Any], text: str) -> list[tuple[int, int, str]]:
    """按规则匹配模式返回 (全局起始, 全局结束, 命中词面) 列表。"""
    keyword = str(rule.get("关键词", "")).strip()
    if not keyword:
        return []
    mode = str(rule.get("匹配模式", "子串") or "子串").strip()
    if mode in ("正则", "regex", "regexp"):
        try:
            return [(m.start(), m.end(), m.group(0)) for m in re.finditer(keyword, text)]
        except re.error:
            return []
    # 子串 / 精确 / 未知模式统一按子串命中处理（精确词在中文合同里等价于该词面）。
    return [(start, end, keyword) for start, end in _find_all(text, keyword)]


def evaluate_text(
    text: str,
    rules: list[dict[str, Any]],
    default_policy: str = POLICY_CONTEXT,
    *,
    version_id: str | None = None,
    publisher: str | None = None,
) -> dict[str, Any]:
    """对一段条款原文执行完整的分句命中裁定。

    返回可直接核对的证据结构：分句、每处命中裁定、有效/排除清单、
    计分汇总、风险等级与依据版本。
    """
    if text is None:
        text = ""
    text = str(text)
    segments = split_clauses(text)
    segment_by_index = {seg["index"]: seg for seg in segments}

    active_rules = [
        rule for rule in rules
        if rule.get("启用", True) is not False and str(rule.get("关键词", "")).strip()
    ]

    rulings: list[dict[str, Any]] = []
    hit_seq = 0
    for rule in active_rules:
        policy = normalize_policy(rule.get("适用范围"), default_policy)
        weight = _rule_weight(rule)
        rule_id = str(rule.get("规则编号") or rule.get("id") or f"KW-{rule.get('关键词')}")
        for start, end, surface in _rule_matches(rule, text):
            hit_seq += 1
            seg = next((s for s in segments if s["start"] <= start < s["end"] or
                        (s["start"] <= start and end <= s["end"])), None)
            if seg is None:
                # 命中落在边界词或空白上（理论上不会），挂到最近的前一分句。
                seg = max(segments, key=lambda s: s["start"]) if segments else {
                    "index": -1, "text": text, "start": 0, "end": len(text),
                    "boundary": "", "is_turn": False,
                }
            seg_text = seg["text"]
            rel_start = start - seg["start"]
            rel_end = end - seg["start"]
            markers = _scan_markers(seg_text)
            governor = _governing_marker(rel_start, rel_end, markers)

            context_phrase = surface
            if governor is not None:
                g_start = governor["start"]
                g_end = governor["end"]
                phrase_lo = min(g_start, rel_start)
                phrase_hi = max(g_end, rel_end)
                context_phrase = seg_text[phrase_lo:phrase_hi]

            verdict = "有效"
            direction = "中性"
            reason = ""
            basis_code = "RULE-CLAUSE-SCOPE-01"

            if policy == POLICY_SUBSTRING:
                verdict = "有效"
                direction = "子串"
                reason = (
                    f"词库对「{rule.get('关键词')}」的适用范围为「全条款子串命中」，"
                    f"见到子串即计分（旧规则）；本分句原文「{seg_text}」中的该命中参与计分。"
                )
                basis_code = "RULE-SUBSTRING-02"
            elif governor is not None and governor["direction"] == "免责":
                verdict = "排除"
                direction = "免责"
                basis_code = "RULE-EXEMPT-SCOPE-03"
                neg_note = f"（免责词前有否定词「{governor['negation']}」，反转按承担处理）" if governor.get("negated") else ""
                reason = (
                    f"命中词「{surface}」处于免责表述「{governor['phrase']}」的覆盖范围内"
                    f"{neg_note}，所在分句为「{seg_text}」；免责条件只影响它实际覆盖的文字，"
                    f"效力止于本分句边界（{('边界词「' + seg['boundary'] + '」') if seg.get('boundary') else '句末'}），"
                    f"不跨越下一个约定，故该命中裁定排除、不计分。"
                )
            elif governor is not None and governor["direction"] == "承担":
                verdict = "有效"
                direction = "承担"
                basis_code = "RULE-AFFIRM-SCOPE-04"
                turn_note = "；本分句由转折但书引出，属对前句一般免责的特别例外" if seg.get("leading_is_turn") else ""
                reason = (
                    f"命中词「{surface}」处于明确承担表述「{governor['phrase']}」的辖制范围内，"
                    f"所在分句为「{seg_text}」，表明当事人明确承担该项给付/担保，"
                    f"真正承担的赔偿仍参与判定与计分{turn_note}。"
                )
            elif policy == POLICY_AFFIRM_ONLY:
                verdict = "排除"
                direction = "中性"
                basis_code = "RULE-AFFIRM-ONLY-05"
                reason = (
                    f"词库对「{rule.get('关键词')}」的适用范围限定为「仅明确承担」；"
                    f"本分句「{seg_text}」中的「{surface}」没有承担类辖制词，裁定排除、不计分。"
                )
            else:
                verdict = "有效"
                direction = "中性"
                basis_code = "RULE-NEUTRAL-HIT-06"
                reason = (
                    f"命中词「{surface}」在分句「{seg_text}」中未受免责表述覆盖，"
                    f"按分句语境策略作为风险命中有效，参与计分。"
                )

            counted = verdict == "有效"
            rulings.append(
                {
                    "裁定编号": f"HIT-{hit_seq:03d}",
                    "关键词": str(rule.get("关键词")),
                    "规则编号": rule_id,
                    "所属类别": str(rule.get("所属类别", "") or ""),
                    "风险权重": weight,
                    "匹配模式": str(rule.get("匹配模式", "子串") or "子串"),
                    "hit_id": f"{rule_id}@{start}",
                    "原文命中": surface,
                    "命中上下文": context_phrase,
                    "起始偏移": start,
                    "结束偏移": end,
                    "分句序号": seg["index"],
                    "分句原文": seg_text,
                    "分句起始": seg["start"],
                    "分句结束": seg["end"],
                    "边界词": seg.get("boundary", ""),
                    "前导边界词": seg.get("leading_boundary", ""),
                    "是否转折分句": bool(seg.get("leading_is_turn") or seg.get("is_turn")),
                    "语境方向": direction,
                    "辖制词": governor["phrase"] if governor else "",
                    "有效性": verdict,
                    "是否计分": counted,
                    "计入分值": weight if counted else 0.0,
                    "裁定理由": reason,
                    "实际依据": {
                        "规则编号": basis_code,
                        "规则说明": _BASIS_DESCRIPTIONS.get(basis_code, ""),
                        "词库裁定版本": version_id,
                        "发布人": publisher,
                        "适用范围策略": policy,
                        "关键词规则快照": {
                            key: rule.get(key)
                            for key in (
                                "规则编号", "关键词", "风险权重", "匹配模式",
                                "所属类别", "适用范围", "启用", "负责人", "附注",
                            )
                            if key in rule
                        },
                    },
                }
            )

    valid_hits = [hit for hit in rulings if hit["是否计分"]]
    excluded_hits = [hit for hit in rulings if not hit["是否计分"]]
    total_score = round(sum(hit["计入分值"] for hit in valid_hits), 2)
    score_by_keyword: dict[str, dict[str, Any]] = {}
    for hit in valid_hits:
        bucket = score_by_keyword.setdefault(
            hit["关键词"],
            {"关键词": hit["关键词"], "规则编号": hit["规则编号"], "有效命中数": 0, "计分分值": 0.0},
        )
        bucket["有效命中数"] += 1
        bucket["计分分值"] = round(bucket["计分分值"] + hit["计入分值"], 2)

    level = level_for_score(total_score)
    governed = sum(1 for hit in rulings if hit["语境方向"] in ("免责", "承担"))
    confidence = 0.95 if rulings and governed == len(rulings) else (0.8 if rulings else 0.6)

    categories = [hit["所属类别"] for hit in valid_hits if hit["所属类别"]]
    if not categories:
        if excluded_hits:
            clause_category = "免责条款"
        else:
            clause_category = "未命中风险关键词"
    else:
        clause_category = categories[0] if len(set(categories)) == 1 else "担保赔偿条款"

    summary = (
        f"共 {len(rulings)} 处关键词命中：有效 {len(valid_hits)} 处、排除 {len(excluded_hits)} 处；"
        f"参与计分的词为 {('、'.join(sorted({h['关键词'] for h in valid_hits})) or '无')}，"
        f"合计 {total_score:g} 分，裁定风险等级「{level}」。"
    )

    return {
        "原文": text,
        "分句": segments,
        "词库裁定版本": version_id,
        "适用范围策略": default_policy,
        "命中裁定": rulings,
        "有效命中": [_public_hit(hit) for hit in valid_hits],
        "排除命中": [_public_hit(hit) for hit in excluded_hits],
        "计分词": list(score_by_keyword.values()),
        "命中总数": len(rulings),
        "有效数": len(valid_hits),
        "排除数": len(excluded_hits),
        "总分": total_score,
        "风险等级": level,
        "置信度": confidence,
        "条款分类建议": clause_category,
        "裁定摘要": summary,
    }


def _public_hit(hit: dict[str, Any]) -> dict[str, Any]:
    """清单/回执里使用的精简命中视图（保留回到原文与依据所需的全部字段）。"""
    return dict(hit)


_BASIS_DESCRIPTIONS = {
    "RULE-CLAUSE-SCOPE-01": "分句语境命中规则：先切分句再裁定，免责效力不跨约定。",
    "RULE-SUBSTRING-02": "词库适用范围为全条款子串命中：子串出现即计分（旧规则，仅在该范围下使用）。",
    "RULE-EXEMPT-SCOPE-03": "免责辖制规则：免责词覆盖范围内的命中排除，且覆盖限于所在分句。",
    "RULE-AFFIRM-SCOPE-04": "明确承担规则：承担类辖制词下的命中表示实际承担，仍参与判定计分。",
    "RULE-AFFIRM-ONLY-05": "仅明确承担范围：无承担辖制的裸命中排除。",
    "RULE-NEUTRAL-HIT-06": "中性命中规则：未被免责覆盖的关键词子串按有效风险命中计分。",
}
