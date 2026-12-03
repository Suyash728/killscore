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

Hide
Type "alias killscore='uvx killscore' && clear"
Enter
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
