"""Decide which sources a search should go to.

Every source that receives a search learns what people are looking for.
Sending each search only to the sources likely to help means each provider
sees a smaller part of the app's searches, and fewer calls are made.

The rules are simple and explainable on purpose:
    - Tavily (general web search) is always asked: it is the safety net.
    - Stack Overflow is asked only for programming searches.
    - Wikipedia is skipped for programming searches, unless the search asks
      what something is ("what is a hash map"), where an article helps.
    - A one-word search is ambiguous ("python": the snake or the language?),
      so it goes to every source.

A wrong guess can only lower quality, never leave a search empty, because
Tavily answers every search.
"""

import re

from app.sources.base import SearchSource

# Words that, on their own, almost always mean a programming search.
# Everyday words ("list", "class", "error") and names with another common
# meaning ("java" the island, "rust" the metal, "swift" the bird) are NOT here:
# alone they would wrongly send general searches away from Wikipedia.
# They count only in AMBIGUOUS_NAMES + EVERYDAY_WORDS combinations below.
PROGRAMMING_WORDS = {
    # languages
    "python", "javascript", "typescript", "kotlin", "golang", "c++", "c#",
    "php", "scala", "haskell", "powershell", "sql", "html", "css",
    # frameworks and libraries
    "django", "fastapi", "nextjs", "nodejs", "svelte", "laravel", "dotnet",
    "pandas", "numpy", "pytorch", "tensorflow", "sklearn", "matplotlib",
    "jquery", "tailwind", "pydantic", "sqlalchemy", "asyncio", "graphql",
    # tools and platforms
    "docker", "dockerfile", "kubernetes", "kubectl", "github", "gitlab",
    "npm", "yarn", "conda", "venv", "maven", "gradle", "webpack", "vscode",
    "nginx", "terraform", "postgres", "postgresql", "mysql", "sqlite",
    "mongodb", "oauth", "jwt", "wsl", "ubuntu", "linux",
    # formats and terms programmers search for
    "api", "json", "yaml", "regex", "stacktrace", "traceback", "segfault",
}

# Names that are programming OR something else, and everyday words that are
# programming only when they appear next to one of those names.
AMBIGUOUS_NAMES = r"(java|rust|ruby|swift|react|node|vue|angular|git|redis|spring|rails|flask|express|go)"
EVERYDAY_WORDS = (
    r"(error|errors|install|function|class|list|array|string|loop|import|version|"
    r"code|tutorial|library|module|syntax|exception|compile|package|hook|hooks|app)"
)

PATTERNS = [
    # an ambiguous name next to an everyday programming word: "java string", "react hook"
    rf"\b{AMBIGUOUS_NAMES}\b.*\b{EVERYDAY_WORDS}\b",
    rf"\b{EVERYDAY_WORDS}\b.*\b{AMBIGUOUS_NAMES}\b",
    # how-to questions about a language: "how to sort a list in java"
    rf"\b(how to|how do i)\b.*\b(in|with|using) ({AMBIGUOUS_NAMES}|javascript|typescript|c\+\+|c#|sql)\b",
    # commands: git push, pip install x, npm ERR!
    r"\b(git|pip|npm|curl|ssh|brew|apt) (install|push|pull|clone|commit|merge|rebase|reset|checkout|err)\b",
    # code pasted into the search: obj.method(), func(), ::, ->, =>
    r"\w\.\w+\(", r"\w\(\)", r"::", r"->", r"=>",
    # source files: main.py, app.js, Main.java
    r"\b\w+\.(py|js|ts|jsx|tsx|java|go|rs|cpp|cs|rb|php|sh|ipynb)\b",
    # error names: TypeError, NullPointerException, ModuleNotFoundError
    r"\b[a-z]+(error|exception)\b",
    # snake_case names: read_csv, __init__
    r"\b[a-z]+_[a-z_]+\b",
    # HTTP errors: 404 not found, error 500
    r"\b[45]\d\d (error|not found|bad request|unauthorized|forbidden)\b",
    r"\berror [45]\d\d\b",
    # null pointers and undefined values
    r"\b(null|undefined) (pointer|reference|is not)\b",
]
CODE_PATTERN = re.compile("|".join(PATTERNS))

# camelCase names need the original letter case: getElementById, useEffect
CAMEL_CASE = re.compile(r"\b[a-z]+[A-Z][a-zA-Z]+\b")

# Searches asking what something is: an encyclopedia article helps.
DEFINITION_PATTERN = re.compile(
    r"^(what|who) (is|are|was|were)\b|\bdefinition of\b|\bmeaning of\b|\bdefine\b"
)


def is_programming(query: str) -> bool:
    text = query.lower()
    words = set(re.findall(r"[a-z0-9+#]+", text))
    return (
        bool(words & PROGRAMMING_WORDS)
        or bool(CODE_PATTERN.search(text))
        or bool(CAMEL_CASE.search(query))
    )


def is_definition(query: str) -> bool:
    return bool(DEFINITION_PATTERN.search(query.lower().strip()))


def plan_sources(query: str, sources: list[SearchSource]) -> list[SearchSource]:
    """Return the sources this search should be sent to, in the original order."""
    if len(query.split()) <= 1:
        return sources                          # too short to guess: ask everyone

    skip = set()

    if is_programming(query):
        if not is_definition(query):
            skip.add("wikipedia")
    else:
        skip.add("stackoverflow")

    planned = [source for source in sources if source.name not in skip]

    # Never send a search nowhere: if the rules leave nothing, ask everyone.
    return planned or sources