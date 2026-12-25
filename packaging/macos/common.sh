# Shared helpers for the macOS packaging scripts.
# Sourced by build_app.sh, sign.sh, notarize.sh, staple.sh, verify.sh and
# register.sh; it does not run anything on its own.

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

formularly_repo_root() {
    start=${1:-$PWD}
    if [ -n "${FORMULARLY_REPO:-}" ]; then
        if [ -f "$FORMULARLY_REPO/Cargo.toml" ] && [ -d "$FORMULARLY_REPO/app" ] &&
           [ -d "$FORMULARLY_REPO/office" ] && [ -d "$FORMULARLY_REPO/data" ] &&
           [ -d "$FORMULARLY_REPO/native/crates" ]; then
            (CDPATH='' cd -- "$FORMULARLY_REPO" && pwd -P)
            return 0
        fi
        printf 'FORMULARLY_REPO does not look like a Formularly checkout: %s\n' "$FORMULARLY_REPO" >&2
        return 1
    fi
    dir=$start
    while [ -n "$dir" ] && [ "$dir" != "/" ]; do
        if [ -f "$dir/Cargo.toml" ] && [ -d "$dir/app" ] && [ -d "$dir/office" ] &&
           [ -d "$dir/data" ] && [ -d "$dir/native/crates" ]; then
            (CDPATH='' cd -- "$dir" && pwd -P)
            return 0
        fi
        dir=$(dirname -- "$dir")
    done
    printf 'Cannot find the Formularly checkout above %s; set FORMULARLY_REPO.\n' "$start" >&2
    return 1
}

product_version() {
    repo=$1
    file="$repo/native/crates/formularly-core/src/lib.rs"
    version=""
    if [ -f "$file" ]; then
        version=$(sed -n 's/^pub const PRODUCT_VERSION: &str = "\([^"]*\)".*/\1/p' "$file" | head -n 1)
    fi
    if [ -z "$version" ]; then
        printf 'Cannot read PRODUCT_VERSION from %s\n' "$file" >&2
        return 1
    fi
    printf '%s\n' "$version"
}

validate_version() {
    version=$1
    case "$version" in
        ''|*[!0-9A-Za-z.+-]*)
            printf 'Invalid product version: %s\n' "$version" >&2
            return 1
            ;;
        [0-9]*) ;;
        *)
            printf 'Product version must start with a digit: %s\n' "$version" >&2
            return 1
            ;;
    esac
    if ! printf '%s\n' "$version" | grep -Eq '^[0-9]+(\.[0-9]+)+$'; then
        printf 'Product version must be dot-separated numbers: %s\n' "$version" >&2
        return 1
    fi
}

xml_escape() {
    printf '%s' "$1" | sed \
        -e 's/&/\&amp;/g' \
        -e 's/</\&lt;/g' \
        -e 's/>/\&gt;/g' \
        -e 's/"/\&quot;/g' \
        -e "s/'/\&apos;/g"
}

replace_placeholder() {
    file=$1
    placeholder=$2
    value=$3
    escaped=$(printf '%s' "$value" | sed -e 's/[\\&|]/\\&/g')
    sed -e "s|${placeholder}|${escaped}|g" "$file" > "$file.tmp"
    mv -f "$file.tmp" "$file"
}

render_plist() {
    template=$1
    output=$2
    version=$3
    bundle_id=$4
    app_name=$5
    executable=$6
    minimum_system=$7
    [ -f "$template" ] || die "Info.plist template not found: $template"
    mkdir -p "$(dirname -- "$output")"
    tmp="$output.tmp.$$"
    cp "$template" "$tmp"
    replace_placeholder "$tmp" '@VERSION@' "$(xml_escape "$version")"
    replace_placeholder "$tmp" '@BUNDLE_ID@' "$(xml_escape "$bundle_id")"
    replace_placeholder "$tmp" '@APP_NAME@' "$(xml_escape "$app_name")"
    replace_placeholder "$tmp" '@EXECUTABLE@' "$(xml_escape "$executable")"
    replace_placeholder "$tmp" '@MINIMUM_SYSTEM@' "$(xml_escape "$minimum_system")"
    if grep -Eq '@[A-Z_]+@' "$tmp"; then
        rm -f "$tmp"
        die "unresolved placeholder in $template"
    fi
    mv -f "$tmp" "$output"
}

plist_lint() {
    file=$1
    if [ -x /usr/bin/plutil ]; then
        /usr/bin/plutil -lint "$file" >/dev/null
    fi
}

quote_arg() {
    value=$1
    case "$value" in
        *[!A-Za-z0-9_@%+=:,./-]*)
            value=$(printf '%s' "$value" | sed "s/'/'\\\\''/g")
            printf "'%s'" "$value"
            ;;
        *)
            printf '%s' "$value"
            ;;
    esac
}

run_cmd() {
    if [ "${DRY_RUN:-0}" -eq 1 ]; then
        printf '+'
        for arg in "$@"; do
            printf ' '
            quote_arg "$arg"
        done
        printf '\n'
        return 0
    fi
    "$@"
}

require_tool() {
    if [ "${DRY_RUN:-0}" -eq 1 ]; then
        return 0
    fi
    if ! command -v "$1" >/dev/null 2>&1; then
        die "$1 was not found; run this command on macOS with Xcode command line tools installed"
    fi
}

copy_tree() {
    src=$1
    dst=$2
    [ -d "$src" ] || die "Missing application directory: $src"
    mkdir -p "$dst"
    (
        cd "$src" || exit 1
        tar -cf - \
            --exclude='.DS_Store' \
            --exclude='__pycache__' \
            --exclude='*.pyc' \
            --exclude='*.pyo' \
            --exclude='.work' \
            --exclude='node_modules' \
            .
    ) | (cd "$dst" && tar -xf -)
    chmod -R a+rX "$dst"
}
