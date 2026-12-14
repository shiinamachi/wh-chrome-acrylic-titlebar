"""Reads the chrome.dll symbol names that the mod asks Windhawk for."""

from __future__ import annotations

import re

HOOKS_BLOCK = re.compile(
    r'WindhawkUtils::SYMBOL_HOOK\s+chromeDllHooks\[\]\s*=\s*\{(.*?)\n\s*\};',
    re.DOTALL)
SYMBOL_STRING = re.compile(r'\{\s*L"([^"\\]+)"\s*\}')
# A table entry and the address slot that it fills.
SYMBOL_SLOT = re.compile(
    r'\{\s*\{\s*L"([^"\\]+)"\s*\}\s*,\s*&address\[(\w+)\]')
# A hook on the function in an address slot.
HOOKED_SLOT = re.compile(
    r'SetFunctionHook\(\s*reinterpret_cast<[^>]*>\(\s*address\[(\w+)\]\s*\)')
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


def hooked_symbols_from_mod_source(source: str) -> set[str]:
    """Returns the names in the `chromeDllHooks` table whose address the
    mod passes to `WindhawkUtils::SetFunctionHook`."""
    block = HOOKS_BLOCK.search(source)
    if not block:
        raise ValueError('chromeDllHooks table not found')
    slots = {slot: name for name, slot in
             SYMBOL_SLOT.findall(LINE_COMMENT.sub('', block.group(1)))}
    hooked = set()
    for slot in HOOKED_SLOT.findall(LINE_COMMENT.sub('', source)):
        if slot not in slots:
            raise ValueError(f'Hooked slot {slot} is not in chromeDllHooks')
        hooked.add(slots[slot])
    return hooked
