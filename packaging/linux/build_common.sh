# Shared helpers for the Linux packaging scripts.
# Sourced by install.sh, uninstall.sh, build_deb.sh and build_appimage.sh;
# it does not run anything on its own.

die() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

find_repo_root() {
    start=${1:-$PWD}
    if [ -n "${FORMULARLY_REPO:-}" ]; then
        repo=$FORMULARLY_REPO
        if [ -f "$repo/Cargo.toml" ] && [ -f "$repo/native/crates/formularly-core/src/lib.rs" ] && [ -f "$repo/app/index.html" ]; then
            (CDPATH='' cd -- "$repo" && pwd -P)
            return 0
        fi
        printf 'FORMULARLY_REPO does not look like a Formularly checkout: %s\n' "$FORMULARLY_REPO" >&2
        return 1
    fi
    dir=$start
    while [ -n "$dir" ] && [ "$dir" != "/" ]; do
        if [ -f "$dir/Cargo.toml" ] && [ -f "$dir/native/crates/formularly-core/src/lib.rs" ] && [ -f "$dir/app/index.html" ]; then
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
    case $version in
        ''|*[!0-9A-Za-z.+~-]*)
            printf 'Invalid product version: %s\n' "$version" >&2
            return 1
            ;;
        [0-9]*) ;;
        *)
            printf 'Product version must start with a digit: %s\n' "$version" >&2
            return 1
            ;;
    esac
}

host_debian_arch() {
    arch=$(uname -m 2>/dev/null || printf unknown)
    case $arch in
        x86_64|amd64) printf 'amd64\n' ;;
        aarch64|arm64) printf 'arm64\n' ;;
        armv7l|armhf) printf 'armhf\n' ;;
        i386|i686) printf 'i386\n' ;;
        *) printf '%s\n' "$arch" ;;
    esac
}

validate_elf_binary() {
    binary=$1
    expected=${2:-}
    who=${3:-formularly}
    if [ ! -f "$binary" ] || [ ! -r "$binary" ]; then
        printf '%s: cannot read executable: %s\n' "$who" "$binary" >&2
        return 1
    fi
    if ! command -v od >/dev/null 2>&1; then
        printf '%s: od is needed to inspect %s\n' "$who" "$binary" >&2
        return 1
    fi
    header=$(od -An -tu1 -N 20 "$binary" 2>/dev/null || true)
    set -- $header
    if [ $# -lt 4 ] || [ "$1" != 127 ] || [ "$2" != 69 ] || [ "$3" != 76 ] || [ "$4" != 70 ]; then
        if [ $# -ge 2 ] && [ "$1" = 77 ] && [ "$2" = 90 ]; then
            printf '%s: %s is a Windows executable, not a Linux ELF executable\n' "$who" "$binary" >&2
        else
            printf '%s: %s is not a Linux ELF executable\n' "$who" "$binary" >&2
        fi
        return 1
    fi
    if [ $# -lt 20 ]; then
        printf '%s: %s is too short to be a Linux executable\n' "$who" "$binary" >&2
        return 1
    fi
    class=$5
    data=$6
    machine=$(( ${19} + ${20} * 256 ))
    if [ "$data" = 2 ]; then
        machine=$(( ${19} * 256 + ${20} ))
    fi
    if [ "$class" != 1 ] && [ "$class" != 2 ]; then
        printf '%s: %s has an unknown ELF class\n' "$who" "$binary" >&2
        return 1
    fi
    if [ "$data" != 1 ] && [ "$data" != 2 ]; then
        printf '%s: %s has an unknown ELF byte order\n' "$who" "$binary" >&2
        return 1
    fi
    case $expected in
        ''|all) want_name="" ; want_machine="" ; want_class="" ;;
        amd64|x86_64) want_name=x86_64 ; want_machine=62 ; want_class=2 ;;
        arm64|aarch64) want_name=aarch64 ; want_machine=183 ; want_class=2 ;;
        armhf|armv7l|armv7) want_name=arm ; want_machine=40 ; want_class=1 ;;
        i386|i686|x86) want_name=x86 ; want_machine=3 ; want_class=1 ;;
        *) want_name=$expected ; want_machine="" ; want_class="" ;;
    esac
    if [ -n "$want_class" ] && [ "$class" != "$want_class" ]; then
        if [ "$class" = 1 ]; then bits=32; else bits=64; fi
        printf '%s: %s is a %s-bit ELF executable, expected %s\n' "$who" "$binary" "$bits" "$want_name" >&2
        return 1
    fi
    if [ -n "$want_machine" ] && [ "$machine" != "$want_machine" ]; then
        printf '%s: %s is built for ELF machine %s, expected %s (%s)\n' "$who" "$binary" "$machine" "$want_name" "$want_machine" >&2
        return 1
    fi
    return 0
}

required_glibc_version() {
    binary=$1
    who=${2:-formularly}
    versions=""
    if command -v readelf >/dev/null 2>&1; then
        versions=$(LC_ALL=C readelf -V "$binary" 2>/dev/null | sed -n 's/.*Name: GLIBC_\([0-9][0-9.]*\).*/\1/p')
    fi
    if [ -z "$versions" ] && command -v objdump >/dev/null 2>&1; then
        versions=$(LC_ALL=C objdump -T "$binary" 2>/dev/null | sed -n 's/.*GLIBC_\([0-9][0-9.]*\).*/\1/p')
    fi
    if [ -z "$versions" ]; then
        printf '%s: cannot read the GLIBC symbol versions of %s; install binutils so readelf or objdump is available\n' "$who" "$binary" >&2
        return 1
    fi
    version=$(printf '%s\n' "$versions" | sed '/^$/d' | sort -V | tail -n 1)
    if [ -z "$version" ]; then
        printf '%s: no GLIBC symbol versions found in %s\n' "$who" "$binary" >&2
        return 1
    fi
    printf '%s\n' "$version"
}

resolve_binary() {
    repo=$1
    explicit=${2:-${FORMULARLY_BINARY:-}}
    if [ -n "$explicit" ]; then
        case $explicit in
            /*) ;;
            *) explicit="$PWD/$explicit" ;;
        esac
        if [ -f "$explicit" ] && [ -x "$explicit" ]; then
            printf '%s\n' "$explicit"
            return 0
        fi
        printf 'Binary not found or not executable: %s\n' "$explicit" >&2
        return 1
    fi
    if [ -n "${CARGO_TARGET_DIR:-}" ]; then
        case $CARGO_TARGET_DIR in
            /*) candidate="$CARGO_TARGET_DIR/release/formularly" ;;
            *) candidate="$repo/$CARGO_TARGET_DIR/release/formularly" ;;
        esac
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    fi
    for candidate in \
        "$repo/target/release/formularly" \
        "$repo/native/target/release/formularly"; do
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

build_binary() {
    repo=$1
    if ! command -v cargo >/dev/null 2>&1; then
        printf 'No prebuilt formularly executable was found and cargo is not installed.\n' >&2
        printf 'Build it with: cargo build --release -p formularly-cli\n' >&2
        return 1
    fi
    (cd "$repo" && cargo build --release -p formularly-cli >&2)
}

ensure_binary() {
    repo=$1
    explicit=${2:-}
    if binary=$(resolve_binary "$repo" "$explicit"); then
        printf '%s\n' "$binary"
        return 0
    fi
    if [ -n "$explicit" ] || [ -n "${FORMULARLY_BINARY:-}" ]; then
        return 1
    fi
    build_binary "$repo" || return 1
    if binary=$(resolve_binary "$repo" ""); then
        printf '%s\n' "$binary"
        return 0
    fi
    printf 'cargo finished but no release formularly executable was found.\n' >&2
    return 1
}

resolve_window_binary() {
    repo=$1
    explicit=${2:-${FORMULARLY_WINDOW_BINARY:-}}
    main_binary=${3:-}
    if [ -n "$explicit" ]; then
        case $explicit in
            /*) candidate=$explicit ;;
            *) candidate=$PWD/$explicit ;;
        esac
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
        printf 'Window program not found or not executable: %s\n' "$explicit" >&2
        return 1
    fi
    if [ -n "$main_binary" ]; then
        sibling="$(dirname -- "$main_binary")/formularly-window"
        if [ -f "$sibling" ] && [ -x "$sibling" ]; then
            printf '%s\n' "$sibling"
            return 0
        fi
    fi
    if [ -n "${CARGO_TARGET_DIR:-}" ]; then
        case $CARGO_TARGET_DIR in
            /*) candidate="$CARGO_TARGET_DIR/release/formularly-window" ;;
            *) candidate="$repo/$CARGO_TARGET_DIR/release/formularly-window" ;;
        esac
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    fi
    for candidate in \
        "$repo/target/release/formularly-window" \
        "$repo/native/target/release/formularly-window" \
        "$repo/target/debug/formularly-window" \
        "$repo/native/target/debug/formularly-window"; do
        if [ -f "$candidate" ] && [ -x "$candidate" ]; then
            printf '%s\n' "$candidate"
            return 0
        fi
    done
    return 1
}

build_window_binary() {
    repo=$1
    if ! command -v cargo >/dev/null 2>&1; then
        printf 'No prebuilt formularly-window executable was found and cargo is not installed.\n' >&2
        printf 'Build it with: cargo build --release -p formularly-window\n' >&2
        return 1
    fi
    (cd "$repo" && cargo build --release -p formularly-window >&2)
}

ensure_window_binary() {
    repo=$1
    explicit=${2:-}
    main_binary=${3:-}
    if binary=$(resolve_window_binary "$repo" "$explicit" "$main_binary"); then
        printf '%s\n' "$binary"
        return 0
    fi
    if [ -n "$explicit" ] || [ -n "${FORMULARLY_WINDOW_BINARY:-}" ]; then
        return 1
    fi
    if [ -d "$repo/native/crates/formularly-window" ] && command -v cargo >/dev/null 2>&1; then
        build_window_binary "$repo" || return 1
        if binary=$(resolve_window_binary "$repo" "" "$main_binary"); then
            printf '%s\n' "$binary"
            return 0
        fi
    fi
    printf 'The Formularly window program (formularly-window) was not found. Pass --window-binary FILE or build it with cargo build --release -p formularly-window.\n' >&2
    return 1
}

copy_runtime_tree() {
    repo=$1
    destination=$2
    rm -rf -- "$destination"
    mkdir -p "$destination"
    for part in app data office examples; do
        if [ ! -d "$repo/$part" ]; then
            printf 'Missing application directory: %s\n' "$repo/$part" >&2
            return 1
        fi
        (
            cd "$repo" || exit 1
            tar -cf - \
                --exclude='__pycache__' \
                --exclude='*.pyc' \
                --exclude='*.pyo' \
                --exclude='.DS_Store' \
                --exclude='node_modules' \
                --exclude='.git' \
                "$part"
        ) | (cd "$destination" && tar -xf -)
    done
    for doc in LICENSE README.md THIRD_PARTY_NOTICES.md; do
        if [ -f "$repo/$doc" ]; then
            install -m 644 "$repo/$doc" "$destination/$doc"
        fi
    done
    chmod -R a+rX "$destination"
}

replace_placeholder() {
    template=$1
    output=$2
    placeholder=$3
    value=$4
    [ -f "$template" ] || die "Template not found: $template"
    grep -Fq -- "$placeholder" "$template" || die "$template has no $placeholder placeholder"
    mkdir -p "$(dirname -- "$output")"
    PLACEHOLDER=$placeholder VALUE=$value awk '
        BEGIN {
            ph = ENVIRON["PLACEHOLDER"]
            val = ENVIRON["VALUE"]
        }
        {
            line = $0
            out = ""
            while ((i = index(line, ph)) > 0) {
                out = out substr(line, 1, i - 1) val
                line = substr(line, i + length(ph))
            }
            print out line
        }
    ' "$template" > "$output.tmp.$$"
    mv -f "$output.tmp.$$" "$output"
}

desktop_escape() {
    escaped=$(printf '%s' "$1" | sed \
        -e 's/\\/\\\\/g' \
        -e 's/"/\\"/g' \
        -e 's/`/\\`/g' \
        -e 's/\$/\\$/g')
    tab=$(printf '\t')
    case $escaped in
        *" "*|*"$tab"*|*'"'*|*"'"*|*'\'*|*'>'*|*'<'*|*'~'*|*'|'*|*'&'*|*';'*|*'$'*|*'*'*|*'?'*|*'#'*|*'`'*|*'('*|*')'*)
            escaped="\"$escaped\""
            ;;
    esac
    printf '%s' "$escaped"
}

render_desktop() {
    template=$1
    output=$2
    executable=$3
    escaped=$(desktop_escape "$executable")
    replace_placeholder "$template" "$output" '@EXEC@' "$escaped"
}

render_metainfo() {
    template=$1
    output=$2
    version=$3
    replace_placeholder "$template" "$output" '@VERSION@' "$version"
}

render_manpage() {
    template=$1
    output=$2
    version=$3
    replace_placeholder "$template" "$output" '@VERSION@' "$version"
}

render_control() {
    template=$1
    output=$2
    version=$3
    arch=$4
    installed_size=$5
    libc_version=${6:-2.31}
    [ -f "$template" ] || die "Template not found: $template"
    mkdir -p "$(dirname -- "$output")"
    VERSION=$version ARCH=$arch INSTALLED_SIZE=$installed_size LIBC_VERSION=$libc_version awk '
        BEGIN {
            version = ENVIRON["VERSION"]
            arch = ENVIRON["ARCH"]
            size = ENVIRON["INSTALLED_SIZE"]
            libc = ENVIRON["LIBC_VERSION"]
        }
        {
            line = $0
            gsub(/@VERSION@/, version, line)
            gsub(/@ARCH@/, arch, line)
            gsub(/@INSTALLED_SIZE@/, size, line)
            gsub(/@LIBC6_VERSION@/, libc, line)
            print line
        }
    ' "$template" > "$output.tmp.$$"
    if grep -Eq '@[A-Z0-9_]+@' "$output.tmp.$$"; then
        rm -f "$output.tmp.$$"
        die "unresolved placeholder in $template"
    fi
    mv -f "$output.tmp.$$" "$output"
}
