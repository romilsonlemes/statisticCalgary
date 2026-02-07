import os
import time
import pdfplumber
import pandas as pd
import re

# Source Informations:
# Link: https://www.calgary.ca/communities/profiles/

# TXT file that contains a list of PDF paths (one per line)
PDF_LIST_TXT = "./txts/pdf_list.txt"

# Output CSV
OUT_CSV = "./datasets/calgary_age_dataset.csv"

# How many pages to scan (tables are usually early)
PAGES_TO_SCAN = 10

# Progress bar settings
BAR_WIDTH = 30  # change this to 40/50 if you want a longer bar

AGE_LABELS = [
    "0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39",
    "40-44", "45-49", "50-54", "55-59", "60-64", "65-69", "70-74", "75-79",
    "80-84", "85-89", "90-94", "95-99", "100 years and over"
]


def read_pdf_list(txt_path: str) -> list[str]:
    """
    Reads a text file with PDF paths (one per line).
    Ignores blank lines and comments starting with #.
    """
    pdfs = []
    with open(txt_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            pdfs.append(line)
    return pdfs


def extract_text_from_pdf(pdf_path: str) -> str:
    """Read all text from the first pages of the PDF"""
    text_pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages[:PAGES_TO_SCAN]:
            text = page.extract_text()
            if text:
                text_pages.append(text)
    return "\n".join(text_pages)


def extract_community_name(text: str) -> str:
    """Extract community name"""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if "Community Profiles" in line and i + 1 < len(lines):
            return lines[i + 1].strip()
    return "Unknown Community"


def _to_int(num_str: str) -> int | None:
    """Convert '1,291,790' -> 1291790; returns None if empty."""
    if not num_str:
        return None
    return int(num_str.replace(",", "").strip())


def extract_age_groups(text: str) -> dict:
    """
    Extract the summary table:
    Number of Persons by Age Group
    """
    age_data = {}

    patterns = {
        "age_0_14": r"0 to 14 years\s+(\d+)\s+\d+%",
        "age_15_64": r"15 to 64 years\s+(\d+)\s+\d+%",
        "age_65_84": r"65 to 84 years\s+(\d+)\s+\d+%",
        "age_85_plus": r"85 years and over\s+(\d+)\s+\d+%",
    }

    for key, pattern in patterns.items():
        match = re.search(pattern, text)
        age_data[key] = int(match.group(1)) if match else None

    return age_data


def extract_age_gender_tables(text: str) -> dict:
    """
    Extract BOTH tables shown in your screenshot under:
    "Number of Persons by Age and Gender"

    Output columns (examples):
      - comm_total_population, comm_men_population, comm_women_population
      - cal_total_population, cal_men_population, cal_women_population
      - comm_age_0_4_total, comm_age_0_4_men, comm_age_0_4_women
      - cal_age_0_4_total,  cal_age_0_4_men,  cal_age_0_4_women
      - ...
      - comm_age_100_years_and_over_total, ...
    """
    out = {}

    # Fix wrapped label lines like:
    # "100 years and \n over" -> "100 years and over"
    fixed = re.sub(r"100 years and\s*\n\s*over", "100 years and over", text, flags=re.IGNORECASE)

    # Focus search near the table title to reduce false matches
    idx = fixed.find("Number of Persons by Age and Gender")
    snippet = fixed[idx: idx + 12000] if idx != -1 else fixed

    # 1) Population in private households row (community + calgary)
    # Example (from similar PDFs):
    # Population in private households 3,140 1,705 1,435 Population in private households 1,291,790 642,145 649,640
    pop_pat = re.compile(
        r"Population in\s+private\s+households\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+"
        r"Population in\s+private\s+households\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
        re.IGNORECASE
    )
    m = pop_pat.search(snippet)
    if m:
        out["comm_total_population"] = _to_int(m.group(1))
        out["comm_men_population"] = _to_int(m.group(2))
        out["comm_women_population"] = _to_int(m.group(3))

        out["cal_total_population"] = _to_int(m.group(4))
        out["cal_men_population"] = _to_int(m.group(5))
        out["cal_women_population"] = _to_int(m.group(6))
    else:
        out["comm_total_population"] = None
        out["comm_men_population"] = None
        out["comm_women_population"] = None
        out["cal_total_population"] = None
        out["cal_men_population"] = None
        out["cal_women_population"] = None

    # 2) Age rows (community + calgary)
    # Many PDFs extract like:
    # "0-4 85 40 45 0-4 73,800 37,695 36,100"
    # We'll match that duplicated-age-label format first (most reliable).
    for label in AGE_LABELS:
        safe_label = re.escape(label)

        # Prefer the "label ... label ..." pattern
        row_pat_1 = re.compile(
            rf"{safe_label}\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+{safe_label}\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
            re.IGNORECASE
        )
        m1 = row_pat_1.search(snippet)

        # Fallback: sometimes the second label may be missing in extraction
        # "0-4 85 40 45 73,800 37,695 36,100"
        row_pat_2 = re.compile(
            rf"{safe_label}\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)",
            re.IGNORECASE
        )
        m2 = row_pat_2.search(snippet) if not m1 else None

        # Column name prefix
        col_age = label.lower().replace("-", "_").replace(" ", "_")
        # e.g., "100_years_and_over" stays readable

        if m1:
            comm_total, comm_men, comm_women = m1.group(1), m1.group(2), m1.group(3)
            cal_total, cal_men, cal_women = m1.group(4), m1.group(5), m1.group(6)
        elif m2:
            comm_total, comm_men, comm_women = m2.group(1), m2.group(2), m2.group(3)
            cal_total, cal_men, cal_women = m2.group(4), m2.group(5), m2.group(6)
        else:
            comm_total = comm_men = comm_women = None
            cal_total = cal_men = cal_women = None

        out[f"comm_age_{col_age}_total"] = _to_int(comm_total) if comm_total else None
        out[f"comm_age_{col_age}_men"] = _to_int(comm_men) if comm_men else None
        out[f"comm_age_{col_age}_women"] = _to_int(comm_women) if comm_women else None

        out[f"cal_age_{col_age}_total"] = _to_int(cal_total) if cal_total else None
        out[f"cal_age_{col_age}_men"] = _to_int(cal_men) if cal_men else None
        out[f"cal_age_{col_age}_women"] = _to_int(cal_women) if cal_women else None

    return out


def ensure_output_dir(out_csv: str) -> None:
    out_dir = os.path.dirname(out_csv)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)


def process_one_pdf(pdf_path: str) -> dict:
    """
    Process a single PDF and return one row dict.
    Includes filename/path for traceability.
    """
    row = {"pdf_path": pdf_path}

    try:
        text = extract_text_from_pdf(pdf_path)
        community = extract_community_name(text)

        # Old summary fields (kept for compatibility)
        ages_summary = extract_age_groups(text)

        # New detailed tables (community + calgary)
        ages_gender = extract_age_gender_tables(text)

        row["community"] = community
        row.update(ages_summary)
        row.update(ages_gender)

    except Exception as e:
        # Keep a row even if a PDF fails, so you can see which one had issues.
        row["community"] = None
        row["error"] = f"{type(e).__name__}: {e}"
        return row

    row["error"] = ""
    return row


def render_bar(progress: float, width: int = BAR_WIDTH) -> str:
    """
    progress: 0.0 to 1.0
    Returns a bar like: ███████----- (width = BAR_WIDTH)
    """
    progress = max(0.0, min(1.0, progress))
    filled = int(round(progress * width))
    empty = width - filled
    return "█" * filled + "-" * empty


def print_progress_bar(idx: int, total: int, pdf_path: str, status: str, elapsed_sec: float) -> None:
    """
    Print a single progress line with a bar.
    """
    progress = idx / total
    percent = progress * 100
    bar = render_bar(progress, BAR_WIDTH)
    filename = os.path.basename(pdf_path)
    print(f"[{bar}] {idx:>4}/{total} {percent:>6.2f}%  {filename}  {status}  ({elapsed_sec:.2f}s)")


def main():
    pdf_paths = read_pdf_list(PDF_LIST_TXT)
    if not pdf_paths:
        raise SystemExit(
            f"No PDF paths found in '{PDF_LIST_TXT}'. "
            "Add one PDF path per line (e.g., pdfs/downtown-east-village.pdf)."
        )

    total = len(pdf_paths)
    clear_console()
    print(f"\nStarting processing of {total} PDF files...\n")

    rows = []
    for i, pdf_path in enumerate(pdf_paths, start=1):
        start = time.perf_counter()
        row = process_one_pdf(pdf_path)
        elapsed = time.perf_counter() - start

        status = "OK" if not row.get("error") else "ERROR"
        print_progress_bar(i, total, pdf_path, status, elapsed)

        rows.append(row)

    df = pd.DataFrame(rows)

    print("\n📊 Extracted data (preview):")
    print(df.head(10).to_string(index=False))

    ensure_output_dir(OUT_CSV)
    df.to_csv(OUT_CSV, index=False)
    print(f"\n✅ CSV saved: {OUT_CSV}")

    ok_count = (df["error"] == "").sum() if "error" in df.columns else 0
    err_count = total - ok_count
    print(f"\nSummary: {ok_count} OK, {err_count} ERROR\n")


def clear_console():
    if os.name == "nt":   # Windows
        os.system("cls")
    else:                 # Linux / Mac
        os.system("clear")


if __name__ == "__main__":
    main()
