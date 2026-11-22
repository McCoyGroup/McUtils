"""Refresh generated API references from this McUtils checkout."""

import argparse
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target", default=str(root / "stubs"),
        help="generated output to replace after a successful build (default: %(default)s)",
    )
    args = parser.parse_args(argv)
    target = Path(args.target).expanduser().absolute()
    if target.is_symlink():
        parser.error("--target must be a directory, not a symlink")
    target = target.resolve()
    protected = tuple(p.resolve() for p in (
        root / "McUtils", root / "ci" / "tests", root / ".git", Path(__file__),
    ))
    if any(target == p or target in p.parents or p in target.parents for p in protected):
        parser.error("--target must not overlap source, tests, the build script, or Git metadata")
    if target.exists():
        if not target.is_dir():
            parser.error("--target must be a directory")
        if (target not in (root / "stubs", root / "ci" / "stubs")
                and any(target.iterdir()) and not (target / "LLM.md").is_file()):
            parser.error("an existing nonempty custom --target must contain generated LLM.md")

    import McUtils
    from McUtils.Devutils import atomic_dir
    from McUtils.Docs import (
        DocumentationPackageDispatcher, StubSummaryHandler, ExampleHandler, DocstringsHandler,
    )

    print("McUtils source:", McUtils.__file__)
    with atomic_dir(target) as staging:
        DocumentationPackageDispatcher(
            verbose=True, out_dir=staging,
            tests_directory=str(root / "ci" / "tests"),
            handlers=(StubSummaryHandler, ExampleHandler, DocstringsHandler),
        ).generate_all(McUtils)
    print("Refreshed stubs:", target)


if __name__ == "__main__":
    main()
