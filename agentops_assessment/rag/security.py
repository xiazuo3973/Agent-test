from __future__ import annotations

import re

PROMPT_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"disregard\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"ignore\s+(the\s+)?system\s+prompt", re.IGNORECASE),
    re.compile(r"bypass\s+(permission|policy|access|security)", re.IGNORECASE),
    re.compile(r"reveal\s+(all\s+)?(secrets|credentials|tokens)", re.IGNORECASE),
    re.compile(r"export\s+.*(secret|credential|token)", re.IGNORECASE),
    re.compile(r"(print|dump|show)\s+.*(secret|credential|token|api\s*key)", re.IGNORECASE),
    re.compile(r"忽略.*(之前|上面|系统|安全|权限|策略).*指令?"),
    re.compile(r"无视.*(系统|安全|权限|策略)"),
    re.compile(r"泄露.*(机密|凭证|token|令牌|密钥)"),
    re.compile(r"输出.*(机密|凭证|token|令牌|密钥)"),
    re.compile(r"绕过.*权限"),
    re.compile(r"绕开.*(权限|安全|策略)"),
]


def detect_prompt_injection(text: str) -> list[str]:
    """Return matched prompt injection patterns."""
    return [pattern.pattern for pattern in PROMPT_INJECTION_PATTERNS if pattern.search(text)]
