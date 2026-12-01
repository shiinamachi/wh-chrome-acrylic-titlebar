"""Reads the chrome.dll symbol names that the mod asks Windhawk for."""

from __future__ import annotations

import re

HOOKS_BLOCK = re.compile(
    r'WindhawkUtils::SYMBOL_HOOK\s+chromeDllHooks\[\]\s*=\s*\{(.*?)\n\s*\};',
    re.DOTALL)
SYMBOL_STRING = re.compile(r'\{\s*L"([^"\\]+)"\s*\}')
LINE_COMMENT = re.compile(r'//[^\n]*')


def symbols_from_mod_source(source: str) -> list[str]:
    """Returns the decorated names in the `chromeDllHooks` table, in order.
    Each entry holds a single name."""
    block = HOOKS_BLOCK.search(source)
    if not block:
        raise ValueError('chromeDllHooks table not found')
    entries = LINE_COMMENT.sub('', block.group(1))
    names = SYMBOL_STRING.findall(entries)
    if not names:
        raise ValueError('chromeDllHooks table has no symbols')
    if len(set(names)) != len(names):
        raise ValueError('chromeDllHooks table has duplicate symbols')
    return names
