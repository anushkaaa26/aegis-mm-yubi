#!/usr/bin/env bash
# Freeze a verified submission:
#   gates -> docs -> commit -> fresh-clone run -> record SHA in a child commit -> tag -> push
# Run `make bench && make run` first so the result files exist.
set -euo pipefail
cd "$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
REMOTE="${REMOTE:-https://github.com/anushkaaa26/aegis-mm-yubi.git}"

[ -d .git ] || git init -q
for p in .venv/ __pycache__/ .pytest_cache/ .mypy_cache/ .ruff_cache/ .hypothesis/ report/ .env; do
  grep -qxF "$p" .gitignore 2>/dev/null || echo "$p" >> .gitignore
done

make lint test
python3 scripts/render_docs.py --gates lint,test
git add -A
git commit -qm "AEGIS-MM: submission build"
git branch -M main
SHA=$(git rev-parse HEAD)

# A commit cannot contain its own hash, so the SHA is recorded in a child commit.
# Verify the frozen commit builds and runs offline from a clean clone first.
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
git clone -q . "$tmp"
git -C "$tmp" checkout -q "$SHA"
make -C "$tmp" run

python3 scripts/render_docs.py --gates lint,test,fresh --sha "$SHA"
git add -A
git commit -qm "docs: record target commit $SHA"

changed=$(git diff --name-only "$SHA" HEAD | sort | tr '\n' ' ')
[ "$changed" = "SUBMISSION.md docs/CHECKLIST.md " ] || { echo "child commit touched unexpected files: $changed" >&2; exit 1; }

git tag -f submission-v1 "$SHA"
git remote get-url origin >/dev/null 2>&1 || git remote add origin "$REMOTE"
git push -u origin main
git push -f origin submission-v1
echo "Frozen. Submit this SHA: $SHA"
