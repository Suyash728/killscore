# The README's demo: `vhs demo/demo.tape` from the repository root writes demo/demo.gif.
# VHS sizes the terminal in pixels; 1100x640 at FontSize 16 is about 100 columns x 30 rows.
Output demo/demo.gif

Require uvx
Require git

Set Shell bash
Set FontSize 16
Set Width 1100
Set Height 640
Set Padding 20
Set TypingSpeed 40ms

# Hidden setup. Until killscore is on PyPI, `uvx killscore` falls back to this checkout
# (same code, same output); once it is published, the real `uvx killscore` runs.
Hide
Type `uvx() { if [ "$1" = killscore ] && ! command uvx killscore --version >/dev/null 2>&1; then shift; uv run --quiet killscore "$@"; else command uvx "$@"; fi; }`
Enter
Type "alias killscore='uvx killscore' && export PS1='$ ' && clear"
Enter
Sleep 2s
Show

# A deliberately broken fixture: fail-open defaults, a gate that falls through to True.
Type "uvx killscore audit tests/fixtures/failopen-dirty --no-save"
Sleep 400ms
Enter
Sleep 8s

# The same checks, judging only what this branch changed.
Type "clear && killscore audit . --changed-since origin/master"
Sleep 400ms
Enter
Sleep 8s
