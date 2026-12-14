import base64
import io
import json
import sys


def extract(request):
    import pdfplumber

    payload = base64.b64decode(request["pdf_base64"], validate=True)
    if not payload.startswith(b"%PDF"):
        raise ValueError("invalid_pdf_signature")
    max_pages = min(max(int(request.get("max_pages", 12)), 1), 30)
    max_chars = min(max(int(request.get("max_chars", 12000)), 1000), 50000)
    pages = []
    with pdfplumber.open(io.BytesIO(payload)) as document:
        page_count = len(document.pages)
        for page in document.pages[:max_pages]:
            text = page.extract_text() or ""
            if text.strip():
                pages.append(text.strip())
            if sum(len(item) for item in pages) >= max_chars:
                break
    text = "\n\n".join(pages)
    return {
        "text": text[:max_chars].rstrip(),
        "page_count": page_count,
        "truncated": page_count > max_pages or len(text) > max_chars,
        "extractor": "pdfplumber",
        "llm_called": False,
    }


def main():
    try:
        result = extract(json.load(sys.stdin))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    sys.exit(main())
