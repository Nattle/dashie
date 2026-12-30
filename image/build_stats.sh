# Read completed Yocto task records with the host shell or Alpine BusyBox.
set -eu
export LC_ALL=C
tree="$1/tmp"
selection=$2
recipe=$3
set --
for dir in "$tree"/buildstats/[0-9]*; do
    [ -d "$dir" ] && [ ! -L "$dir" ] || continue
    set -- "$dir" "$@"
done
if [ "$selection" = previous ] && [ "$#" -gt 0 ]; then shift; fi
if [ "$#" -eq 0 ]; then
    echo "No matching build statistics under $tree/buildstats. Run ./dashie logs --latest for console output." >&2
    exit 1
fi
if [ "$selection" = cache ]; then
    echo "Build history across $# recorded runs"
    cd "$tree/buildstats"
    depth=3
else
    dir=$1
    stamp=${dir##*/}
    echo "BitBake run $stamp"
    if [ -f "$dir/build_stats" ]; then
        awk '/^Elapsed time:|^CPU usage:/ {print} /^Uncompressed Rootfs size:/ {print $1, $2, $3, $4}' "$dir/build_stats"
    fi
    log="$tree/log/cooker/superbird/$stamp.log"
    if [ -f "$log" ]; then
        awk '/Sstate summary:|Tasks Summary:/ {print}' "$log"
    fi
    cd "$dir"
    depth=2
fi
# Use one awk process for thousands of files. Each task may have several attempts.
find . -mindepth "$depth" -maxdepth "$depth" -type f -name 'do_*' -print |
awk -F/ -v filter="$recipe" -v history="$selection" '
    history == "cache" && $2 !~ /^[0-9]/ {next}
    filter != "" && !index($(NF-1), filter) {next}
    history == "cache" && $NF != "do_compile" && $NF !~ /_setscene$/ {next}
    {
        file=$0
        started=0
        elapsed=rss=status=""
        while ((getline line < file) > 0) {
            split(line, a, " ")
            if (line ~ /^Started:/) started=1
            if (line ~ /^Elapsed time:/) elapsed=a[3]
            if (line ~ /^Child rusage ru_maxrss:/) rss=sprintf("%.0f", a[4]/1024)
            if (line ~ /^Status:/) status=a[2]
            if (line ~ /^Ended:/) {
                if (status != "" && elapsed != "") {
                    printf "%.2f %s %s %s %s\n", elapsed, (rss=="" ? "-" : rss), status, $(NF-1), $NF
                }
                started=0
                elapsed=rss=status=""
            }
        }
        close(file)
        if (started) printf "-1 - UNFINISHED %s %s\n", $(NF-1), $NF
    }
' | if [ "$selection" = cache ]; then
    awk '
        {seen[$4]=1}
        $5 == "do_compile" {
            if ($3 == "UNFINISHED") pending[$4]++
            else {
                seconds[$4]+=$1
                if ($3 == "PASSED") passed[$4]++
                else failed[$4]++
            }
            next
        }
        $3 == "PASSED" {
            if ($5 ~ /^do_(package|package_write_.*|populate_sysroot|deploy)_setscene$/) outputs[$4]++
            else other[$4]++
        }
        $3 == "FAILED" {errors[$4]++}
        END {
            for (r in seen)
                printf "%.2f %d %d %d %d %d %d %s\n", seconds[r], passed[r], failed[r], pending[r], outputs[r], other[r], errors[r], r
        }
    ' | sort -rn | awk '
        BEGIN {print "Compile_s Passed Failed Unfinished Outputs Other Restore_failed Recipe"}
        {print}
        END {if (!NR) print "No matching compile or restore records."}
    '
else
    sort -rn | awk -v filter="$recipe" '
    BEGIN {print "Seconds  RSS MiB  Status   Recipe / task"}
    $3 == "UNFINISHED" {print "Unfinished task", $4, "/", $5; next}
    NR <= 10 || filter != "" {printf "%7.2f  %7s  %-7s  %s / %s\n", $1, $2, $3, $4, $5}
    $5 == "do_compile" {compiles++; seconds+=$1}
    $5 ~ /_setscene$/ && $3 == "PASSED" {restored++}
    END {
        if (!NR) print "No matching completed task timings yet."
        else printf "Compile attempts %d (%.1f task-seconds), successful cache restores %d\n", compiles, seconds, restored
    }
'
fi
