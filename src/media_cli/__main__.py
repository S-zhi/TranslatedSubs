import json
import os
import sys
from contextlib import contextmanager, redirect_stderr, redirect_stdout

from .arguments import parse
from .errors import sanitize
from .workspace import locked


@contextmanager
def silence_libraries():
    """Capture native engine diagnostics as well as Python and subprocess output."""
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        saved = {}
        try:
            for descriptor in (1, 2):
                saved[descriptor] = os.dup(descriptor)
                os.dup2(sink.fileno(), descriptor)
            yield
        finally:
            for descriptor, original in saved.items():
                os.dup2(original, descriptor)
                os.close(original)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    stage = (
        argv[0]
        if argv and argv[0] in ("fetch", "vision", "transcribe", "render")
        else None
    )
    result = dict(
        schema_version="1.0",
        ok=False,
        stage=stage,
        status="failed",
        cached=False,
        artifacts=[],
        warnings=[],
        error=None,
    )
    code = 0
    try:
        a = parse(argv)
        from .manifest import execute

        with locked(a.workspace, stage == "fetch") as root, silence_libraries():
            result.update(execute(root, a), ok=True)
    except (Exception, KeyboardInterrupt) as exc:
        err = sanitize(exc)
        code = err.exit_code
        result["error"] = err.payload()
        print(err.code, err.message, file=sys.stderr)
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False))
    elif not code:
        print(result["status"], *result["artifacts"])
    for warning in result["warnings"]:
        print(
            warning,
            "Install with uv sync --extra ocr-rapid or --extra ocr-macos"
            if warning == "ocr_unavailable"
            else "",
            file=sys.stderr,
        )
    return code


if __name__ == "__main__":
    sys.exit(main())
