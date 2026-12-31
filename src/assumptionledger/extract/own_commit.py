"""What a command commits itself, before the push (or merge) further along in it.

``git add index.html && git commit -m time && git push`` starts in a dirty tree and has a
clean one by the time of the push. This module reads such a command and says what its own
commit takes, so that ``git_clean`` can look for what is left behind instead.

It answers "nothing" rather than guess, because a wrong "that will be committed" hides work
that really is left behind. So it only follows a chain of ``&&``, where the push runs only
if the commit worked, and it gives up on whatever it does not know by name: another command
between the ``git add`` and the push, another folder, a wildcard, a variable. A command in
front of the ``git add`` may have written files, so after one only ``git add .`` or ``-A``
counts.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping
from typing import Any

_SEPARATORS = ";&|()<>\n"
#: Git commands that change neither the files nor what is staged.
_HARMLESS = frozenset({"diff", "fetch", "log", "push", "status"})
_SOMETHING_ELSE = ["?"]
_NEW_BRANCH = (["checkout", "-b"], ["switch", "-c"])
_COMMIT_FLAGS = frozenset(
    {"--all", "--amend", "--no-edit", "--no-verify", "--quiet", "--signoff", "--verbose"}
)
#: ``-a``, ``-qs``, ``-m``, ``-am``: letters that may be joined, then maybe the message.
_COMMIT_LETTERS = re.compile(r"-(?P<flags>[anqsv]*)(?P<m>m(?P<message>.*))?", re.DOTALL)
#: What the shell or git would read as something other than one plain path.
_NOT_A_PLAIN_PATH = re.compile(r"[*?\[\]{}$`~#\\]|^:")

#: The usual way to write a long message. It only prints; any other ``$( )`` may write files.
_QUOTED_MESSAGE = re.compile(r"\$\(cat <<'(?P<end>\w+)'\n(?:(?!(?P=end)\n).*\n)*(?P=end)\n[ \t]*\)")

_FOLDER_ARGUMENTS = frozenset({"cwd", "dir", "directory", "workdir", "working_directory"})
_CHANGES_FOLDER = re.compile(r"(?:^|[;&|(\n])\s*(?:cd|pushd|popd)\b")


def moves_elsewhere(arguments: Mapping[str, str]) -> bool:
    """Whether a step may run, or leave its shell, in a folder other than the checked one.

    ``git add .`` means another set of files there.
    """
    return any(
        name.lower() in _FOLDER_ARGUMENTS or _CHANGES_FOLDER.search(value)
        for name, value in arguments.items()
    )


def committed_before(prefix: str) -> dict[str, Any] | None:
    """What the commits in ``prefix`` take, or ``None`` if there is none to vouch for.

    ``prefix`` is the part of a command in front of the push. The answer is the
    ``own_commit`` config of the ``git_clean`` verifier: the ``paths`` that are added, and
    ``tracked`` if every change to a tracked file goes in. What is staged already always does.
    """
    chain = _chain(prefix)
    if chain is None:
        return None

    paths: list[str] = []
    tracked = False
    committed: dict[str, Any] | None = None
    files_may_be_new = False
    for words in chain:
        if words[0] != "git":
            if paths or tracked or committed:
                return None
            files_may_be_new = True
        elif words[1] == "add":
            added = _added_paths(words[2:])
            if added is None:
                return None
            paths += added["paths"]
            tracked = tracked or added["tracked"]
        elif words[1] == "commit":
            takes_tracked = _commit_takes_tracked(words[2:])
            if takes_tracked is None:
                return None
            if files_may_be_new and not {":/", "."} & set(paths):
                return None
            committed = committed or {"paths": [], "tracked": False}
            committed["paths"] += paths
            committed["tracked"] = committed["tracked"] or tracked or takes_tracked
            paths, tracked = [], False
    return committed


def _chain(prefix: str) -> list[list[str]] | None:
    """The commands joined to the push by ``&&``, or ``None`` if anything is unclear."""
    lexer = shlex.shlex(prefix.replace("\\\n", ""), posix=True, punctuation_chars=_SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:  # an open quote: this push is inside a string
        return None
    if any(token.startswith("#") for token in tokens):  # maybe a comment: the rest never runs
        return None

    chain: list[list[str]] = []
    words: list[str] = []
    may_be_skipped = False
    for token in tokens:
        if not set(token) <= set(_SEPARATORS):
            words.append(token)
            continue
        if not token.strip("\n") and not words:
            continue  # a line break after "&&" or "||"
        if words and not _is_understood(words):
            return None
        if token.strip("\n") == "&&" and words:
            chain.append(words)
        else:
            if set(token) & set("|&") and words[:2] in (["git", "add"], ["git", "commit"]):
                return None  # it runs beside the next command, or in place of it
            wrote = ">" in token or any(w[0] != "git" for w in [*chain, words or ["git"]])
            chain = [_SOMETHING_ELSE] if wrote else []
            # In "a || b && push" the push also runs when b did not.
            may_be_skipped = "||" in token
        words = []
    # Words after the last "&&" stand in front of the push itself, like "sudo".
    return None if words or may_be_skipped else chain


def _is_understood(words: list[str]) -> bool:
    """Whether this command can neither unstage, nor move to another folder, unseen."""
    if any(w in {"cd", "pushd", "popd"} or w.startswith("GIT_") for w in words):
        return False
    if not any(w == "git" or w.endswith("/git") for w in words):
        return True
    if words[0] != "git" or len(words) < 2:
        return False
    if any(re.search(r"\$\(|`", _QUOTED_MESSAGE.sub("", w)) for w in words):
        return False
    if words[1:3] in _NEW_BRANCH:
        return len(words) == 4
    if words[1] in _HARMLESS and any(w.startswith("--ou") for w in words):
        return False  # --output, which git also takes cut short, writes a file
    return words[1] in _HARMLESS or words[1] in {"add", "commit"}


def _added_paths(arguments: list[str]) -> dict[str, Any] | None:
    """What a ``git add`` stages; ``None`` if it has anything we do not know."""
    paths: list[str] = []
    options: set[str] = set()
    for argument in arguments:
        if argument in {"-A", "--all", "-u", "--update", "-v", "--verbose", "--"}:
            options.add(argument)
        elif argument.startswith("-") or not argument or _NOT_A_PLAIN_PATH.search(argument):
            return None
        else:
            paths.append(argument)
    if options & {"-u", "--update"}:
        return None if paths or options & {"-A", "--all"} else {"paths": [], "tracked": True}
    if not paths and options & {"-A", "--all"}:
        paths = [":/"]  # git's own way to write "from the top of the repository"
    return {"paths": paths, "tracked": False}


def _commit_takes_tracked(arguments: list[str]) -> bool | None:
    """Whether a ``git commit`` has ``-a``; ``None`` if it has anything we do not know."""
    takes_tracked = False
    rest = iter(arguments)
    for argument in rest:
        letters = _COMMIT_LETTERS.fullmatch(argument)
        if argument in _COMMIT_FLAGS:
            takes_tracked = takes_tracked or argument == "--all"
        elif argument == "--message":
            next(rest, None)
        elif argument.startswith("--message="):
            continue
        elif letters is None or argument == "-":
            return None
        else:
            takes_tracked = takes_tracked or "a" in letters["flags"]
            if letters["m"] == "m":
                next(rest, None)
    return takes_tracked
