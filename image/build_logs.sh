# Read BitBake's timestamped console logs on Linux or inside the macOS build volume.
set -eu
export LC_ALL=C
dir="$1/tmp/log/cooker/superbird"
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
if [ "$selection" = failed ]; then
    for file do
        if grep -qE '^ERROR:|Tasks Summary:.* [1-9][0-9]* failed\.' "$file"; then
            log=$file
            break
        fi
    done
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
