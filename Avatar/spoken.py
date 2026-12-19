"""Turn the public reply into read-aloud prose without modifying its transcript."""
import html
import re
import unicodedata


def _filename(match):
    """Keep just the file or folder name when a path appears in prose."""
    path = match.group().rstrip(".,!?")
    ending = match.group()[len(path):]
    name = re.split(r"[\\/]", path.rstrip("\\/"))[-1]
    return re.sub(r"\.([a-zA-Z0-9]{1,8})$", r" dot \1", name) + ending


def _line(text):
    text = re.sub(r"^\s*(?:[-+*\u2022]|[0-9]+[.)])\s+", "", text)
    text = re.sub(r"!\[.*?\]\([^)]*\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\((?:[^()]|\([^()]*\))*\)", r"\1", text)
    text = re.sub(r"\[\s*\d+(?:\s*[,-]\s*\d+)*\s*\]", "", text)
    text = re.sub(r"(?i)(?:https?://|www\.)[^\s<>]+", "", text)
    text = re.sub(r"</?[a-zA-Z][^>]*>", " ", text)
    text = re.sub(r"(?<!\w)(?:[a-zA-Z]:[\\/]|\\\\|(?:~|\.\.?)?/)[^\s\x60<>\"'|,;()]+",
                  _filename, text)
    text = re.sub(r"\bC#", "C sharp", text)
    text = re.sub(r"\bC\+\+", "C plus plus", text)
    text = re.sub(r"#(?=\d)", " number ", text)
    text = re.sub(r"\bkm/h\b", "kilometers per hour", text, flags=re.I)
    text = re.sub(r"\bm/s\b", "meters per second", text)
    text = re.sub(r"\b24/7\b", "twenty four seven", text)
    text = re.sub(r"\b(\d{1,4})[/-](\d{1,2})[/-](\d{1,4})\b", r"\1 \2 \3", text)
    text = re.sub(r"\b(\d{1,2}):(\d{2})\b", r"\1 \2", text)
    text = re.sub(r"\b(?:and/or|or/and)\b", "or", text, flags=re.I)
    text = re.sub(r"\b(\d+)/(\d+)\b", r"\1 out of \2", text)
    text = re.sub(r"(?<=\w)/(?=\w)", " ", text)
    text = re.sub(r"\$(\d+(?:,\d{3})*(?:\.\d+)?)", r"\1 dollars", text)
    text = re.sub(r"(?<!\w)[\u2212-](?=\d)", "minus ", text)
    text = re.sub(r"(?<=\d)[\u2013-](?=\d)", " to ", text)
    text = re.sub(r"(?<=\d)\u00b0", " degrees ", text)
    text = re.sub(r"(?<=\d)\s*/\s*(?=\d)", " divided by ", text)
    text = re.sub(r"(?<=\d)\s*=\s*(?=\d)", " equals ", text)
    text = text.replace("&", " and ").replace("%", " percent ").replace("+", " plus ")
    text = re.sub(r"[\u2014\u2013:;|]+", ", ", text.replace("\u2019", "'"))
    # Keep letters in the user's language, decimals and natural sentence pauses.
    text = re.sub(r"[^\w\s.,!?'\u3002\uff01\uff1f]|_", " ", text)
    text = re.sub(r"\s+([.,!?])", r"\1", " ".join(text.split()))
    text = re.sub(r"[.,!?]{2,}", lambda m: m[0][-1], text).strip(" ,")
    return text if any(c.isalnum() for c in text) else ""


def speech_text(text):
    text = unicodedata.normalize("NFKC", html.unescape(text))
    text = re.sub(r"(?is)<(think|thinking|reasoning)\b[^>]*>.*?(?:</\1>|$)", " ", text)
    text = re.sub(r"(\x60{3,}|~{3,}).*?(?:\1|$)", " ", text, flags=re.S)
    text = re.sub(r"(?is)<pre\b[^>]*>.*?(?:</pre>|$)", " ", text)
    lines = []
    for raw in text.splitlines():
        line = _line(raw)
        if line:
            if lines and lines[-1][-1] not in ".!?\u3002\uff01\uff1f":
                lines[-1] += "."
            lines.append(line)
    return " ".join(lines)


class Sentences:
    """Queue complete prose once. Leave rich text and ambiguous endings for final cleanup."""
    def __init__(self):
        self.buffer = ""
        self.prefix = ""
        self.hold = False

    def feed(self, delta):
        if self.hold:
            return ""
        self.buffer += delta
        if len(self.buffer)>4096 or re.search(r"[\x60~<>\[\]|]|https?://|www\.", self.buffer, re.I):
            self.hold = True
            return ""
        # Require following whitespace. Keep decimals and common titles together.
        cuts = [m.end() for m in re.finditer(r"[.?!。！？](?=\s)",self.buffer)
                if not re.search(r"\b(?:[A-Z]|Dr|Mr|Mrs|Ms|Prof|vs|e\.g|i\.e)\.$",self.buffer[:m.end()])]
        if not cuts:
            return ""
        end = cuts[-1]
        part = speech_text(self.buffer[:end])
        self.buffer = self.buffer[end:].lstrip()
        self.prefix = (self.prefix+" "+part).strip()
        return part

    def finish(self, final):
        cleaned = speech_text(final)
        # A retry may rewrite the answer. Do not replay an uncertain prefix.
        return cleaned[len(self.prefix):].strip() if cleaned.startswith(self.prefix) else ""
