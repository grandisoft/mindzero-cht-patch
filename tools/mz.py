# -*- coding: utf-8 -*-
"""
Mind Zero 汉化工具链  /  Mind Zero Chinese Localization Toolkit
================================================================

已逆向确认的资源格式（详见 README.md）：

  GameText*.l      u32 count; u32 base(=8); u32 offsets[count];
                   UTF-16LE 字符串，起点 = base + offsets[i]，00 00 结尾
  TextData*.bin    u32 count; 12B 保留; count x (u32 绝对偏移 + 12B 保留);
                   CP932(Shift-JIS) 字符串，00 结尾
  *.zsb            "ZSB\\0"; u32 文件长; u32 代码段起点; ... ;
                   文本段 = [0x14, code_start)，每字符 u16 = Unicode 码位 XOR 0xFFFF，
                   0xFFFF 为消息分隔符
  FontData.l       u16 count; u16 ?; u32 ?; count x (u16 码位, u16 x, u16 y, u16 w)
                   码位为 Unicode，PC 端用 little-endian 的 .l
  FontTexture.l    80B 全局头 + N x (32B 页头 + 524288B 4bpp 字形图集)

回写策略：所有文本一律「原位等长替换」。
  - 不改动任何偏移表 / 索引 / 代码段 / 文件大小
  - 译文短于原文时补空格，长于原文时按 UTF-16 边界截断并告警
  => 可完整还原，且不会破坏脚本字节码中的绝对地址

命令：
  python tools/mz.py extract    提取全部可翻译文本 -> text/extracted.json
  python tools/mz.py build      应用译文，生成补丁 -> patch/
  python tools/mz.py check      校验译文 / 字库覆盖率 -> text/check.json
  python tools/mz.py install    安装补丁到游戏目录（自动备份到 backup/）
  python tools/mz.py restore    从备份还原游戏原版
  python tools/mz.py status     打印工程进度
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parent
GAME = WORK.parent
TEXT_DIR = WORK / "text"
ZH_DIR = WORK / "zh"
PATCH_DIR = WORK / "patch"
BACKUP_DIR = WORK / "backup"

EXTRACTED = TEXT_DIR / "extracted.json"
CHECK_FILE = TEXT_DIR / "check.json"
DICT_FILE = ZH_DIR / "dictionary.json"
OVERRIDE_FILE = ZH_DIR / "overrides.json"
S2T_FILE = ZH_DIR / "s2t.json"
CP932_FB_FILE = ZH_DIR / "cp932_fallback.json"
FONT_FB_FILE = ZH_DIR / "font_fallback.json"
FONT_CODES = set()
FONT_FB = {}
OUT_DIR = ZH_DIR / "out"

# 视为「不可翻译」的占位/内部字符串
PLACEHOLDER_RE = re.compile(r"^(?:Test\w*|ItemNull|StageNull|Null|NULL|dmy|dummy|-{0,2}|)$", re.I)
# 需要原样保留的控制/格式标记（@1r 等为游戏内嵌颜色/图标控制码）
TAG_RE = re.compile(r"(%[sdfru%0-9\.\-]+|@\d+[a-zA-Z]|\[[^\]]{0,16}\]|\\n|\n|<[^>]{0,16}>)")

# .zsb 中少量「Event##」类内部标记被误解码成的乱码字符区间
GIBBERISH_RE = re.compile(r"[\u3130-\u318f\u3200-\u33ff\u3400-\u4dbf\u7600-\u76ff\uac00-\ud7af]")

SKIP_GAMETEXT = {"GameTextPack.l"}          # 该文件是包索引，不是字符串表


# --------------------------------------------------------------------------
# 通用小工具
# --------------------------------------------------------------------------
def rp(rel: str) -> Path:
    return GAME / rel


def relpath(p: Path) -> str:
    return p.relative_to(GAME).as_posix()


def load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # pragma: no cover
        print(f"[warn] 无法读取 {path.name}: {exc}", file=sys.stderr)
        return default


def placeholders(s: str):
    """返回需要原样保留的标记，用于译文一致性校验。"""
    return Counter(TAG_RE.findall(s or ""))


def translatable(s: str) -> bool:
    if not s or not s.strip():
        return False
    if PLACEHOLDER_RE.match(s.strip()):
        return False
    # 纯格式串 / 纯符号 / 纯数字
    if not re.search(r"[\u3040-\u30ff\u4e00-\u9fff\u3400-\u4dbfA-Za-z]", s):
        return False
    # 乱码/内部标记（zsb 的 Event## 之类）不参与翻译
    if GIBBERISH_RE.search(s):
        return False
    return True


# --------------------------------------------------------------------------
# 提取器
# --------------------------------------------------------------------------
def extract_u16_table(rel: str, group: str):
    """GameText*.l —— UTF-16LE 字符串表"""
    d = rp(rel).read_bytes()
    n, base = struct.unpack_from("<II", d, 0)
    if n == 0 or n > 20000 or base > 64 or 8 + n * 4 > len(d):
        return []
    offs = struct.unpack_from("<%dI" % n, d, 8)
    out = []
    for i, o in enumerate(offs):
        s = base + o
        if s < 8 or s + 2 > len(d):
            continue
        e = s
        while e + 1 < len(d) and d[e:e + 2] != b"\x00\x00":
            e += 2
        src = d[s:e].decode("utf-16-le", "replace")
        cap = (e - s) // 2
        out.append({
            "id": f"{group}/{Path(rel).name}#{i}",
            "group": group,
            "src": src,
            "ref": "",
            "spans": [{"file": rel, "kind": "u16", "s": s, "e": e, "cap": cap}],
        })
    return out


def extract_cp932_table(rel: str, group: str, ref_rel: str | None = None):
    """TextData*.bin —— CP932 字符串表"""
    d = rp(rel).read_bytes()
    n = struct.unpack_from("<I", d, 0)[0]
    if n == 0 or n > 10000 or 16 + n * 16 > len(d):
        return []
    ref = {}
    if ref_rel and rp(ref_rel).exists():
        rd = rp(ref_rel).read_bytes()
        rn = struct.unpack_from("<I", rd, 0)[0]
        for i in range(min(n, rn)):
            o = struct.unpack_from("<I", rd, 16 + i * 16)[0]
            if o >= len(rd):
                continue
            e = rd.find(b"\x00", o)
            try:
                ref[i] = rd[o:e].decode("cp932")
            except Exception:
                ref[i] = ""
    out = []
    for i in range(n):
        o = struct.unpack_from("<I", d, 16 + i * 16)[0]
        if o >= len(d):
            continue
        e = d.find(b"\x00", o)
        if e < 0:
            e = len(d)
        try:
            src = d[o:e].decode("cp932")
        except Exception:
            src = ""
        out.append({
            "id": f"{group}/{Path(rel).name}#{i}",
            "group": group,
            "src": src,
            "ref": ref.get(i, ""),
            "spans": [{"file": rel, "kind": "cp932", "s": o, "e": e, "cap": e - o}],
        })
    return out


def zsb_messages(d: bytes, rel: str):
    """返回 [(start, end, text)]，end 不含 0xFFFF 分隔符。"""
    if len(d) < 20 or d[:4] != b"ZSB\x00":
        return []
    code = struct.unpack_from("<I", d, 8)[0]
    if code < 20 or code > len(d):
        return []
    out, start, idx = [], 20, 0
    for p in range(20, code - 1, 2):
        v = struct.unpack_from("<H", d, p)[0]
        if v == 0xFFFF:
            if p > start:
                units = struct.unpack_from("<%dH" % ((p - start) // 2), d, start)
                text = "".join(chr(x ^ 0xFFFF) for x in units)
                out.append((idx, start, p, text, (p - start) // 2))
            idx += 1
            start = p + 2
    return out


def extract_scenario():
    """把 jp/ 与根目录的同名 .zsb 配成一条双语条目。"""
    jp_dir = SCEN / "jp"
    out = []
    for jp in sorted(jp_dir.glob("*.zsb")):
        en = SCEN / jp.name
        if not en.exists():
            continue
        jmsgs = zsb_messages(jp.read_bytes(), relpath(jp))
        emsgs = zsb_messages(en.read_bytes(), relpath(en))
        jmap = {m[0]: m for m in jmsgs}
        emap = {m[0]: m for m in emsgs}
        for idx in sorted(set(jmap) | set(emap)):
            j, e = jmap.get(idx), emap.get(idx)
            src = j[3] if j else (e[3] if e else "")
            ref = e[3] if e else ""
            spans = []
            if j:
                # 只写日文脚本：英文脚本的槽位长度更短，会误判截断
                spans.append({"file": relpath(jp), "kind": "zsb",
                              "s": j[1], "e": j[2], "cap": j[4]})
            out.append({
                "id": f"scenario/{jp.name}#{idx}",
                "group": "scenario",
                "src": src,
                "ref": ref,
                "spans": spans,
            })
    return out


def extract_misc():
    """固定记录式的 CP932 明文表：扫描 null 结尾的可解码串，原位替换。"""
    targets = [
        "CDImage/data/jp/board.dat",
        "CDImage/data/jp/termItem.dat",
        "CDImage/data/event/flag.dat",
        "CDImage/data/event/eve_flag.h",
        "CDImage/data/event/tutorial.dat",
    ]
    out = []
    for rel in targets:
        p = rp(rel)
        if not p.exists():
            continue
        d = p.read_bytes()
        i, idx = 0, 0
        while i < len(d) - 4:
            if d[i] == 0:
                i += 1
                continue
            j = i
            while j < len(d) and d[j] != 0 and (d[j] >= 0x20 or d[j] in (0x0A, 0x0D)):
                j += 1
            raw = d[i:j]
            if len(raw) >= 6:
                try:
                    s = raw.decode("cp932")
                except Exception:
                    i = j + 1
                    continue
                # 至少含一个日文假名/汉字，降低二进制数据误判
                if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s):
                    out.append({
                        "id": f"misc/{Path(rel).name}#{idx}",
                        "group": "misc",
                        "src": s,
                        "ref": "",
                        "spans": [{"file": rel, "kind": "cp932",
                                   "s": i, "e": j, "cap": j - i}],
                    })
                    idx += 1
            i = j + 1
    return out


def extract_namedef(rel: str, group: str = "namedef"):
    """角色/场景定义表：8 字节头 + N 条 64 字节定长记录，字段为 CP932、null 结尾。

    char_def.dat 是对话框说话人「名牌」的显示源，脚本本身只按索引引用角色，
    因此这些字符串可以安全替换；stages_def.dat 是背景资源标识符，不参与翻译。
    """
    p = rp(rel)
    orig = BACKUP_DIR / rel
    # 已安装补丁时从原版备份读取，避免把中文当成日文原文
    d = (orig if orig.exists() else p).read_bytes()
    n = struct.unpack_from("<I", d, 0)[0]
    if not n or n > 4096 or (len(d) - 8) % n:
        return []
    rec = (len(d) - 8) // n
    out = []
    for i in range(n):
        s = 8 + i * rec
        e = s + rec
        raw = d[s:e].split(b"\x00")[0]
        try:
            src = raw.decode("cp932")
        except UnicodeDecodeError:
            continue
        if not src:
            continue
        out.append({
            "id": f"{group}/{Path(rel).name}#{i}",
            "group": group,
            "src": src,
            "ref": "",
            "spans": [{"file": rel, "kind": "cp932z", "s": s, "e": e, "cap": rec}],
        })
    return out


SCEN = GAME / "CDImage" / "data" / "event" / "zero_script" / "scenario"


def cmd_extract(_args):
    groups = {}

    ui = []
    for p in sorted((GAME / "jp" / "gametext").glob("*.l")):
        if p.name in SKIP_GAMETEXT:
            continue
        ui += extract_u16_table(relpath(p), "ui")
    groups["ui"] = ui

    system = []
    system += extract_cp932_table("CDImage/text/TextDataJP.bin", "system",
                                  "CDImage/text/TextData.bin")
    system += extract_cp932_table("CDImage/text/TextDataEx.bin", "system")
    groups["system"] = system

    groups["scenario"] = extract_scenario()
    groups["misc"] = extract_misc()
    groups["namedef"] = extract_namedef(
        "CDImage/data/event/zero_script/char_def.dat")

    entries = [e for g in groups.values() for e in g]
    todo = [e for e in entries if translatable(e["src"])]
    data = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "game": GAME.name,  # 仅记录目录名，避免写入本机绝对路径
        "groups": list(groups),
        "counts": {k: len(v) for k, v in groups.items()},
        "translatable": {k: sum(1 for e in v if translatable(e["src"]))
                         for k, v in groups.items()},
        "entries": entries,
    }
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    EXTRACTED.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"提取完成：共 {len(entries)} 条，其中需翻译 {len(todo)} 条")
    for k, v in groups.items():
        print(f"  {k:<10} 条目 {len(v):>6}   可译 {data['translatable'][k]:>6}")
    print(f"输出：{EXTRACTED}")


# --------------------------------------------------------------------------
# 译文应用
# --------------------------------------------------------------------------
def build_translation_map(entries):
    """合并词典 + 人工译文 + 翻译记忆（完全匹配复用）。"""
    dictionary = load_json(DICT_FILE, {})
    overrides = load_json(OVERRIDE_FILE, {})
    s2t = load_json(S2T_FILE, {})
    global CP932_FB, FONT_FB
    CP932_FB = load_json(CP932_FB_FILE, {})
    FONT_FB = load_json(FONT_FB_FILE, {})

    # 分批翻译产物（zh/out/*.json）按条目 ID 覆盖
    outs = {}
    if OUT_DIR.is_dir():
        for p in sorted(OUT_DIR.glob("*.json")):
            outs.update(load_json(p, {}))

    memo, result = {}, {}

    for e in entries:
        eid = e["id"]
        if eid in overrides and overrides[eid]:
            zh = overrides[eid]
        elif outs.get(eid):
            zh = outs[eid]
        else:
            key = (e["src"] or "").strip()
            zh = dictionary.get(key, "") if key else ""
            if not zh and key in memo:
                zh = memo[key]
            if not zh and not translatable(key):
                zh = ""            # 占位符/格式串保持原样
            if zh and key:
                memo[key] = zh
        if zh and zh != e["src"]:
            result[eid] = zh
    return result, s2t


def to_cp932(text: str, s2t: dict, fallback: dict | None = None):
    """CP932 通道：逐字优先保留简体（CP932 内多为同形），失败再退繁体/兼容字。"""
    fallback = fallback or globals().get("CP932_FB") or {}
    # 词组级替换优先（如 垃圾 -> 塵芥）
    for k, v in fallback.items():
        if len(k) > 1 and k in text:
            text = text.replace(k, v)
    out, changed = [], False
    for c in text:
        try:
            c.encode("cp932")
            out.append(c)
            continue
        except UnicodeEncodeError:
            pass
        for alt in (s2t.get(c, ""), fallback.get(c, "")):
            if alt and alt != c:
                try:
                    alt.encode("cp932")
                    out.append(alt)
                    changed = True
                    break
                except UnicodeEncodeError:
                    continue
        else:
            out.append(c)
    res = "".join(out)
    try:
        return res.encode("cp932"), changed
    except UnicodeEncodeError:
        return None, True



def font_safe(text: str, codes, s2t: dict, fb: dict | None = None):
    """把字库中不存在的字符替换为已有的繁体/日文字形，保证一定能显示。"""
    ff = globals().get("FONT_FB") or {}
    fb = globals().get("CP932_FB") or {}
    for k, v in list(ff.items()) + list(fb.items()):
        if len(k) > 1 and k in text:
            text = text.replace(k, v)
    out, changed = [], []
    for c in text:
        if c.isascii() or ord(c) < 0x20:
            out.append(c)
            continue
        # 日文字库以繁体字形为主，统一改用繁体，避免简繁混排
        t = s2t.get(c, "")
        if c not in out and t and len(t) == 1 and ord(t) in codes:
            if t != c:
                changed.append(c + ">" + t)
            out.append(t)
            continue
        if ord(c) in codes:
            out.append(c)
            continue
        for alt in (s2t.get(c, ""), ff.get(c, ""), fb.get(c, "")):
            if not alt or alt == c:
                continue
            if all(a.isascii() or ord(a) in codes for a in alt):
                out.append(alt)
                changed.append(c + ">" + alt)
                break
        else:
            out.append(c)
    return "".join(out), changed

def encode_span(kind: str, text: str, cap: int, s2t: dict):
    """返回 (bytes, warning)。所有情况都保证 len(bytes) == cap。"""
    if kind in ("u16", "zsb"):
        raw = text.encode("utf-16-le", "replace")
        unit = 2
        trunc = len(raw) // unit > cap
        raw = raw[:cap * unit]
        if kind == "zsb":
            vals = struct.unpack("<%dH" % (len(raw) // 2), raw) if raw else ()
            raw = b"".join(struct.pack("<H", v ^ 0xFFFF) for v in vals)
            fill = struct.pack("<H", 0x20 ^ 0xFFFF)      # 空格（取反）
        else:
            fill = b"\x20\x00"
        body = raw + fill * (cap - len(raw) // unit)
        return body, ("译文过长已截断" if trunc else None)
    if kind == "cp932":
        enc, converted = to_cp932(text, s2t)
        if enc is None:
            return None, "含 CP932 无法编码的字符"
        trunc = len(enc) > cap
        enc = enc[:cap]
        body = enc + b"\x20" * (cap - len(enc))
        warn = "译文过长已截断" if trunc else ("已转繁体/兼容字" if converted else None)
        return body, warn
    if kind == "cp932z":
        # 定义表的定长字段：null 结尾 + 零填充（不能用空格，否则名牌会拖一串空格）
        enc, converted = to_cp932(text, s2t)
        if enc is None:
            return None, "含 CP932 无法编码的字符"
        trunc = len(enc) > cap - 1
        enc = enc[:cap - 1]
        body = enc + b"\x00" * (cap - len(enc))
        warn = "译文过长已截断" if trunc else ("已转繁体/兼容字" if converted else None)
        return body, warn
    return None, "未知格式"


def cmd_build(_args):
    data = load_json(EXTRACTED, None)
    if not data:
        print("请先运行 extract", file=sys.stderr)
        return 1
    entries = data["entries"]
    trans, s2t = build_translation_map(entries)
    global FONT_CODES
    FONT_CODES, _nf = font_codes()

    # 按文件聚合补丁字节
    files = {}          # rel -> bytearray
    warnings = []
    font_changes = []
    used = 0
    for e in entries:
        zh = trans.get(e["id"])
        if not zh:
            continue
        if placeholders(zh) != placeholders(e["src"]):
            warnings.append({"id": e["id"], "warn": "占位符/控制码不一致，已跳过",
                             "src": e["src"], "zh": zh})
            continue
        ok = True
        for sp in e["spans"]:
            rel, kind, s, en, cap = sp["file"], sp["kind"], sp["s"], sp["e"], sp["cap"]
            if rel not in files:
                # 以原版为基础，避免反复 build/install 后在已汉化字节上二次替换
                orig = BACKUP_DIR / rel
                base = orig.read_bytes() if orig.exists() else rp(rel).read_bytes()
                files[rel] = bytearray(base)
            safe = zh
            if FONT_CODES:
                safe, conv = font_safe(zh, FONT_CODES, s2t)
                if conv:
                    font_changes.extend(conv)
            body, warn = encode_span(kind, safe, cap, s2t)
            if body is None:
                warnings.append({"id": e["id"], "warn": warn,
                                 "src": e["src"], "zh": zh})
                ok = False
                break
            if len(body) != en - s:
                warnings.append({"id": e["id"], "warn": "长度异常，已跳过",
                                 "src": e["src"], "zh": zh})
                ok = False
                break
            files[rel][s:en] = body
            if warn:
                warnings.append({"id": e["id"], "warn": warn,
                                 "src": e["src"], "zh": zh})
        if ok:
            used += 1

    # 字库注入（默认关闭：纹理布局未确证，改用字形替代方案）
    if "--font-inject" in sys.argv:
        zh_chars = Counter(c for zh in trans.values() for c in zh)
        for rel, blob in build_font(zh_chars).items():
            files[rel] = bytearray(blob)

    # 写出补丁（保持游戏内相对路径）
    if PATCH_DIR.exists():
        shutil.rmtree(PATCH_DIR)
    PATCH_DIR.mkdir(parents=True)
    manifest = []
    for rel, buf in sorted(files.items()):
        out = PATCH_DIR / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(bytes(buf))
        manifest.append({"file": rel, "bytes": len(buf)})
    (PATCH_DIR / "manifest.json").write_text(
        json.dumps({"generated": datetime.now().isoformat(timespec="seconds"),
                    "applied": used, "files": manifest,
                    "warnings": warnings, "warning_count": len(warnings),
                    "font_substitutions": len(font_changes)},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"补丁生成：应用译文 {used} 条，覆盖 {len(files)} 个文件")
    print(f"字形替代 {len(font_changes)} 处（缺失字改为字库已有的繁体/日文字形）")
    print(f"告警 {len(warnings)} 条（详见 patch/manifest.json）")
    print(f"输出目录：{PATCH_DIR}")
    return 0


# --------------------------------------------------------------------------
# 校验
# --------------------------------------------------------------------------
def font_codes():
    p = rp("jp/font/jp/FontData.l")
    if not p.exists():
        return set(), 0
    d = p.read_bytes()
    n = struct.unpack_from("<H", d, 0)[0]
    return {struct.unpack_from("<H", d, 8 + i * 8)[0] for i in range(n)}, n


# --------------------------------------------------------------------------
# 字库注入：把译文用到的、日文字库缺失的汉字渲染成新字形页
# --------------------------------------------------------------------------
FONT_DATA = "jp/font/jp/FontData.l"
FONT_TEX = "jp/font/jp/FontTexture.l"
PAGE_HDR = 32
PAGE_PIX = 524288          # 1024 x 1024 x 4bpp
PAGE_W = PAGE_H = 1024
CELL_H = 34                # 行距
FONT_FILES = [
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simsun.ttc",
]
FONT_SIZE = 29
FONT_TOP = 2


def load_font(size=FONT_SIZE):
    from PIL import ImageFont
    for p in FONT_FILES:
        if Path(p).exists():
            try:
                return ImageFont.truetype(p, size), p
            except Exception:
                continue
    return None, None


def render_glyph(font, ch):
    """渲染单字，返回 (rows[34][w] 灰度 0-15, 宽度)。"""
    from PIL import Image, ImageDraw
    img = Image.new("L", (FONT_SIZE * 2, CELL_H), 0)
    ImageDraw.Draw(img).text((0, FONT_TOP), ch, fill=255, font=font)
    px = img.load()
    cols = [x for x in range(img.width) if any(px[x, y] for y in range(CELL_H))]
    if not cols:
        return None, 0
    x0, x1 = cols[0], cols[-1]
    rows = [[px[x, y] * 15 // 255 for x in range(x0, x1 + 1)] for y in range(CELL_H)]
    return rows, x1 - x0 + 1


def build_font(chars):
    """为缺失字符生成新页，返回 {rel: bytes}。"""
    existing, _ = font_codes()
    need = sorted(c for c in set(chars) if ord(c) not in existing)
    if not need:
        return {}

    font, path = load_font()
    if font is None:
        print("!! 找不到可用的中文字体，跳过字库注入", file=sys.stderr)
        return {}

    fd = bytearray(rp(FONT_DATA).read_bytes())
    n = struct.unpack_from("<H", fd, 0)[0]
    recs = [struct.unpack_from("<HHHBB", fd, 8 + i * 8) for i in range(n)]
    tex = bytearray(rp(FONT_TEX).read_bytes())
    pages = struct.unpack_from("<I", tex, 0)[0]

    # 从已有页中寻找可容纳的零碎空间
    cursor = {}
    for pg in range(pages):
        used = [(y, x + w) for c, x, y, w, p in recs if p == pg]
        rowmap = {}
        for y, end in used:
            rowmap[y] = max(rowmap.get(y, 0), end)
        cursor[pg] = rowmap

    all_pages = list(range(pages))
    spare = [0]

    def alloc(w):
        for pg in all_pages:
            rowmap = cursor[pg]
            for y in range(0, PAGE_H - CELL_H + 1, CELL_H):
                x = rowmap.get(y, 0)
                if x + w <= PAGE_W:
                    rowmap[y] = x + w
                    return pg, x, y
        # 现有页已满，新增一页
        pg = pages + spare[0]
        spare[0] += 1
        cursor[pg] = {0: w}
        all_pages.append(pg)
        return pg, 0, 0

    added, new_pages = [], {}
    for ch in need:
        rows, w = render_glyph(font, ch)
        if not rows:
            continue
        pg, x, y = alloc(w)
        if pg not in new_pages:
            new_pages[pg] = bytearray(PAGE_PIX)
        page = new_pages[pg]
        for yy in range(CELL_H):
            for xx in range(w):
                if y + yy >= PAGE_H or x + xx >= PAGE_W:
                    continue
                v = rows[yy][xx]
                if not v:
                    continue
                lin = (y + yy) * PAGE_W + (x + xx)
                idx = lin // 2
                if lin % 2 == 0:
                    page[idx] = (page[idx] & 0x0F) | (v << 4)
                else:
                    page[idx] = (page[idx] & 0xF0) | v
        added.append((ord(ch), x, y, w, pg))

    if not added:
        return {}

    # 写回 FontData：记录按码位排序插入
    recs += added
    recs.sort(key=lambda r: r[0])
    out_fd = bytearray(fd[:8])
    for c, x, y, w, pg in recs:
        out_fd += struct.pack("<HHHBB", c, x, y, w, pg)
    struct.pack_into("<H", out_fd, 0, len(recs))

    # 写回 FontTexture：按页号顺序追加
    out_tex = bytearray(tex)
    max_pages = max(new_pages) + 1
    for pg in range(pages, max_pages):
        out_tex += bytes(PAGE_HDR) + bytes(new_pages.get(pg, bytearray(PAGE_PIX)))
    struct.pack_into("<I", out_tex, 0, max(pages, max_pages))

    print(f"字库注入：新增 {len(added)} 字形（{path}），页数 "
          f"{pages} → {max(pages, max_pages)}")
    return {FONT_DATA: bytes(out_fd), FONT_TEX: bytes(out_tex)}


def cmd_check(_args):
    data = load_json(EXTRACTED, None)
    if not data:
        print("请先运行 extract", file=sys.stderr)
        return 1
    entries = data["entries"]
    trans, _ = build_translation_map(entries)
    codes, nfont = font_codes()

    todo = [e for e in entries if translatable(e["src"])]
    done = [e for e in todo if trans.get(e["id"])]
    chars = Counter(c for e in done for c in trans[e["id"]])
    missing = {c: k for c, k in chars.items() if ord(c) not in codes and
               not (c.isascii() or c in "\n\r\t " or ord(c) < 0x20)}
    overflow = [e["id"] for e in done
                if any(len(trans[e["id"]]) > sp["cap"] for sp in e["spans"])]

    report = {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "total": len(entries),
        "translatable": len(todo),
        "translated": len(done),
        "progress_percent": round(100 * len(done) / max(1, len(todo)), 2),
        "by_group": {
            g: {
                "translatable": sum(1 for e in todo if e["group"] == g),
                "translated": sum(1 for e in done if e["group"] == g),
            } for g in data["groups"]
        },
        "font": {"glyphs": nfont, "used_chars": len(chars),
                 "missing_chars": len(missing),
                 "missing_top": sorted(missing, key=lambda c: -missing[c])[:80]},
        "overflow": len(overflow),
        "overflow_ids": overflow[:40],
        "missing_char_list": "".join(sorted(missing)),
    }
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    CHECK_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"可译 {report['translatable']} / 已译 {report['translated']} "
          f"({report['progress_percent']}%)")
    print(f"译文用字 {report['font']['used_chars']}，日文字库缺字 "
          f"{report['font']['missing_chars']} 个（字库共 {nfont} 字形）")
    print(f"长度溢出 {report['overflow']} 条")
    print(f"输出：{CHECK_FILE}")
    return 0


# --------------------------------------------------------------------------
# 安装 / 还原
# --------------------------------------------------------------------------
def cmd_install(_args):
    manifest = load_json(PATCH_DIR / "manifest.json", None)
    if not manifest:
        print("请先运行 build", file=sys.stderr)
        return 1
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    for item in manifest["files"]:
        rel = item["file"]
        src, dst = rp(rel), PATCH_DIR / rel
        if not src.exists():
            print(f"[skip] {rel} 不存在")
            continue
        bak = BACKUP_DIR / rel
        if not bak.exists():
            bak.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, bak)
        shutil.copy2(dst, src)
    print(f"已安装 {len(manifest['files'])} 个文件；原版备份于 {BACKUP_DIR}")
    return 0


def cmd_restore(_args):
    if not BACKUP_DIR.exists():
        print("没有备份", file=sys.stderr)
        return 1
    n = 0
    for bak in BACKUP_DIR.rglob("*"):
        if bak.is_file():
            rel = bak.relative_to(BACKUP_DIR).as_posix()
            shutil.copy2(bak, rp(rel))
            n += 1
    print(f"已还原 {n} 个文件")
    return 0


def cmd_status(_args):
    """实时统计：译文数取 build 时同一套优先级，补丁数取 manifest。"""
    from collections import Counter
    ext = load_json(EXTRACTED, {})
    entries = ext.get("entries", [])
    tmap, _extra = build_translation_map(entries) if entries else ({}, {})
    manifest = load_json(PATCH_DIR / "manifest.json", {})
    tot, done = Counter(), Counter()
    for e in entries:
        g = e.get("group", "?")
        tot[g] += 1
        if e["id"] in tmap:
            done[g] += 1
    print("Mind Zero 汉化工程")
    print(f"  游戏目录 : {GAME}")
    print(f"  工程目录 : {WORK}")
    print(f"  提取条目 : {len(entries)}")
    print(f"  已译条目 : {len(tmap)}  ({len(tmap) / len(entries) * 100:.1f}%)" if entries else "  已译条目 : 0")
    for g in sorted(tot):
        print(f"    {g:<10} {done[g]:5d} / {tot[g]:5d}  ({done[g] / tot[g] * 100:5.1f}%)")
    print(f"  补丁文件 : {len(manifest.get('files', []))}")
    print(f"  构建告警 : {manifest.get('warning_count', 0)}")
    print(f"  字形替代 : {manifest.get('font_substitutions', 0)}")
    backups = [p for p in BACKUP_DIR.rglob("*") if p.is_file()] if BACKUP_DIR.exists() else []
    print(f"  原版备份 : {len(backups)}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Mind Zero 汉化工具链")
    sub = ap.add_subparsers(dest="cmd")
    for name, fn in [("extract", cmd_extract), ("build", cmd_build),
                     ("check", cmd_check), ("install", cmd_install),
                     ("restore", cmd_restore), ("status", cmd_status)]:
        sub.add_parser(name).set_defaults(func=fn)
    args = ap.parse_args()
    if not getattr(args, "func", None):
        ap.print_help()
        return 0
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
