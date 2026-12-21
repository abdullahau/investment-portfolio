"""Turn a real redacted Sarwa statement into a made-up one with the same layout.

Every number, ticker, company name and account number is replaced, so the
result can be tracked in git as a parser fixture. Dates and labels stay, so
the parser sees the same structure.

Usage: uv run scripts/make_example_statement.py IN.pdf OUT.pdf
"""

import hashlib
import re
import sys
from pathlib import Path

import fitz
import pdfplumber

NUMBER = re.compile(r"^(\(?)(-?)(\$?)([\d,]*\d)(\.\d+)?(\)?)(%?)$")
DATE = re.compile(r"^\d{1,4}[/-]\d{1,2}[/-]\d{1,4}$")
YEAR = re.compile(r"^(19|20)\d\d$")
MONTHS = {
    m.upper() for m in ["January", "February", "March", "April", "May", "June", "July",
                        "August", "September", "October", "November", "December"]
}
FAKE_TICKERS = [
    "ACME", "BOLT", "CRUX", "DYNA", "EPIC", "FLUX", "GLOW", "HALO", "IONX",
    "JADE", "KITE", "LUMA", "MOSS", "NOVA", "ONYX", "PIKE", "QUIL", "RUNE",
    "SAGE", "TIDE", "UMBR", "VALE", "WISP", "XENO", "YARD", "ZEST",
]


def _h(text: str) -> int:
    return int(hashlib.sha256(text.encode()).hexdigest(), 16)


def fake_digits(tok: str) -> str:
    """Replace each digit run inside an ID-like token, keeping its length."""
    return re.sub(
        r"\d+", lambda m: str(_h(tok + m.group()) % 10 ** len(m.group())).zfill(len(m.group())), tok
    )


def fake_number(tok: str) -> str:
    m = NUMBER.match(tok)
    open_p, minus, dollar, whole, frac, close_p, pct = m.groups()
    digits = len(whole.replace(",", ""))
    n = _h(tok) % (10**digits)
    if digits > 1:
        n = max(n, 10 ** (digits - 1))
    body = f"{n:,}" if "," in whole else str(n)
    if frac:
        body += "." + str(_h(tok + "f") % 10 ** (len(frac) - 1)).zfill(len(frac) - 1)
    return f"{open_p}{minus}{dollar}{body}{close_p}{pct}"


def table_values(pdf: Path) -> tuple[set[str], set[str]]:
    """Symbols and free-text cells (names, account numbers) from the tables."""
    symbols, texts = set(), set()
    with pdfplumber.open(pdf) as doc:
        for page in doc.pages:
            for table in page.extract_tables():
                header = None
                for row in table:
                    cells = [(c or "").replace("\n", " ").strip() for c in row]
                    if "Symbol" in cells:
                        header = cells
                        continue
                    if not header or len(cells) != len(header):
                        continue
                    for name, val in zip(header, cells):
                        if not val:
                            continue
                        if name == "Symbol" and val.isalnum():
                            symbols.add(val)
                        # Holdings names and account numbers identify the owner;
                        # other descriptions hold entry types the parser needs.
                        elif name == "Account No" or (
                            name == "Description" and "Market Price" in header
                        ):
                            texts.update(val.split())
    return symbols, texts


def make_mapper(symbols: set[str], texts: set[str]):
    tickers = {s: FAKE_TICKERS[i % len(FAKE_TICKERS)] for i, s in enumerate(sorted(symbols))}

    def fake_token(tok: str) -> str:
        core = tok.strip(",;:")
        if core in tickers:
            return tok.replace(core, tickers[core])
        if core.upper() in MONTHS or DATE.match(core) or YEAR.match(core):
            return tok
        if NUMBER.match(core):
            return tok.replace(core, fake_number(core))
        if any(ch.isdigit() for ch in core):
            return tok.replace(core, fake_digits(core))
        if core in texts and any(ch.isalnum() for ch in core):
            if any(ch.isdigit() for ch in core):
                return "X" * len(core)
            return "Example" if core[:1].isupper() else "example"
        return tok

    return fake_token


def main(src: Path, dst: Path) -> None:
    fake_token = make_mapper(*table_values(src))
    doc = fitz.open(src)
    for page in doc:
        edits = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    new = " ".join(fake_token(t) for t in span["text"].split(" "))
                    if new != span["text"]:
                        edits.append((fitz.Rect(span["bbox"]), span, new))
        for rect, _, _ in edits:
            page.add_redact_annot(rect, fill=False)
        # Keep the table lines; pdfplumber needs them to find the tables.
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        for _, span, new in edits:
            font = "hebo" if "Bold" in span["font"] else "helv"
            page.insert_text(span["origin"], new, fontsize=span["size"], fontname=font)
    doc.save(dst, garbage=4, deflate=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
