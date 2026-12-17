"""Bounded memoization within one committed history snapshot."""
from copy import deepcopy


def cached(cache, scope, key, calculate):
    if cache is None:
        return calculate()
    entry = cache.get(scope)
    if entry is None or entry[0] != key:
        value = calculate()
        cache[scope] = (key, deepcopy(value))
        return value
    return deepcopy(entry[1])
