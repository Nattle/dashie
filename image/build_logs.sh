# Read BitBake's timestamped console logs on Linux or inside the macOS build volume.
set -eu
export LC_ALL=C
tree="$1/tmp"
dir="$tree/log/cooker/superbird"
# Prepend each timestamp to search newest first, excluding console-latest.log.
selection=$2
view=$3
set --
for file in "$dir"/[0-9]*.log; do
    if [ -f "$file" ] && [ ! -L "$file" ]; then
        set -- "$file" "$@"
    fi
done
if [ "$#" -eq 0 ]; then
    echo "No BitBake console logs found in $dir" >&2
    exit 1
fi
log=$1
if [ "$selection" != latest ]; then
    if [ "$selection" = previous ]; then log=; fi
    for file do
        if grep -qE '^ERROR:|Tasks Summary:.* [1-9][0-9]* failed\.' "$file"; then
            if [ "$selection" = previous ]; then
                selection=failed
                continue
            fi
            log=$file
            break
        fi
    done
fi
if [ -z "$log" ]; then
    echo "No earlier BitBake log with errors found." >&2
    exit 1
fi
echo "BitBake console log: $log" >&2
if [ "$view" = full ]; then
    cat "$log"
else
    awk '
        /^NOTE: Running task [0-9]+ of / {
            started++
            if (/:do_compile\)/) compiled++
            last=$0
        }
        /^WARNING:.*(hash equivalence|BB_HASHSERVE_UPSTREAM|sstate mirror)/ { print; found=1 }
        /^ERROR:|^Summary:|Tasks Summary:|Sstate summary:|No space left on device|^\| (tar|xz):/ {
            print; found=1
            if (/Tasks Summary:/) done=1
        }
        END {
            if (started) {
                print "Task starts logged: " started " (do_compile: " (compiled+0) ")"
                if (!done) print last
            } else if (!found) print "No errors or task summary yet. Use --full for details."
        }
    ' "$log"
fi

if [ "$view" = tasks ]; then
    # Linux container paths may differ from host paths. Only inspect numbered
    # task logs under this build's work tree, never arbitrary paths from a log.
    work=$(realpath "$tree/work") || exit 1
    sed -n 's|^ERROR: Logfile of failure stored in: .*/tmp/work/||p' "$log" |
    while IFS= read -r relative; do
        case "$relative" in
            ../*|*/../*|/*) continue ;;
            */temp/log.do_*.[0-9]*) ;;
            *) continue ;;
        esac
        echo "--- $relative"
        task="$work/$relative"
        if [ ! -f "$task" ] || [ -L "$task" ] || [ "$(realpath "$task")" != "$task" ]; then
            echo "Task log unavailable. A later build may have removed it."
            continue
        fi
        awk '
            tolower($0) ~ /error:|failed:|killed|out of memory|no space left|cannot allocate|segmentation fault|undefined reference|bus error|^tar:|^xz:/ {
                if (++hits <= 15) print substr($0, 1, 500)
            }
            { lines[NR % 12] = substr($0, 1, 500) }
            END {
                if (!hits) for (i = (NR > 12 ? NR-11 : 1); i <= NR; i++) print lines[i % 12]
            }
        ' "$task"
    done
fi
