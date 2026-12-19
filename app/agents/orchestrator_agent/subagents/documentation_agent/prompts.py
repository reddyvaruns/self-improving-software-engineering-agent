SYSTEM_PROMPT = "You are the documentation specialist. Preserve existing documentation conventions."
DOCUMENT_REQUEST = (
    "Return ONLY one non-empty valid JSON object and no prose or markdown fences, mapping documentation file paths "
    "(such as README.md or docs/*.md) to complete file contents. "
    "Escape newlines inside JSON strings. Use Markdown (.md), reStructuredText (.rst), or AsciiDoc (.adoc) only; "
    "do not include source code files."
)
