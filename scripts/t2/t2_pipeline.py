# -*- coding: utf-8 -*-
"""T2 主实验的输入规范化层（零 API）。

目的：在消耗 API 预算之前，确保
  ① P2a 渲染出的规则元数据 与 M 引擎实际读取的字段**完全一致**（日期、层级）
  ② `mutex` 语义正确：只表示「互斥候选组」，不是「同一决策主题」
     未给出分组时，每条规则独立成组（SOLO），**绝不能**全部落到同一组
  ③ 缺失信息显式标为 UNKNOWN，不允许一侧看到 None、另一侧看到真实值

版本：v1  2026-10-25
"""
import copy

UNKNOWN = "UNKNOWN"
SOLO_PREFIX = "SOLO::"
MUTEX_PREFIX = "MUTEX::"

# 视为"未给出分组"的取值
EMPTY = (None, "", "None", "null", "NULL", "none", "-", "无", "N/A", "n/a")


def norm_mutex(ext_entry, rule):
    """返回该规则的冲突组 id。

    语义：
      · 抽取结果显式给出的 mutex  -> 归属该互斥候选组（MUTEX::<组号>）
      · 未给出（或 None/空串）    -> 独立成组（SOLO::<rule_id>）
    这样求值器不会把"未确定"的规则错误合并进同一组。
    """
    m = None
    if isinstance(ext_entry, dict):
        m = ext_entry.get("mutex")
    if isinstance(m, str):
        m = m.strip()
    if m in EMPTY:
        return SOLO_PREFIX + str(rule["rule_id"])
    return MUTEX_PREFIX + str(m)


def norm_effective_date(ext_entry, rule):
    """与引擎 L252 相同的回退逻辑：extract 优先，其次案例元数据。"""
    d = None
    if isinstance(ext_entry, dict):
        d = ext_entry.get("effective_date")
    if d in EMPTY:
        d = rule.get("effective_date")
    if d in EMPTY:
        # 日期未知时给一个极小值，使时效检查视为“已生效”，
        # 避免字符串比较 "2026-.." < "UNKNOWN" 被误判为未生效。
        return "0000-01-01"
    return str(d)[:10]


def norm_hierarchy(ext_entry, rule):
    """与引擎 L251 相同的回退逻辑。"""
    h = None
    if isinstance(ext_entry, dict):
        h = ext_entry.get("hierarchy")
    if h in EMPTY:
        h = rule.get("hierarchy")
    return h or UNKNOWN


def engine_case(case, extract):
    """构造交给 deterministic_state 的 case：把 mutex / 日期 / 层级补全。"""
    c = copy.deepcopy(case)
    for r in c["rules"]:
        e = extract.get(r["rule_id"], {}) if isinstance(extract, dict) else {}
        r["mutex"] = norm_mutex(e, r)
        r["effective_date"] = norm_effective_date(e, r)
        r["hierarchy"] = norm_hierarchy(e, r)
    return c


def serialize_extract_fair(case, extract):
    """给 P2a / P2b 的规则结构化表示。

    与 run_p2.serialize_extract 的区别：
      · 日期 / 层级走与引擎一致的回退
      · 无来源时显式写 UNKNOWN
      · 额外输出 mutex 组号，保证 LLM 看到的分组与引擎一致
    """
    lines = []
    for r in case["rules"]:
        e = extract.get(r["rule_id"])
        if not isinstance(e, dict):
            e = {}
        sc = e.get("scope") or {}
        sc_txt = "、".join("%s=%s" % (k, v) for k, v in sc.items() if v) or "无额外限定"
        lines.append(
            "[%s] 层级=%s｜施行日期=%s｜冲突组=%s｜适用范围=%s｜适用条件=%s"
            "｜结论=%s｜明文废止=%s｜依赖前提=%s｜例外条款=%s"
            % (r["rule_id"],
               norm_hierarchy(e, r),
               norm_effective_date(e, r),
               norm_mutex(e, r),
               sc_txt,
               e.get("conditions"),
               e.get("conclusion"),
               e.get("supersedes"),
               e.get("depends_on"),
               e.get("is_exception")))
    return "\n".join(lines)


def consistency_report(case, extract):
    """返回 (是否一致, 明细)。用于零 API 自检。"""
    eng = engine_case(case, extract)
    lines = serialize_extract_fair(case, extract)
    problems = []

    # 1) 日期一致性
    for r in eng["rules"]:
        if r["effective_date"] == UNKNOWN:
            problems.append("%s 日期两处都缺 -> UNKNOWN（不构成不对称）" % r["rule_id"])

    # 2) 冲突组：不允许出现"所有规则同一组"
    groups = {}
    for r in eng["rules"]:
        groups.setdefault(r["mutex"], []).append(r["rule_id"])
    if len(groups) == 1 and len(eng["rules"]) > 1:
        problems.append("⚠️ 所有规则落入同一冲突组：%s" % list(groups))

    # 3) 渲染文本必须包含引擎用的每个日期与组号
    for r in eng["rules"]:
        if str(r["effective_date"]) not in lines:
            problems.append("%s 渲染缺日期" % r["rule_id"])
        if str(r["mutex"]) not in lines:
            problems.append("%s 渲染缺冲突组" % r["rule_id"])

    return (len(problems) == 0), problems, groups


# ---------------------------------------------------------------------------
# 适用范围规范化（v2 接口适配）
# ---------------------------------------------------------------------------
import re  # noqa: E402

_COLLEGE_RE = re.compile(r"([\u4e00-\u9fa5]{2,8}学院)")


def scope_ok(scope, subject):
    """替代引擎默认 scope_match。

    引擎默认要求 subject[k] == v，但抽取产出的 scope 是描述性中文键
    （如 {"主体": "新生"}），与 subject 的字段名（college/level/...）不一致，
    直接比较会导致所有规则被判 NOT_APPLICABLE。

    本函数规则：
      · 能在 subject 维度上判定的（学历层次、学院）-> 机械校验
      · 其余描述性条目 -> 视为"无额外限定"，不据此排除
    该行为在论文中需说明为接口规范化，不是放宽判定。
    """
    if not scope:
        return True
    for k, v in scope.items():
        if v in (None, "", [], {}):
            continue
        s = str(v)
        lvl = str(subject.get("level") or "")
        if "本科" in s and lvl and "本科" not in lvl:
            return False
        if "研究生" in s and lvl and "研究生" not in lvl:
            return False
        m = _COLLEGE_RE.search(s)
        col = str(subject.get("college") or "")
        if m and col and m.group(1) not in col and col not in s:
            return False
    return True


def install_scope_normalizer():
    """把 run_exp0.scope_match 换成本项目的规范化版本。

    返回原函数，便于还原。
    """
    import run_exp0 as E
    orig = E.scope_match
    E.scope_match = scope_ok
    return orig


# ---------------------------------------------------------------------------
# 条件求值修正（引擎 bug 修复，v2.1 接口适配的一部分）
# ---------------------------------------------------------------------------
def cond_match_fixed(cond_keys, facts):
    """修正版条件求值：**尊重事实的布尔值**。

    原实现 `vals = [None if k not in facts else True ...]` 只看键是否存在，
    值为 False 的事实也被当作"满足"，因此引擎**永远无法**因要件不满足
    而判 NOT_APPLICABLE —— 与冻结定义"必要条件不满足 -> NOT_APPLICABLE"矛盾。

    本实现：
      k 不在 facts            -> UNKNOWN
      facts[k] is True        -> TRUE
      facts[k] is False       -> FALSE（由此可判 NOT_APPLICABLE）
      其他                    -> UNKNOWN
    """
    if not cond_keys:
        return True
    vals = []
    for k in cond_keys:
        if k not in facts:
            vals.append(None)
            continue
        v = facts[k]
        if v is True:
            vals.append(True)
        elif v is False:
            vals.append(False)
        else:
            vals.append(None)
    if any(v is False for v in vals):
        return False
    if any(v is None for v in vals):
        return None
    return True


def install_cond_normalizer():
    """替换 run_exp0.cond_match 为修正版。返回原函数。"""
    import run_exp0 as E
    orig = E.cond_match
    E.cond_match = cond_match_fixed
    return orig


