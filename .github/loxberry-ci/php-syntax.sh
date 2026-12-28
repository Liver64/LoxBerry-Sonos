#!/usr/bin/env bash
# Check the syntax of every PHP file of the plugin with the given PHP version.
set -euo pipefail

version=$1
log=$(mktemp)
result=0
docker run --rm --volume "$PWD:/src:ro" --workdir /src "php:$version-cli" sh -c \
    'find . -name "*.php" -not -path "./.git/*" -print0 | xargs -0 -n 1 -P 4 php -l' > "$log" 2>&1 || result=$?

checked=$(grep -c '^No syntax errors detected' "$log" || true)
total=$(find . -name '*.php' -not -path './.git/*' | wc -l)
grep -vE '^No syntax errors detected|^$' "$log" || true
printf 'PHP %s: %s of %s files are valid\n' "$version" "$checked" "$total" | tee -a "$GITHUB_STEP_SUMMARY"
[ "$result" -eq 0 ] && [ "$checked" -eq "$total" ]
