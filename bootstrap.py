"""Bootstrap: build a first, valid Figure IR from the actual materials.

The rule this module is built around: *always leave a runnable figure behind*.
A pipeline whose first step can produce zero deliverables burns the agent's
request budget on retries, which is exactly what happened to the package this one
replaces.  So bootstrap never emits a group reference it did not define, never
emits an edge to an entity it did not extract, and when it truly cannot parse
anything it says so inside a figure that still renders.

Everything it produces is marked as a draft: the IR carries `uncertainty` rows
and the agent is expected to correct names, relations and compartments against
the material before the figure is considered final.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys

import ir as irmod

# ---------------------------------------------------------------- vocabulary

STOPWORDS = {
    "THE", "AND", "FOR", "WITH", "FROM", "THIS", "THAT", "THESE", "THOSE", "WAS",
    "WERE", "ARE", "HAS", "HAVE", "BUT", "NOT", "ALL", "ANY", "CAN", "MAY", "OUR",
    "ITS", "HIS", "HER", "WHO", "WHY", "HOW", "WHEN", "WHERE", "WHICH", "THAN",
    "THEN", "THUS", "ALSO", "SUCH", "EACH", "BOTH", "INTO", "OVER", "UNDER", "AFTER",
    "BEFORE", "DURING", "BETWEEN", "WITHIN", "WITHOUT", "FIG", "FIGURE", "TABLE",
    "DAY", "DAYS", "HOUR", "MIN", "NOTE", "DATA", "GROUP", "USING", "USED", "SHOW",
    "SHOWS", "SHOWN", "FOUND", "HERE", "MORE", "MOST", "LESS", "HIGH", "LOW",
    "ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "NEW", "OLD", "SAME", "OTHER",
    "RESULTS", "METHODS", "INTRODUCTION", "DISCUSSION", "ABSTRACT", "SUPPLEMENTARY",
}

COMPARTMENTS = [
    ("plasma membrane", "Plasma membrane"),
    ("cell membrane", "Plasma membrane"),
    ("membrane", "Plasma membrane"),
    ("cytoplasm", "Cytoplasm"),
    ("cytosol", "Cytoplasm"),
    ("cytosolic", "Cytoplasm"),
    ("nucleus", "Nucleus"),
    ("nuclear", "Nucleus"),
    ("mitochondri", "Mitochondrion"),
    ("endoplasmic reticulum", "Endoplasmic reticulum"),
    ("golgi", "Golgi apparatus"),
    ("extracellular", "Extracellular space"),
    ("secreted", "Extracellular space"),
    ("lysosom", "Lysosome"),
    ("endosom", "Endosome"),
]

REL_CUES = [
    ("inhibits", ["dephosphorylat", "inhibit", "suppress", "repress", "block", "prevent", "attenuat", "downregulat", "antagoni"]),
    ("activates", ["activat", "promot", "induc", "stimulat", "upregulat", "enhanc", "recruit", "phosphorylat"]),
    ("transports", ["transport", "translocat", "import", "export", "shuttle", "moves to", "traffick", "release"]),
    ("converts", ["convert", "cataly", "metabol", "produces", "generates", "cleaves"]),
    ("binds", ["bind", "interact", "complex with", "associat"]),
    ("precedes", ["followed by", "subsequent", "prior to", "precedes"]),
    ("contains", ["contain", "compris", "consist", "includes"]),
]

# Chinese relation cues.  The same rule applies as for English: an arrow is a
# draft for human confirmation, never a scientific conclusion.  磷酸化 maps to
# activates only as the common shorthand; the agent must confirm each edge.
REL_CUES_ZH = [
    ("inhibits", ["抑制", "阻断", "下调", "拮抗", "失活", "降解", "去磷酸化", "脱磷酸"]),
    ("activates", ["激活", "促进", "诱导", "上调", "增强", "磷酸化", "活化", "刺激", "招募", "募集"]),
    ("transports", ["转运", "运输", "易位", "入核", "出核", "进入细胞核", "穿梭", "释放", "分泌"]),
    ("converts", ["转化", "催化", "代谢", "合成", "产生", "生成", "水解", "切割"]),
    ("binds", ["结合", "相互作用", "形成复合物", "组装"]),
    ("precedes", ["随后", "继而", "先于", "之后发生"]),
    ("contains", ["包含", "包括", "由……组成", "构成"]),
]

# Chinese compartment cues; the same "residence, not destination" rule applies.
COMPARTMENTS_ZH = [
    ("细胞膜", "Plasma membrane"),
    ("质膜", "Plasma membrane"),
    ("细胞质", "Cytoplasm"),
    ("胞质", "Cytoplasm"),
    ("细胞核", "Nucleus"),
    ("核内", "Nucleus"),
    ("线粒体", "Mitochondrion"),
    ("内质网", "Endoplasmic reticulum"),
    ("高尔基体", "Golgi apparatus"),
    ("细胞外", "Extracellular space"),
    ("溶酶体", "Lysosome"),
    ("内体", "Endosome"),
]

# Band headings follow the language of the material: an English "Plasma
# membrane" strip over Chinese node labels reads like a copy-paste error.
COMPARTMENT_LABELS_ZH = {
    "Plasma membrane": "细胞膜",
    "Cytoplasm": "细胞质",
    "Nucleus": "细胞核",
    "Mitochondrion": "线粒体",
    "Endoplasmic reticulum": "内质网",
    "Golgi apparatus": "高尔基体",
    "Extracellular space": "细胞外",
    "Lysosome": "溶酶体",
    "Endosome": "内体",
    "Cytoskeleton": "细胞骨架",
    "Other": "其他",
}
UNASSIGNED_LABEL_ZH = "未注明位置"

# Chinese passive voice: "<target> 被 <agent> <verb>" states agent -> target.
# The verb decides the relation; the order is reversed for the arrow.
PASSIVE_ZH = re.compile(r"([\u4e00-\u9fffA-Za-z0-9\-]{2,14})\s*被\s*([\u4e00-\u9fffA-Za-z0-9\-]{2,14})\s*(激活|抑制|阻断|下调|上调|磷酸化|降解|转运|招募|诱导|促进|切割|活化)")

# A CJK entity is a run of Han characters, optionally ending in Latin/numbers
# (e.g. 蛋白A2).  Leading/trailing particles are trimmed.
CJK_RUN = re.compile(r"[\u4e00-\u9fff]{1,12}[A-Za-z0-9\-]*")
CJK_TRIM_LEAD = ("此外", "同时", "随后", "然后", "并且", "以及", "而", "被", "将", "使", "对", "与", "和", "在", "由", "其", "后", "中", "进入", "迁移", "转运进入", "运输至", "迁移至", "位于", "定位于", "分布于", "富集于")
CJK_TRIM_TAIL = ("的", "了", "则", "时", "中", "内", "外", "上", "下", "后", "前", "来", "去", "会", "能", "可", "等", "并", "且", "蛋白表达", "表达")
CJK_TRIM_TAIL_SINGLE = ("的", "了", "则", "时", "中", "内", "外", "上", "下", "后", "前", "来", "去", "会", "能", "可", "等", "并", "且", "和", "与", "而", "及", "或", "也", "着", "过")
CJK_CLAUSE_SPLIT = re.compile(r"并且|以及|并|且|而")
CJK_TRANSITION_ONLY = re.compile(r"^(随后|然后|接着|继而|进而|同时|从而|此外|另外|于是|则|即|也|这|其|它们|该)*$")
CJK_NEGATION = ("不", "未", "非", "否", "无", "没", "别")
EN_NEGATION_RE = re.compile(r"\b(not|no|never|fails?\s+to|failed\s+to|doesn'?t|isn'?t|aren'?t|cannot|can'?t|without)\b", re.I)

PROPOSED_CUES = ["propos", "hypothes", "suggest", "putative", "may ", "might ", "could ", "controvers", "debate", "unclear", "remains"]
PROPOSED_CUES_ZH = ["推测", "猜想", "假设", "可能", "也许", "尚不清楚", "仍不清楚", "存在争议", "有待"]

ENTITY_RE = re.compile(
    r"(?<![A-Za-z0-9\-])(?:[A-Z]{2,}[A-Z0-9\-]{0,8}|[A-Z][a-z]{1,2}\d{1,3}[a-z]?|[A-Z]{1,2}\d{2,3}|[A-Z])(?![A-Za-z0-9\-])"
)

# For cue-adjacent lookups single letters count as entities (「A激活B」); the
# global token pass above uses the same rule, and the keep-filter drops
# uncued singletons so they do not become noise nodes.
_SIDE_LATIN_RE = ENTITY_RE


def _role_for(sentence, token):
    """Guess a role from the sentence, and only from the sentence.

    Guessing "gene" for a short all-caps token would mislabel RAS, RAF, MEK and
    ERK -- all kinases -- so an unknown entity stays `other` and is listed for
    confirmation instead of being given a confident wrong colour.
    """
    low = sentence.lower()
    if any(w in low for w in ("gene", "mrna", "transcript", "promoter", "allele", "基因", "启动子", "转录")):
        return "gene"
    if any(
        w in low
        for w in ("kinase", "receptor", "protein", "enzyme", "phosphatase", "factor", "channel", "transporter",
                  "激酶", "受体", "蛋白", "酶", "因子", "通道", "转运体")
    ):
        return "protein"
    return "other"


def _is_entity(token: str) -> bool:
    if token.upper() in STOPWORDS:
        return False
    if len(token) < 2 or len(token) > 12:
        return False
    if token.isdigit():
        return False
    return True


def _line_of(text: str, needle: str):
    idx = text.lower().find(needle.lower())
    if idx < 0:
        return None
    return text.count("\n", 0, idx) + 1


def _pdf_text(path):
    """Extract text from a PDF with pdftotext when it is available.

    The evaluation container may or may not ship poppler; when it does not, the
    Agent is expected to extract the text with its own PDF tool and drop it as
    a .txt file (see SKILL.md).  Either way the material is never skipped
    silently: the placeholder node says so.
    """
    import shutil
    import subprocess
    import tempfile

    exe = shutil.which("pdftotext")
    if not exe:
        return None
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as fh:
        tmp = fh.name
    try:
        subprocess.run(
            [exe, "-layout", path, tmp],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
        )
        with open(tmp, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        return text if text.strip() else None
    except (OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _read_text_files(input_dir):
    """Only real prose/tables count as material.

    JSON is metadata (case.json carries prose about exports, not science) and
    including it produced entities such as SVG, PNG and PDF in the first draft.
    The task brief is an instruction ("draw the pathway, export a 300 dpi PNG"),
    not evidence, so it never becomes a source or an entity either.
    PDFs are converted with pdftotext when available; the converted text is
    kept in memory only.
    """
    docs = []
    skip = {"task.md", "task.txt", "readme.md", "instruction.md", "prompt.md"}
    for name in sorted(os.listdir(input_dir)):
        path = os.path.join(input_dir, name)
        if not os.path.isfile(path):
            continue
        if name.lower() in skip:
            continue
        if name.lower().endswith((".txt", ".md", ".csv", ".tsv")):
            try:
                with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
                    docs.append({"path": path, "name": name, "text": fh.read()})
            except OSError:
                continue
        elif name.lower().endswith(".pdf"):
            text = _pdf_text(path)
            if text:
                docs.append({"path": path, "name": name, "text": text, "pdf": True})
    return docs


def _split_sentences(text):
    """Yield (line_number, sentence) keeping the line the sentence starts on.

    Latin prose splits on `.!?`; Chinese prose splits on both ASCII and
    full-width sentence punctuation plus clause commas, because 「A激活B，B抑制C」
    contains two independently checkable relations in one line.
    """
    out = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        stripped = re.sub(r"^L\d+\s+", "", stripped)
        for piece in re.split(r"(?<=[.!?])\s+", stripped):
            if not piece.strip():
                continue
            if re.search(r"[\u4e00-\u9fff]", piece):
                for clause in re.split(r"(?<=[。！？；，、])", piece):
                    if clause.strip():
                        out.append((lineno, clause.strip()))
            else:
                out.append((lineno, piece.strip()))
    return out


def _is_meta_line(sentence):
    low = sentence.lower()
    if low.startswith("_notice") or "not a formal" in low:
        return True
    if "synthetic" in low and ("example" in low or "illustration" in low):
        return True
    return False


def _compartment_of(sentence):
    """Which compartment the sentence puts an entity IN, and where the cue is.

    "ERK translocates into the nucleus" is a destination, not a residence, and
    "DUSP6 is a cytoplasmic phosphatase that inhibits ERK" says nothing about
    where ERK sits.  Only the text before the cue can claim a residence, so the
    caller assigns the compartment to that part of the sentence alone.  The
    same rule holds for Chinese (「ERK 进入细胞核」是目的地，不是定位).
    """
    low = sentence.lower()
    for key, label in list(COMPARTMENTS) + list(COMPARTMENTS_ZH):
        pos = low.find(key)
        if pos < 0:
            continue
        window = low[max(0, pos - 14):pos]
        if re.search(r"(into|to|from|out of|inside|within)\s+(the\s+)?$", window):
            continue
        if re.search(r"(进入|入|到|至|向|转运至|迁移至|运输至|转运到)$", window):
            continue
        return label, pos
    return None, None


# Chinese function words, relation verbs and lab jargon that must never become
# entities, even when they sit next to a relation cue.
CJK_STOP_TERMS = {
    "研究", "发现", "表明", "显示", "结果", "证明", "提示", "说明", "作用", "介导",
    "通过", "参与", "导致", "引起", "影响", "相关", "表达", "水平", "显著", "明显",
    "增加", "降低", "上升", "下降", "检测", "观察", "实验", "细胞", "组织", "模型",
    "小鼠", "样本", "时间", "小时", "分钟", "对照", "处理", "加入", "使用", "进行",
    "发生", "存在", "含有", "位于", "分布", "定位", "富集", "认为", "重要", "不同",
    "相同", "比较", "分析", "分别", "其中", "从而", "因此", "可能", "没有", "并非",
    "可以", "能够", "需要", "具有", "作为", "发挥", "以及", "并且", "同时", "随后",
    "此外", "然后", "接着", "随后",
    "激活", "抑制", "磷酸化", "结合", "转运", "降解", "上调", "下调", "阻断", "促进",
    "诱导", "增强", "招募", "募集", "催化", "切割", "水解", "合成", "释放", "分泌",
    "易位", "入核", "活化", "失活", "拮抗", "刺激", "穿梭", "运输", "转化", "代谢",
    "产生", "生成", "组成", "包含", "包括", "构成", "去磷酸化", "脱磷酸",
    "蛋白", "受体", "激酶", "基因", "酶", "因子", "通道", "复合物", "表达水平",
}

_CJK_TRIM_LEAD_SINGLE = ("在", "与", "和", "由", "被", "将", "对", "使", "其", "后", "中", "经", "从", "当", "而", "且", "及", "或", "了", "着", "过")


def _clean_cjk_run(tok):
    tok = re.sub(r"[，。；：、！？,.!?;:（）()\[\]【】\s]+$", "", tok)
    changed = True
    while changed and len(tok) > 2:
        changed = False
        for t in CJK_TRIM_LEAD:
            if tok.startswith(t) and len(tok) > len(t) + 1:
                tok = tok[len(t):]
                changed = True
                break
        if changed:
            continue
        if tok[0] in _CJK_TRIM_LEAD_SINGLE and len(tok) > 3:
            tok = tok[1:]
            changed = True
            continue
        if tok[-1] in CJK_TRIM_TAIL_SINGLE and len(tok) > 3:
            tok = tok[:-1]
            changed = True
    return tok


def _side_actor(fragment, last=True):
    """Best single entity candidate from one side of a Chinese relation cue.

    Prefers the token adjacent to the cue: a trailing Latin token on the left
    ("RAS ") or a leading "Latin 中文词" pair on the right (" RAF 激酶").  Falls
    back to the last/first clean CJK run.
    """
    latin = [m.group(0) for m in _SIDE_LATIN_RE.finditer(fragment)]
    if last and latin and fragment.rstrip().endswith(latin[-1]):
        return latin[-1]
    if last and latin and re.search(rf"{re.escape(latin[0])}\s*(?:在|于|位于|进入|转入|转入到)[^，。；]*$", fragment):
        # 「ERK在细胞核内促进基因转录」: the subject is ERK; 在细胞核内 is a
        # location phrase, so the trailing CJK run must not steal the role.
        return latin[0]
    if not last and latin and fragment.rstrip().endswith(latin[-1]) and not fragment.lstrip().startswith(latin[0]):
        # 「细胞膜上的EGFR」 as an object: the entity is the Latin token at the
        # end, not the location noun in front of it.
        return latin[-1]
    if not last and latin and re.match(rf"^\s*{re.escape(latin[0])}", fragment):
        tail = fragment[fragment.find(latin[0]) + len(latin[0]):]
        m = re.match(r"^\s*([\u4e00-\u9fff]{1,12})", tail)
        if m and not m.group(1).startswith(("，", "。", "；", "、", "：", ",")):
            # 「ERK的活性」 is ERK, not a compound entity named ERK的活性.
            if m.group(1).startswith(("的", "了", "则", "时", "等", "会", "能", "可", "中", "内", "表达")):
                return latin[0]
            return f"{latin[0]}{' ' if tail.startswith(' ') else ''}{m.group(1)}"
        return latin[0]
    runs = _cjk_runs(fragment)
    if not runs:
        return latin[-1] if last and latin else (latin[0] if latin else None)
    return runs[-1] if last else runs[0]


def _cjk_runs(fragment):
    out = []
    for m in CJK_RUN.finditer(fragment):
        tok = _clean_cjk_run(m.group(0))
        if 2 <= len(tok) <= 16 and tok not in CJK_STOP_TERMS and tok not in out:
            out.append(tok)
    return out


def _mostly_zh(docs):
    """True when the material reads as Chinese prose (gene names aside)."""
    text = " ".join(d.get("text") or "" for d in docs)
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    latin = sum(1 for ch in text if ch.isascii() and ch.isalpha())
    return cjk >= 12 and cjk >= latin * 0.45


def extract_schematic(docs):
    """Two passes: count, then keep only entities the material actually supports.

    Latin entities survive when they recur or take part in a stated relation.
    Chinese entities are extracted around Chinese relation cues (「A激活B」,
    「B被A抑制」), with the actor and target taken from the text adjacent to the
    cue.  Every arrow remains a draft for human confirmation.
    """
    rows = []
    counts = {}
    cued = set()
    for doc in docs:
        src_id = os.path.splitext(doc["name"])[0].lower() or "src"
        for lineno, sentence in _split_sentences(doc["text"]):
            if _is_meta_line(sentence):
                continue
            found = []
            for match in ENTITY_RE.finditer(sentence):
                token = match.group(0)
                if _is_entity(token) and token not in found:
                    found.append(token)
            rel, cue = _relation_in(sentence.lower())
            rel_pos = sentence.lower().find(cue) if rel else -1
            rows.append({"src": src_id, "line": lineno, "text": sentence, "tokens": found, "rel": rel, "cue": cue, "rel_pos": rel_pos})
            for token in found:
                counts[token] = counts.get(token, 0) + 1
                if rel and len(found) >= 2:
                    cued.add(token)

    keep = {token for token, count in counts.items() if count >= 2 or token in cued}

    nodes, node_index, edges, groups, uncertainty = [], {}, [], {}, []
    seen_pairs = set()
    zh_counter = 0
    carry = {}  # source id -> chain state {"subject", "prev", "continued"}

    def _same_entity(candidate, existing):
        """True when `candidate` is the same entity as `existing`.

        「RAS蛋白」 and 「RAS」 are one entity, but 「EGFR 受体」 and 「EGF」
        are not: a prefix only merges when what follows is a space or a CJK
        character, never another Latin letter or digit.
        """
        if candidate == existing:
            return True
        for shorter, longer in ((candidate, existing), (existing, candidate)):
            if longer.startswith(shorter):
                rest = longer[len(shorter):]
                if rest and (rest[0].isspace() or "\u4e00" <= rest[0] <= "\u9fff"):
                    return True
            if longer.endswith(shorter):
                rest = longer[: -len(shorter)]
                if rest and (rest[-1].isspace() or "\u4e00" <= rest[-1] <= "\u9fff"):
                    return True
        return False

    def register(label, row):
        """Register a node under `label`; reuse a node for the same entity."""
        nonlocal zh_counter
        if label in node_index:
            return node_index[label]["id"]
        for lab, node in node_index.items():
            if _same_entity(label, lab):
                return node["id"]
        if re.fullmatch(r"[A-Za-z0-9\-]{1,24}", label):
            nid = label
        else:
            zh_counter += 1
            nid = f"ZH{zh_counter}"
        # An ASCII label that collides with a synthetic id (e.g. the text
        # literally says "ZH1") still needs a unique id, otherwise validation
        # rejects the whole figure for a duplicate node id.
        if any(n["id"] == nid for n in nodes):
            zh_counter += 1
            nid = f"ZH{zh_counter}"
        node = {
            "id": nid,
            "label": label,
            "role": _role_for(row["text"], label),
            "source": row["src"],
            "locator": f"L{row['line']}",
        }
        node_index[label] = node
        nodes.append(node)
        return nid

    def add_edge(a, b, rel, row, ev_zh=False):
        if not a or not b or a == b:
            return
        # One pair, one arrow: "EGF与EGFR结合" then "EGF激活EGFR" is a binding
        # that activates, not two parallel arrows saying the same thing.  A
        # specific relation upgrades a bare "binds"; a bare "binds" never
        # duplicates an already-specific edge.
        for existing in edges:
            if existing["from"] == a and existing["to"] == b:
                if existing["rel"] == "binds" and rel != "binds":
                    existing["rel"] = rel
                    return
                if rel == "binds":
                    return
        key = (a, b, rel)
        if key in seen_pairs:
            return
        seen_pairs.add(key)
        proposed = any(c in row["text"].lower() for c in PROPOSED_CUES) or (
            ev_zh and any(c in row["text"] for c in PROPOSED_CUES_ZH)
        )
        edges.append(
            {
                "id": f"e{len(edges) + 1}",
                "from": a,
                "to": b,
                "rel": rel,
                "direction": "forward",
                "evidence": "proposed" if proposed else "established",
                "source": row["src"],
                "locator": f"L{row['line']}",
                "label": None,
            }
        )

    def claim_group(label, row, comp, comp_pos):
        if not comp:
            return
        pos = row["text"].find(label)
        if 0 <= pos < (comp_pos if comp_pos is not None else -1):
            groups.setdefault(comp, []).append(node_index.get(label, {}).get("id"))

    for row in rows:
        tokens = [t for t in row["tokens"] if t in keep]
        comp, comp_pos = _compartment_of(row["text"])
        for token in tokens:
            # A residence claim only covers what the sentence names before the
            # compartment cue; anything after it is the object of the relation.
            claims_residence = bool(comp) and row["text"].find(token) >= 0 and row["text"].find(token) < (comp_pos if comp_pos is not None else -1)
            if token not in node_index:
                register(token, row)
                if claims_residence:
                    groups.setdefault(comp, []).append(token)
            elif claims_residence and token not in groups.get(comp, []) and not any(token in v for v in groups.values()):
                groups.setdefault(comp, []).append(token)

        # Chinese relations: process one clause at a time.  A clause without
        # its own actor reuses the chain subject of the previous clause
        # (「A激活B，并促进C」 → A→B and A→C; 「A激活B。随后抑制C。」 → A→C),
        # and a negated verb becomes an uncertainty note instead of an arrow.
        zh_cues = _relation_cues_zh(row["text"])
        if zh_cues:
            state = carry.setdefault(row["src"], {"subject": None, "prev": None, "continued": False})
            subs = _zh_subclauses(row["text"])
            for sub_idx, sub in enumerate(subs):
                for rel_zh, cue_zh, pos_zh in _relation_cues_zh(sub):
                    left = sub[:pos_zh]
                    right = sub[pos_zh + len(cue_zh):]
                    if _negated_before(left, len(left), zh=True):
                        uncertainty.append(
                            {
                                "item": f"{left.strip() or '?'} 「{cue_zh}」",
                                "status": "human_confirm",
                                "reason": f"line {row['line']} negates 「{cue_zh}」 ({left.strip()[-12:]!r}); no arrow was drawn for a negated statement",
                            }
                        )
                        continue
                    actor = _side_actor(left, last=True)
                    explicit = actor is not None
                    left_clean = left.strip()
                    if rel_zh == "binds" and not right.strip().strip("。，；：、．.!?;:,"):
                        # 「E与R结合」 states the relation after both partners, so
                        # the object lives on the left side of 与/和.
                        pair = re.match(r"^(.*?)(?:与|和|同)([^与和同]+)$", left_clean)
                        if pair:
                            left, right = pair.group(1), pair.group(2)
                            actor = _side_actor(left, last=True)
                            explicit = actor is not None
                            left_clean = left.strip()
                    if not explicit:
                        # Reuse the chain subject only when the clause is a
                        # continuation: transition words (「随后抑制C」), an
                        # empty actor after a clause-ending comma (「，激活B」),
                        # or a later sub-clause of the same sentence (「并促进C」).
                        if left_clean and CJK_TRANSITION_ONLY.fullmatch(left_clean):
                            actor = state["subject"]
                        elif not left_clean and (state["continued"] or sub_idx > 0):
                            actor = state["subject"]
                    target = _side_actor(right, last=False)
                    if rel_zh == "precedes" and (not actor or not target or _relation_in_zh(target)[0]):
                        # 「随后抑制C」is a sequencing word, not a precedes edge;
                        # the real arrow comes from the verb 抑制 below.
                        continue
                    if actor and target:
                        aid = register(actor, row)
                        tid = register(target, row)
                        add_edge(aid, tid, rel_zh, row, ev_zh=True)
                        claim_group(actor, row, comp, comp_pos)
                        claim_group(target, row, comp, comp_pos)
                        if explicit:
                            state["subject"] = actor  # labels, not ids: ids can be synthetic
                        state["prev"] = target
                    elif target and not actor and not explicit:
                        uncertainty.append(
                            {
                                "item": f"? 「{cue_zh}」 {target}",
                                "status": "human_confirm",
                                "reason": f"line {row['line']} states 「{cue_zh}」 with no stated subject; no arrow was drawn",
                            }
                        )
                    elif actor and target is None and right.strip() and not PASSIVE_ZH.search(row["text"]):
                        uncertainty.append(
                            {
                                "item": f"{actor} -> ?",
                                "status": "human_confirm",
                                "reason": f"line {row['line']} states 「{cue_zh}」 after {actor!r} but the target text {right.strip()[:20]!r} gave no entity",
                            }
                        )
            state["continued"] = row["text"].rstrip().endswith(("，", "、", ",", ";", "；"))
            continue

        if len(tokens) < 2:
            continue
        if not row["rel"]:
            uncertainty.append(
                {
                    "item": f"{tokens[0]} / {tokens[-1]}",
                    "status": "human_confirm",
                    "reason": f"line {row['line']} names both entities but states no relation verb; no arrow was drawn",
                }
            )
            continue
        if _negated_before(row["text"], row["rel_pos"], zh=False):
            uncertainty.append(
                {
                    "item": f"{' '.join(tokens[:2])} 「{row['cue']}」",
                    "status": "human_confirm",
                    "reason": f"line {row['line']} negates the relation verb {row['cue']!r}; no arrow was drawn for a negated statement",
                }
            )
            continue
        ordered = _occurrence_order(row["text"], tokens)
        for a, b in zip(ordered, ordered[1:]):
            if a == b:
                continue
            add_edge(a, b, row["rel"], row)

    # Passive voice: "B is inhibited by A" / 「B 被 A 抑制」 both state A -> B.
    for row in rows:
        m = re.search(
            r"\b([A-Za-z0-9\-]{2,12})\s+(?:is|are|was|were)\s+(\w+ed)\s+by\s+([A-Za-z0-9\-]{2,12})\b",
            row["text"],
        )
        if m:
            target, verb, agent = m.group(1), m.group(2).lower(), m.group(3)
            if target not in node_index or agent not in node_index:
                continue
            rel, _cue = _relation_in(verb)
            if rel:
                add_edge(node_index[agent]["id"], node_index[target]["id"], rel, row)
            continue
        m = PASSIVE_ZH.search(row["text"])
        if not m:
            continue
        target, agent, verb = m.group(1), m.group(2), m.group(3)
        rel, _cue, _pos = _relation_in_zh(verb)
        if not rel:
            continue
        aid = register(agent, row)
        tid = register(target, row)
        add_edge(aid, tid, rel, row, ev_zh=True)

    group_list = []
    zh_material = _mostly_zh(docs)
    order = [n["id"] for n in nodes]
    for idx, (label, members) in enumerate(sorted(groups.items(), key=lambda kv: min(order.index(m) for m in kv[1] if m in order))):
        members = [m for m in dict.fromkeys(members) if m in order]
        if not members:
            continue
        group_list.append(
            {
                "id": f"g{idx + 1}",
                "label": COMPARTMENT_LABELS_ZH.get(label, label) if zh_material else label,
                "parent": None,
                "members": members,
                "locator": next((n["locator"] for n in nodes if n["id"] == members[0]), "L1"),
            }
        )
    return nodes, group_list, edges, uncertainty


def _rank_hint(nodes, members):
    order = [n["id"] for n in nodes]
    return min(order.index(m) for m in members if m in order)


def _relation_in(text):
    best = None
    for rel, cues in list(REL_CUES) + list(REL_CUES_ZH):
        for cue in cues:
            pos = text.find(cue)
            if pos >= 0:
                if best is None or pos < best[1]:
                    best = (rel, pos, cue)
    return (best[0], best[2]) if best else (None, None)


def _relation_in_zh(text):
    best = None
    for rel, cues in REL_CUES_ZH:
        for cue in cues:
            pos = text.find(cue)
            if pos >= 0:
                if best is None or pos < best[1]:
                    best = (rel, pos, cue)
    return (best[0], best[2], best[1]) if best else (None, None, -1)


def _relation_cues_zh(text):
    """Every Chinese relation cue in `text`, position-sorted, overlaps removed.

    One sentence can state several relations (「A激活B并抑制C」); each cue is
    returned once, and a cue that sits inside a longer cue (去磷酸化 vs 磷酸化)
    is dropped in favour of the longer reading.
    """
    found = []
    for rel, cues in REL_CUES_ZH:
        for cue in cues:
            for m in re.finditer(re.escape(cue), text):
                found.append((rel, m.group(0), m.start(), len(m.group(0))))
    found.sort(key=lambda t: (t[2], -t[3]))
    out = []
    covered_until = -1
    last_rel = None
    for rel, cue, pos, span in found:
        if pos < covered_until:
            continue
        if pos == covered_until and rel == last_rel:
            # 「ERK转运进入细胞核」 is one transport, not two: a back-to-back
            # cue of the same relation continues the verb phrase.
            continue
        out.append((rel, cue, pos))
        covered_until = max(covered_until, pos + span)
        last_rel = rel
    return out


def _zh_subclauses(text):
    """Split a Chinese sentence at clause conjunctions for chain processing.

    「ERK转运进入细胞核并促进基因转录」 becomes two clauses so the second one
    can reuse the subject of the first instead of misreading the nucleus as its
    actor.
    """
    parts = [p.strip() for p in CJK_CLAUSE_SPLIT.split(text)]
    return [p for p in parts if p]


def _negated_before(text, pos, zh):
    """True when a negation sits immediately before the relation cue.

    「X并不激活Y」 and "X does not activate Y" must never become a positive
    arrow: the draft states the negation in `uncertainty` instead.
    """
    if pos is None or pos < 0:
        return False
    if zh:
        window = text[max(0, pos - 8):pos]
        return any(n in window for n in CJK_NEGATION)
    window = text[max(0, pos - 14):pos]
    return bool(EN_NEGATION_RE.search(window))


def _occurrence_order(sentence, tokens):
    positions = []
    for tok in tokens:
        idx = sentence.find(tok)
        positions.append((idx if idx >= 0 else 10**6, tok))
    positions.sort()
    ordered = []
    for _idx, tok in positions:
        if tok not in ordered:
            ordered.append(tok)
    return ordered


# ---------------------------------------------------------------- data panel

def _table_looks_like_measurements(table):
    """True when a table has the shape of data: levels x numeric measurements.

    A gene/length lookup sheet is not a chart, but a table with a few repeated
    levels, at least two rows, and a numeric column is exactly what a data panel
    is for.
    """
    header = table.get("header") or []
    rows = [r for r in table.get("rows") or [] if any(c.strip() for c in r)]
    if len(rows) < 2 or len(header) < 2:
        return False
    numeric_cols = 0
    for idx, _col in enumerate(header):
        values = [row[idx] for row in rows if idx < len(row)]
        try:
            [float(v) for v in values if str(v).strip() != ""]
            numeric_cols += 1
        except (TypeError, ValueError):
            continue
    if not numeric_cols:
        return False
    for idx, _col in enumerate(header):
        cells = [row[idx].strip() for row in rows if idx < len(row) and row[idx].strip()]
        if not cells:
            continue
        try:
            [float(c) for c in cells]
            continue
        except (TypeError, ValueError):
            pass
        if len(set(cells)) <= max(12, len(cells) // 2):
            return True
    return False


def _unit_from(label):
    """A column header like "Expression (fold change)" carries its own unit."""
    m = re.search(r"[（(]\s*([^）)]{1,24})\s*[）)]", str(label))
    return m.group(1) if m else ""


def extract_data_panels(input_dir, task_text, prose_present=True):
    """One data block per CSV table.

    A table becomes a panel when the task actually asks for a chart/plot/数据/图表
    -- or when the case supplies only tables and no prose, in which case the
    table *is* the material.  Every returned block keeps the path to its real
    CSV so the renderer reads cells, never numbers the model invented.
    """
    tables = []
    for name in sorted(os.listdir(input_dir)):
        if not name.lower().endswith(".csv"):
            continue
        path = os.path.join(input_dir, name)
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.reader(fh))
        except OSError:
            continue
        if len(rows) < 2:
            continue
        header = [h.strip() for h in rows[0]]
        body = [r for r in rows[1:] if any(c.strip() for c in r)]
        tables.append({"path": path, "name": name, "header": header, "rows": body})

    if not tables:
        return []
    wants_chart = any(
        word in task_text.lower()
        for word in (
            "chart", "plot", "bar", "line", "figure", "graph", "error bar", "data",
            "value", "expression", "measurement", "quantif", "axis",
            "数据", "图表", "表格", "柱状", "折线", "表达", "含量", "数值", "统计",
        )
    ) or not prose_present
    if not wants_chart and _table_looks_like_measurements(tables[0]):
        # A CSV with repeated levels and numeric columns is data even when the
        # task sentence only says "draw the figure": silently dropping it loses
        # half the material.
        wants_chart = True
    if not wants_chart:
        return []

    blocks = []
    for tbl_idx, table in enumerate(tables):
        header = table["header"]
        numeric = {}
        for col in header:
            idx = header.index(col)
            values = []
            for row in table["rows"]:
                cell = row[idx] if idx < len(row) else ""
                try:
                    values.append(float(cell))
                except (TypeError, ValueError):
                    values = []
                    break
            if values and len(values) == len(table["rows"]):
                numeric[col] = values

        x_col = next((c for c in header if c not in numeric), None)
        if x_col is None:
            continue
        error_cols = {c: c for c in numeric if re.search(r"(sd|sem|se|err|std|ci)$", c.strip().lower())}
        series = []
        for col in numeric:
            if col in error_cols:
                continue
            err = None
            for cand in error_cols:
                if cand.lower().startswith(col.lower()) and cand != col:
                    err = cand
                    break
            series.append({"name": col, "column": col, "error_column": err, "source": f"tbl{tbl_idx + 1}"})

        measures = [c for c in numeric if c not in error_cols]
        # A numeric column with a handful of repeated values ("day 3/7/14" with
        # two rows each) is a category axis, not a measurement.
        axis_numeric = [
            c for c in numeric
            if c not in error_cols and len(set(numeric[c])) <= max(2, len(numeric[c]) // 2)
        ]
        measures = [c for c in measures if c not in axis_numeric]
        text_cols = [c for c in header if c not in numeric]
        x_col_out, x_label, series_out = x_col, x_col, series
        y_label = measures[0] if len(measures) == 1 else (", ".join(measures) if measures else header[-1])
        candidates = [(c, list(dict.fromkeys(str(v) for v in numeric[c])), True) for c in axis_numeric]
        for col in text_cols:
            idx = header.index(col)
            cells = [row[idx].strip() for row in table["rows"] if idx < len(row)]
            candidates.append((col, list(dict.fromkeys(c for c in cells if c)), False))
        if len(measures) == 1 and len(candidates) >= 2:
            # Long format ("group, time, mean, sd"): one measurement column, one
            # condition column, one x column.  Pivot the condition into series,
            # otherwise the chart silently plots only the first row per x.
            # The condition is the categorical column (Control/Treatment); the
            # axis is the ordered one (day/dose), which is usually numeric.
            ranked = sorted(candidates, key=lambda g: (len(g[1]), 0 if not g[2] else 1))
            condition = ranked[0]
            axis = sorted(candidates, key=lambda g: (-len(g[1]), 0 if g[2] else 1))[0]
            if condition[0] != axis[0] and 1 < len(condition[1]) <= 8:
                measure = measures[0]
                err = next((c for c in error_cols if c != measure), None)
                pivot = [
                    {
                        "name": level,
                        "column": measure,
                        "error_column": err,
                        "where": {condition[0]: level},
                        "source": f"tbl{tbl_idx + 1}",
                    }
                    for level in condition[1]
                ]
                if pivot:
                    series_out = pivot
                    x_col_out, x_label = axis[0], axis[0]
                    y_label = measure
        if not series_out:
            continue
        blocks.append(
            {
                "csv": table["path"],
                "source": f"tbl{tbl_idx + 1}",
                "x": x_col_out,
                "x_label": x_label,
                "y_label": y_label,
                "y_unit": _unit_from(y_label),
                "chart": "bar",
                "series": series_out,
                "locator_template": f"{table['name']} r{{row}} c:{{column}}",
            }
        )
    return blocks


# ---------------------------------------------------------------- IR build

def build_ir(input_dir, case, task_text, docs):
    sources = []
    for idx, doc in enumerate(docs):
        sources.append(
            {
                "id": os.path.splitext(doc["name"])[0].lower(),
                "kind": "text",
                "path": doc["path"],
                "sha256": irmod.sha256_file(doc["path"]),
                "bytes": os.path.getsize(doc["path"]),
            }
        )

    prose_docs = [d for d in docs if not d["name"].lower().endswith((".csv", ".tsv"))]
    data_blocks = extract_data_panels(input_dir, task_text, prose_present=bool(prose_docs))
    nodes, groups, edges, uncertainty = ([], [], [], [])
    if prose_docs:
        nodes, groups, edges, uncertainty = extract_schematic(prose_docs)
    for block in data_blocks:
        sources.append(
            {
                "id": block["source"],
                "kind": "table",
                "path": block["csv"],
                "sha256": irmod.sha256_file(block["csv"]),
                "bytes": os.path.getsize(block["csv"]),
            }
        )

    case_id = case.get("case_id") or "case-unknown"
    zh_material = _mostly_zh(prose_docs) if prose_docs else False
    fallback_title = "信号通路示意图" if zh_material else "Schematic drafted from the supplied material"
    title = case.get("title") or _title_from(task_text) or fallback_title
    style = {"base_font_pt": 8.0, "min_font_pt": 5.0, "line_width_pt": 0.6, "color_space": "RGB"}
    if zh_material:
        # Keep the band headings in the same language as the node labels.
        style["unassigned_label"] = UNASSIGNED_LABEL_ZH

    ir = {
        "ir_version": irmod.IR_VERSION,
        "case_id": case_id,
        "title": title,
        # Mixed figures (schematic + data) get a taller canvas so each panel
        # keeps its own row at full width instead of sharing a half column.
        "canvas": {"width_mm": 180, "height_mm": 200 if (nodes and data_blocks) else 110, "dpi": 300},
        "style": style,
        "exports": [{"format": "svg"}, {"format": "png", "dpi": 300}, {"format": "pdf"}],
        "sources": [s for s in sources if s.get("path")],
        "uncertainty": uncertainty,
        "provenance": {
            "changes": [
                {
                    "action": "bootstrap",
                    "detail": "IR drafted automatically from the material; every name, relation and compartment still needs confirmation",
                }
            ]
        },
    }

    # An empty parse still has to render: one honest placeholder node.
    if not nodes and not data_blocks:
        node = {"id": "UNPARSED", "label": "material not parsed", "role": "other", "locator": "L1"}
        if ir["sources"]:
            node["source"] = ir["sources"][0]["id"]
        nodes = [node]
        uncertainty = [
            {
                "item": "entity extraction",
                "status": "extraction_failed",
                "reason": "no entity candidates were found in the supplied text; the figure states this instead of inventing one",
            }
        ]
        ir["uncertainty"] = uncertainty

    if data_blocks and not nodes:
        ir["panels"] = [
            {"id": f"p{idx + 1}", "label": chr(ord("a") + idx), "nodes": [], "edges": [], "groups": [], "data": block}
            for idx, block in enumerate(data_blocks)
        ]
        return ir

    ir["nodes"] = nodes
    ir["edges"] = edges
    ir["groups"] = groups
    if data_blocks:
        # A drafted schematic is usually one or two rows tall; a chart needs the
        # rest of the page.  Explicit weights stop panel (a) from being a
        # half-page of white space.
        panels = [
            {"id": "p1", "label": "a", "nodes": nodes, "edges": edges, "groups": groups, "height_weight": 0.42}
        ]
        panels.extend(
            {
                "id": f"p{idx + 2}",
                "label": chr(ord("b") + idx),
                "nodes": [],
                "edges": [],
                "groups": [],
                "data": block,
                "height_weight": 0.58 / len(data_blocks),
            }
            for idx, block in enumerate(data_blocks)
        )
        ir["panels"] = panels
        for key in ("nodes", "edges", "groups"):
            ir.pop(key, None)
    return ir


def _title_from(task_text):
    """A single readable line, never a markdown heading or a whole paragraph.

    The task file is written for a human ("# 任务\n请把材料中的信号通路画成示意图。")
    and using it raw put "## 任务" on the figure and wrapped the rest into a
    second line.  Headings, list markers and code fences are stripped, and the
    first real sentence becomes the title.
    """
    if not task_text:
        return ""
    text = re.sub(r"```.*?```", " ", task_text, flags=re.S)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.M)
    candidates = []
    for line in text.splitlines():
        line = re.sub(r"^\s*([>*\-+]|\d+[.)])\s+", "", line).strip()
        line = line.strip("#*` ").strip()
        if not line:
            continue
        if line in ("任务", "要求", "目标", "背景", "说明", "题目", "Task", "Goal", "Objective"):
            continue
        candidates.append(line)
    if not candidates:
        return ""
    first = re.split(r"(?<=[。！？.!?])\s*", candidates[0])[0].strip()
    if not first:
        first = candidates[0]
    # An instruction ("请把材料画成示意图，导出 SVG/PDF") is not a figure title.
    if re.search(
        r"(请|要求|需要|务必|根据|按照|绘制|画出|画成|生成|输出|导出|提交|不要|不得|"
        r"\bplease\b|\bdraw\b|\brender\b|\bexport\b|\bproduce\b|\bbased on\b|\busing\b)",
        first,
        re.I,
    ):
        return ""
    if any("\u4e00" <= ch <= "\u9fff" for ch in first):
        limit = 48
        if len(first) > limit:
            cut = first[:limit]
            for sep in ("，", "、", "；", "：", " "):
                idx = cut.rfind(sep)
                if idx > 12:
                    cut = cut[:idx]
                    break
            return cut.strip() + "\u2026"
        return first
    if len(first) <= 110:
        return first
    cut = first[:110].rsplit(" ", 1)[0]
    return cut.strip().rstrip(",;:") + "\u2026"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Draft a Figure IR from real material and build it.")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--work", default="/app/work")
    ap.add_argument("--no-build", action="store_true", help="only write the IR, do not render")
    args = ap.parse_args(argv)

    input_dir = args.input
    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.work, exist_ok=True)

    case = {}
    task_text = ""
    case_path = os.path.join(input_dir, "case.json")
    if os.path.exists(case_path):
        try:
            with open(case_path, "r", encoding="utf-8") as fh:
                case = json.load(fh)
        except Exception:
            case = {}
    task_path = os.path.join(input_dir, "task.md")
    if os.path.exists(task_path):
        with open(task_path, "r", encoding="utf-8", errors="replace") as fh:
            task_text = fh.read()
    task_text = task_text or (case.get("task") or "")

    docs = _read_text_files(input_dir) if os.path.isdir(input_dir) else []
    ir = build_ir(input_dir, case, task_text, docs)

    ir_path = os.path.join(args.work, "figure_ir.json")
    with open(ir_path, "w", encoding="utf-8") as fh:
        json.dump(ir, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    summary = {
        "ir": ir_path,
        "sources": len(ir.get("sources") or []),
        "nodes": len(ir.get("nodes") or []),
        "groups": len(ir.get("groups") or []),
        "edges": len(ir.get("edges") or []),
        "data_panel": bool(ir.get("panels")),
        "uncertainty": len(ir.get("uncertainty") or []),
    }

    if not args.no_build:
        import build as buildmod

        result = buildmod.build(ir_path, input_dir, args.out, "success")
        summary["status"] = result.get("status")
        summary["result"] = os.path.join(args.out, "result.json")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
