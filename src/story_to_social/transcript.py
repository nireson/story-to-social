"""Load transcripts in the formats newsrooms actually have and normalize them to timed words.

Output: {"words": [{"text", "start", "end", "speaker"?}], "timing": "word" | "cue" | "none",
         "format": str, "speakers": [...]}

  word  native per-word timestamps (whisper/WhisperX/mlx-whisper JSON, Deepgram, AssemblyAI, Rev)
  cue   only segment/cue times (SRT, VTT, timestamped TXT); word times interpolated inside cues
  none  plain text (TXT/DOCX/Google Doc export); needs alignment to ASR before cutting
"""

from __future__ import annotations

import html
import json
import re
import zipfile
from pathlib import Path

from .textnorm import fold
from .util import S2SError

TS = r"(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:[.,](\d{1,3}))?"


def _ts(m: re.Match) -> float:
    h, mi, s, frac = m.groups()
    t = int(h or 0) * 3600 + int(mi) * 60 + int(s)
    if frac:
        t += int(frac) / (10 ** len(frac))
    return float(t)


def _split_cue(text: str, start: float, end: float, speaker: str | None) -> list[dict]:
    """Interpolate word times inside a cue proportionally to word length."""
    ws = text.split()
    if not ws:
        return []
    weights = [len(w) + 2 for w in ws]
    total = sum(weights)
    span = max(0.01, end - start)
    out, t = [], start
    for w, k in zip(ws, weights, strict=False):
        d = span * k / total
        out.append({"text": w, "start": round(t, 3), "end": round(t + d * 0.92, 3), "speaker": speaker, "est": True})
        t += d
    # the cue's own edges are real times (a captioner set them); everything inside is an estimate
    out[0]["cue_start"] = True
    out[-1]["cue_end"] = True
    out[-1]["end"] = round(end, 3)
    return out


SPEAKER_RX = re.compile(r"^\s*(?:>>\s*)?([A-Z][\w .'\-]{0,40}?|Speaker \d+|SPEAKER_\d+|S\d+)\s*:\s+(.*)$")


def _speaker_prefix(text: str, current: str | None) -> tuple[str | None, str]:
    m = SPEAKER_RX.match(text)
    if m and len(m.group(1).split()) <= 4:
        return m.group(1).strip(), m.group(2)
    return current, text


# ------------------------------------------------------------------ JSON variants
def _from_json(d) -> tuple[list[dict], str, str]:
    if isinstance(d, list):
        d = {"words": d}
    # Deepgram
    if "results" in d and isinstance(d["results"], dict) and "channels" in d["results"]:
        alt = d["results"]["channels"][0]["alternatives"][0]
        ws = [
            {
                "text": w.get("punctuated_word") or w["word"],
                "start": float(w["start"]),
                "end": float(w["end"]),
                "speaker": f"S{w['speaker']}" if "speaker" in w else None,
            }
            for w in alt.get("words", [])
        ]
        return ws, "word", "deepgram"
    # Rev.ai
    if "monologues" in d:
        ws = []
        for mono in d["monologues"]:
            spk = mono.get("speaker_name") or f"S{mono.get('speaker', 0)}"
            for el in mono.get("elements", []):
                if el.get("type") == "text" and "ts" in el:
                    ws.append(
                        {
                            "text": el["value"].strip(),
                            "start": float(el["ts"]),
                            "end": float(el["end_ts"]),
                            "speaker": spk,
                        }
                    )
                elif el.get("type") == "punct" and ws and el.get("value", "").strip():
                    ws[-1]["text"] += el["value"].strip()
        return ws, "word", "rev"
    # whisper / WhisperX / mlx-whisper / faster-whisper dumps
    if "segments" in d and isinstance(d["segments"], list):
        ws, have_words = [], False
        for s in d["segments"]:
            spk = s.get("speaker")
            if s.get("words"):
                have_words = True
                for w in s["words"]:
                    txt = (w.get("word") or w.get("text") or "").strip()
                    if not txt:
                        continue
                    st = w.get("start")
                    ws.append(
                        {
                            "text": txt,
                            "start": float(st) if st is not None else None,
                            "end": float(w["end"]) if w.get("end") is not None else None,
                            "speaker": w.get("speaker", spk),
                            "_seg": (float(s.get("start", 0) or 0), float(s.get("end", 0) or 0)),
                        }
                    )
            elif s.get("text") is not None and "start" in s:
                ws += _split_cue(s["text"].strip(), float(s["start"]), float(s["end"]), spk)
        _fill_untimed(ws)
        return ws, ("word" if have_words else "cue"), "whisper"
    # flat word lists: our format, AssemblyAI (milliseconds), generic
    if "words" in d and isinstance(d["words"], list):
        raw = d["words"]
        starts = [w.get("start", 0) for w in raw[:200]]
        ms = (
            bool(raw)
            and all(isinstance(x, int) for x in starts)
            and (max(starts) > 5000 or d.get("audio_duration") is not None or "acoustic_model" in d)
        )
        k = 0.001 if ms else 1.0
        ws = []
        for w in raw:
            txt = (w.get("text") or w.get("word") or w.get("punctuated_word") or "").strip()
            if not txt:
                continue
            spk = w.get("speaker")
            if spk is not None and not isinstance(spk, str):
                spk = f"S{spk}"
            ws.append(
                {
                    "text": txt,
                    "start": float(w["start"]) * k,
                    "end": float(w.get("end", w["start"])) * k,
                    "speaker": spk,
                }
            )
        return ws, "word", ("assemblyai" if ms else "words")
    raise S2SError("unrecognized transcript JSON (expected words[], segments[], Deepgram, Rev or AssemblyAI)")


def _fill_untimed(ws: list[dict]) -> None:
    """WhisperX leaves numbers and symbols without times: interpolate them between neighbors
    (inside their segment) instead of dropping them, so '$42,995' stays in the bite."""
    n = len(ws)
    i = 0
    while i < n:
        if ws[i]["start"] is not None:
            if ws[i]["end"] is None:
                ws[i]["end"] = ws[i]["start"] + 0.2
            i += 1
            continue
        j = i
        while j < n and ws[j]["start"] is None:
            j += 1
        seg0, seg1 = ws[i].get("_seg", (0.0, 0.0))
        left = ws[i - 1]["end"] if i > 0 and ws[i - 1]["end"] is not None else seg0
        right = ws[j]["start"] if j < n else max(seg1, left + 0.3 * (j - i))
        step = max(0.05, (right - left) / (j - i))
        for k in range(i, j):
            ws[k]["start"] = round(left + step * (k - i), 3)
            ws[k]["end"] = round(left + step * (k - i + 1) - 0.02, 3)
            ws[k]["interpolated"] = True
        i = j
    for w in ws:
        w.pop("_seg", None)


# ------------------------------------------------------------------ subtitle formats
def _from_srt_vtt(text: str) -> list[dict]:
    text = text.replace("\r", "")
    blocks = re.split(r"\n\s*\n", text)
    ws, speaker = [], None
    changes = 0  # broadcast captions mark each change of speaker with ">>" but never say who
    rx = re.compile(r"(" + TS + r")\s*-->\s*(" + TS + r")")
    for b in blocks:
        lines = [l for l in b.strip().split("\n") if l.strip()]
        for i, l in enumerate(lines):
            m = rx.search(l)
            if not m:
                continue
            start = _ts(re.match(TS, m.group(1)))
            end = _ts(re.match(TS, m.group(6)))
            raw_lines = lines[i + 1 :]
            raw = " ".join(raw_lines)
            parts: list[tuple[str | None, str]] = []
            if re.search(r"<v[ .]", raw):  # one cue may hold several <v Speaker> voices
                for vm in re.finditer(r"<v(?:\.[^ >]*)?\s+([^>]+)>(.*?)(?=<v[ .]|$)", raw, flags=re.S):
                    parts.append((vm.group(1).strip(), vm.group(2)))
                speaker = parts[-1][0] if parts else speaker
            elif len(raw_lines) > 1 and all(l.lstrip().startswith("-") for l in raw_lines):
                # dialogue-dash cue: "- line one" / "- line two" are two different people
                for k, l in enumerate(raw_lines):
                    parts.append((speaker if k == 0 else f"{speaker or 'S'}~{k}", l.lstrip()[1:]))
            else:
                parts.append((None, raw))
            cue_text_len = sum(len(re.sub(r"<[^>]+>", "", p[1])) for p in parts) or 1
            t = start
            for pi, (spk_tag, body) in enumerate(parts):
                body = html.unescape(re.sub(r"<[^>]+>", "", body))
                body = re.sub(r"\{\\[^}]*\}", "", body).strip()
                if spk_tag:
                    speaker = spk_tag
                if body.startswith(">>"):  # broadcast caption speaker change: a new, unnamed voice
                    body = body[2:].strip()
                    changes += 1
                    speaker = f"S{changes}"
                speaker, body = _speaker_prefix(body, speaker)
                body = re.sub(r"(\d)([A-Za-z]{3,})\b", r"\1 \2", body)  # live captions: "6MILES" -> "6 MILES"
                body = re.sub(r"^-\s*", "", body)
                share = (end - start) * max(1, len(body)) / cue_text_len
                if pi == len(parts) - 1:  # the last voice in the cue runs to the cue's own end time
                    share = end - t
                ws += _split_cue(body, t, t + share, speaker)
                t += share
            break
    return ws


# ------------------------------------------------------------------ text formats
_TXT_LINE_TS = re.compile(r"^\s*[\[(]?" + TS + r"[\])]?\s*[-:]?\s*(.*)$")
_TXT_SPK_TS = re.compile(r"^\s*(.{1,40}?)\s*[\[(]?\s*" + TS + r"\s*[\])]?\s*:?\s*$")


def _from_text(text: str) -> tuple[list[dict], str]:
    """Timestamped (Otter/Rev/Descript-style) or plain text with optional NAME: labels."""
    lines = [l.rstrip() for l in fold(text).replace("\r", "").split("\n")]
    segs, speaker = [], None
    timed = False
    for l in lines:
        if not l.strip():
            continue
        m = _TXT_SPK_TS.match(l)
        if m and not re.match(r"^\s*[\[(]?\d", l):  # "Jane Doe  0:03" / "Speaker 1 (00:00:05):"
            speaker = m.group(1).strip().rstrip("(").strip() or speaker
            segs.append({"start": _ts_from_groups(m.groups()[1:5]), "speaker": speaker, "text": ""})
            timed = True
            continue
        m = _TXT_LINE_TS.match(l)
        if m and (m.group(2) is not None) and re.match(r"^\s*[\[(]?\d", l):
            rest = m.group(5)
            speaker, rest = _speaker_prefix(rest, speaker)
            segs.append({"start": _ts_from_groups(m.groups()[0:4]), "speaker": speaker, "text": rest})
            timed = True
            continue
        speaker2, body = _speaker_prefix(l, speaker)
        if speaker2 != speaker or not segs:
            speaker = speaker2
            segs.append({"start": None, "speaker": speaker, "text": body})
        else:
            segs[-1]["text"] = (segs[-1]["text"] + " " + body).strip()
    ws = []
    if timed:
        for i, s in enumerate(segs):
            if s["start"] is None:
                continue
            nxt = next((x["start"] for x in segs[i + 1 :] if x["start"] is not None), None)
            spoken = len(s["text"].split()) / 2.5 + 0.6  # cap: nobody speaks 13 words over 58 s
            end = min(nxt, s["start"] + spoken) if nxt is not None else s["start"] + max(2.0, spoken)
            ws += _split_cue(s["text"], s["start"], end, s["speaker"])
        return ws, "cue"
    for s in segs:
        for w in s["text"].split():
            ws.append({"text": w, "start": None, "end": None, "speaker": s["speaker"]})
    return ws, "none"


def _ts_from_groups(g) -> float:
    h, mi, s, frac = g
    t = int(h or 0) * 3600 + int(mi) * 60 + int(s)
    if frac:
        t += int(frac) / (10 ** len(frac))
    return float(t)


def docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf8", errors="replace")
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, flags=re.S):
        p = re.sub(r"<w:tab/>", "\t", p)
        p = re.sub(r"<w:br/>", "\n", p)
        txt = "".join(re.findall(r"<w:t(?: [^>]*)?>(.*?)</w:t>", p, flags=re.S))
        paras.append(html.unescape(txt))
    return "\n".join(paras)


def _all_caps(ws: list[dict]) -> bool:
    letters = [w["text"] for w in ws if re.search(r"[A-Za-z]{2,}", w["text"])]
    return len(letters) >= 20 and sum(1 for t in letters if t == t.upper()) >= 0.9 * len(letters)


def _sentence_case(ws: list[dict]) -> None:
    """Capitalize sentence starts and "I" in recased caption text."""
    start = True
    for w in ws:
        t = w["text"]
        if start or re.fullmatch(r"i(?:'(?:m|ll|ve|d))?[,.;:!?]*", t):
            w["text"] = t[:1].upper() + t[1:]
        start = bool(re.search(r"[.!?][\"')\]]*$", t))


# everyday words a story capitalizes inside names ("Johnson Space Center", "Radio Frequency Mass Gauge")
_COMMON = set(
    "space center centre research mass frequency range payload payloads cameras camera precise network department "
    "office city county state national university hospital school street road river lake park airport station "
    "service services agency program project mission science technology lab laboratory council board".split()
)


def recase(words: list[dict], reference: str) -> int:
    """Names and acronyms in recased caption text, spelled the way the published story spells them
    ("nasa" -> "NASA", "odysseus" -> "Odysseus"). Only words the story writes with capitals in mid-sentence
    are changed. Returns how many words changed."""
    if not any(w.get("caps") for w in words):
        return 0
    seen: dict[str, dict[str, int]] = {}
    for sent in re.split(r"(?<=[.!?])\s+", reference or ""):
        for tok in re.findall(r"[A-Za-z][\w'\-]*", sent)[1:]:
            seen.setdefault(tok.lower(), {}).setdefault(tok, 0)
            seen[tok.lower()][tok] += 1
    n = 0
    for w in words:
        if not w.get("caps"):
            continue
        m = re.match(r"^([\W_]*)([A-Za-z][\w'\-]*)(.*)$", w["text"])
        if not m:
            continue
        forms = seen.get(m.group(2).lower())
        if not forms:
            continue
        best = max(forms, key=lambda f: forms[f])
        capped = sum(c for f, c in forms.items() if f != f.lower())
        # only words the story nearly always capitalizes: "NASA", "Moon"; not "space" in "Johnson Space Center"
        if capped < 0.8 * sum(forms.values()) or m.group(2).lower() in _COMMON:
            continue
        if best != best.lower() and best != m.group(2):
            w["text"] = m.group(1) + best + m.group(3)
            n += 1
    return n


def load_transcript(path: str | Path) -> dict:
    p = Path(path).expanduser()
    if not p.exists():
        raise S2SError(f"transcript not found: {p}")
    ext = p.suffix.lower()
    if ext == ".json":
        ws, timing, fmt = _from_json(json.loads(p.read_text(encoding="utf-8-sig")))
    elif ext in (".srt", ".vtt"):
        ws, timing, fmt = _from_srt_vtt(p.read_text(encoding="utf-8-sig", errors="replace")), "cue", ext[1:]
    elif ext == ".docx":
        ws, timing = _from_text(docx_text(p))
        fmt = "docx"
    elif ext in (".txt", ".md", ".text", ""):
        ws, timing = _from_text(p.read_text(encoding="utf-8-sig", errors="replace"))
        fmt = "txt"
    else:
        raise S2SError(f"unsupported transcript format: {ext}")
    ws = [w for w in ws if w["text"].strip()]
    if not ws:
        raise S2SError(f"no words found in {p.name}")
    if timing != "none":
        ws.sort(key=lambda w: w["start"])
        for w in ws:  # repair zero/negative durations
            if w["end"] is None or w["end"] <= w["start"]:
                w["end"] = w["start"] + 0.12
    if any(w.get("speaker") == "S1" for w in ws) and any(not w.get("speaker") for w in ws):
        for w in ws:  # ">>" speaker changes: the voice before the first one is a speaker too
            w["speaker"] = w.get("speaker") or "S0"
    if _all_caps(ws):  # live broadcast captions: ALL CAPS; recased now, names fixed later from the story
        for w in ws:
            # a lone capital letter is a name, not a word: "IN THE Z DIRECTION", "PLAN B"
            if not re.fullmatch(r"[\"'(]*[B-HJ-Z][.,;:!?\"')]*", w["text"]):
                w["text"] = w["text"].lower()
            w["caps"] = True
        _sentence_case(ws)
    speakers = []
    for w in ws:
        if w.get("speaker") and w["speaker"] not in speakers:
            speakers.append(w["speaker"])
    return {"words": ws, "timing": timing, "format": fmt, "speakers": speakers, "source_file": p.name}
