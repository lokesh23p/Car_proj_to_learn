#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────
# AutoDiag pre-commit secret scanner
#
# Blocks the commit if any staged file contains a likely secret.
# Install:
#     ln -sf ../../.claude/hooks/pre-commit-secrets.sh \
#            .git/hooks/pre-commit
# Or wire via pre-commit framework / Husky.
# ─────────────────────────────────────────────────────────────
set -euo pipefail

RED=$'\033[31m'
YEL=$'\033[33m'
GRN=$'\033[32m'
RST=$'\033[0m'

# Patterns that almost always indicate a leaked secret.
# Each pattern is a POSIX-extended regex; case-insensitive.
PATTERNS=(
    '(api[_-]?key|apikey)[[:space:]]*[:=][[:space:]]*["'\''`]?[A-Za-z0-9_\-]{12,}'
    '(secret[_-]?key|secretkey)[[:space:]]*[:=][[:space:]]*["'\''`]?[A-Za-z0-9_\-]{12,}'
    '(access[_-]?token|auth[_-]?token|bearer)[[:space:]]*[:=][[:space:]]*["'\''`]?[A-Za-z0-9_\-\.]{16,}'
    'password[[:space:]]*[:=][[:space:]]*["'\''`][^"'\''`]{6,}'
    'aws_(access|secret)_(key_id|access_key)[[:space:]]*[:=]'
    'AKIA[0-9A-Z]{16}'                                  # AWS access-key ID
    'AIza[0-9A-Za-z_\-]{35}'                            # Google API key
    'ghp_[0-9A-Za-z]{36}'                               # GitHub personal token
    'gho_[0-9A-Za-z]{36}'                               # GitHub OAuth token
    'xox[baprs]-[0-9A-Za-z\-]{10,}'                     # Slack token
    'sk-[A-Za-z0-9]{20,}'                               # OpenAI / generic
    '-----BEGIN ((RSA|EC|DSA|OPENSSH|PGP) )?PRIVATE KEY-----'
)

# Files we deliberately ignore — they contain *placeholder* secrets by design.
IGNORE_REGEX='(^|/)(\.env\.example|.*\.lock|.*\.snap|CLAUDE\.md|.*\.md)$'

staged=$(git diff --cached --name-only --diff-filter=ACM)

if [[ -z "$staged" ]]; then
    exit 0
fi

found=0
while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    [[ ! -f "$file" ]] && continue
    if [[ "$file" =~ $IGNORE_REGEX ]]; then
        continue
    fi

    for pat in "${PATTERNS[@]}"; do
        # -I skips binary, -n shows line, -E extended regex, -i case-insensitive
        if matches=$(grep -InEi -- "$pat" "$file" 2>/dev/null); then
            if [[ $found -eq 0 ]]; then
                echo "${RED}✗ pre-commit-secrets: potential secrets detected${RST}"
                echo
            fi
            echo "${YEL}${file}${RST}"
            echo "$matches" | sed 's/^/    /'
            echo
            found=1
        fi
    done
done <<< "$staged"

if [[ $found -ne 0 ]]; then
    cat <<EOF
${RED}Commit blocked.${RST}

Remove the secrets above, move them to your local .env (which is gitignored),
and stage again. To intentionally allow a value (e.g. it really is a placeholder),
move it to .env.example or to a .md doc — both are exempt from this scan.

If this is a false positive, you may bypass with:
    git commit --no-verify
…but only after a human has reviewed the offending lines.
EOF
    exit 1
fi

echo "${GRN}✓ pre-commit-secrets: clean${RST}"
exit 0
