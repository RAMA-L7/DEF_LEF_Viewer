# ==============================================================================
# Synopsys IC Compiler II (ICC2) PnR Checkpoint Hook for DEF/LEF Viewer QA
# ==============================================================================
# Exports a checkpoint DEF (via `write_def`) and handles tech/stdcell/macro LEFs
# (plus optional `write_lef` when generating abstract LEFs in ICC2), then calls
# `def-lef-viewer` in headless mode to generate:
#   - Floorplan PNG snapshot (--export)
#   - JSON metrics & QA report (--summary)
#   - Automated QA pass/fail check (--check [--strict])
#
# Usage (inside an ICC2 Tcl script):
#   source eda_integrations/icc2_hook.tcl
#   dlv_icc2_checkpoint "floorplan"
#
# Environment variables (optional):
#   DLV_BIN          : CLI executable (default: def-lef-viewer)
#   DLV_OUT_DIR      : Output directory (default: reports/dlv)
#   DLV_TECH_LEF     : Technology LEF path(s)
#   DLV_LEF_FILES    : General/stdcell LEF path(s)
#   DLV_MACRO_LEFS   : Hard macro / abstract LEF path(s)
#   DLV_WRITE_LEF    : "1" to also attempt write_lef for block abstract (default: 0)
#   DLV_DEF_VERSION  : DEF version for write_def (default: 5.8)
#   DLV_DEF_INCLUDE  : Sections for write_def -include (optional)
#   DLV_DPI          : PNG export DPI (default: 300)
#   DLV_STRICT       : "1" to treat WARNINGs as failures (default: 0)
#   DLV_SHOW_OBS     : "1" to render macro OBS geometries (default: 0)
#   DLV_FLIGHTLINES  : "1" to render signal net flightlines (default: 0)
#   DLV_NO_LABELS    : "1" to hide text labels (default: 0)
#   DLV_FAIL_ON_QA   : "1" to raise error on non-zero exit (default: 1)
#
# Exit codes returned by `def-lef-viewer`:
#   0 = QA passed
#   1 = QA failed (ERRORs found, or WARNINGs when --strict is set)
#   2 = Missing/invalid input file or CLI argument error
# ==============================================================================

namespace eval ::dlv_icc2 {
    proc _env_or_default {name default_val} {
        if {[info exists ::env($name)] && $::env($name) ne ""} {
            return $::env($name)
        }
        return $default_val
    }

    proc _is_true {val} {
        return [expr {[string tolower $val] in {"1" "true" "yes" "on"}}]
    }

    proc _collect_lefs {explicit_lefs dumped_lef} {
        set candidates {}
        if {[llength $explicit_lefs] > 0} {
            lappend candidates {*}$explicit_lefs
        } else {
            foreach env_name {DLV_TECH_LEF DLV_LEF_FILES DLV_STDCELL_LEF DLV_MACRO_LEFS} {
                set raw [_env_or_default $env_name ""]
                if {$raw ne ""} {
                    set raw [string map {":" " "} $raw]
                    lappend candidates {*}$raw
                }
            }
        }
        if {$dumped_lef ne "" && [file isfile $dumped_lef]} {
            lappend candidates $dumped_lef
        }

        set seen {}
        set valid {}
        foreach path $candidates {
            if {$path eq ""} { continue }
            set norm [file normalize $path]
            if {[lsearch -exact $seen $norm] >= 0} { continue }
            if {[file isfile $path]} {
                lappend seen $norm
                lappend valid $path
            } else {
                puts "DLV-WARN: Skipping missing LEF file: $path"
            }
        }
        return $valid
    }
}

# ------------------------------------------------------------------------------
# dlv_icc2_checkpoint
#   stage : Checkpoint label (e.g. init_design, floorplan, place, clock, route)
#   args  : Optional -key value overrides:
#             -out_dir <dir>
#             -lef_files <list>
#             -write_lef <0|1>
#             -def_version <ver>   (default: 5.8)
#             -def_include <list>  (e.g. {rows tracks specialnets blockages bounds})
#             -bin <cmd>
#             -dpi <int>
#             -strict <0|1>
#             -show_obs <0|1>
#             -flightlines <0|1>
#             -no_labels <0|1>
#             -fail_on_qa <0|1>
# ------------------------------------------------------------------------------
proc dlv_icc2_checkpoint {stage args} {
    set opts(-out_dir)     [::dlv_icc2::_env_or_default DLV_OUT_DIR "reports/dlv"]
    set opts(-lef_files)   {}
    set opts(-write_lef)   [::dlv_icc2::_env_or_default DLV_WRITE_LEF "0"]
    set opts(-def_version) [::dlv_icc2::_env_or_default DLV_DEF_VERSION "5.8"]
    set opts(-def_include) [::dlv_icc2::_env_or_default DLV_DEF_INCLUDE ""]
    set opts(-bin)         [::dlv_icc2::_env_or_default DLV_BIN "def-lef-viewer"]
    set opts(-dpi)         [::dlv_icc2::_env_or_default DLV_DPI "300"]
    set opts(-strict)      [::dlv_icc2::_env_or_default DLV_STRICT "0"]
    set opts(-show_obs)    [::dlv_icc2::_env_or_default DLV_SHOW_OBS "0"]
    set opts(-flightlines) [::dlv_icc2::_env_or_default DLV_FLIGHTLINES "0"]
    set opts(-no_labels)   [::dlv_icc2::_env_or_default DLV_NO_LABELS "0"]
    set opts(-fail_on_qa)  [::dlv_icc2::_env_or_default DLV_FAIL_ON_QA "1"]

    if {[llength $args] % 2 != 0} {
        error "dlv_icc2_checkpoint: optional arguments must be -key value pairs"
    }
    foreach {k v} $args {
        if {![info exists opts($k)]} {
            error "dlv_icc2_checkpoint: unknown option '$k'"
        }
        set opts($k) $v
    }

    regsub -all {[^A-Za-z0-9._-]} $stage "_" safe_stage
    file mkdir $opts(-out_dir)

    set def_path  [file join $opts(-out_dir) "${safe_stage}.def"]
    set png_path  [file join $opts(-out_dir) "${safe_stage}.png"]
    set json_path [file join $opts(-out_dir) "${safe_stage}.summary.json"]
    set log_path  [file join $opts(-out_dir) "${safe_stage}.qa.log"]
    set dump_lef  ""

    # Dump DEF using Synopsys ICC2 `write_def`
    puts "DLV-INFO: Dumping ICC2 checkpoint '${stage}' -> ${def_path}"
    set write_def_cmd [list write_def -version $opts(-def_version)]
    if {$opts(-def_include) ne ""} {
        lappend write_def_cmd -include {*}$opts(-def_include)
    }
    lappend write_def_cmd $def_path

    if {[catch {eval $write_def_cmd} err]} {
        puts "DLV-ERROR: write_def failed for stage '${stage}': $err"
        if {[::dlv_icc2::_is_true $opts(-fail_on_qa)]} {
            error "DLV write_def failed: $err"
        }
        return 2
    }

    # Optional: dump abstract/macro LEF using `write_lef` when available in ICC2
    if {[::dlv_icc2::_is_true $opts(-write_lef)]} {
        set dump_lef [file join $opts(-out_dir) "${safe_stage}.abstract.lef"]
        if {[llength [info commands write_lef]] > 0} {
            puts "DLV-INFO: Writing ICC2 abstract LEF -> ${dump_lef}"
            if {[catch {write_lef -design [current_block] $dump_lef} err]} {
                if {[catch {write_lef $dump_lef} err2]} {
                    puts "DLV-WARN: write_lef failed (continuing without it): $err2"
                    set dump_lef ""
                }
            }
        } else {
            puts "DLV-WARN: write_lef is not available in this ICC2 release; provide macro LEFs via DLV_MACRO_LEFS."
            set dump_lef ""
        }
    }

    set lef_list [::dlv_icc2::_collect_lefs $opts(-lef_files) $dump_lef]
    if {[llength $lef_list] == 0} {
        puts "DLV-ERROR: No valid LEF files found. Set DLV_TECH_LEF / DLV_LEF_FILES / DLV_MACRO_LEFS or pass -lef_files."
        if {[::dlv_icc2::_is_true $opts(-fail_on_qa)]} {
            error "DLV aborted: no valid LEF files provided for stage '${stage}'."
        }
        return 2
    }

    set cmd [list {*}$opts(-bin) \
        --def $def_path \
        --lef {*}$lef_list \
        --export $png_path \
        --dpi $opts(-dpi) \
        --summary $json_path \
        --check]

    if {[::dlv_icc2::_is_true $opts(-strict)]}      { lappend cmd --strict }
    if {[::dlv_icc2::_is_true $opts(-show_obs)]}    { lappend cmd --show-obs }
    if {[::dlv_icc2::_is_true $opts(-flightlines)]} { lappend cmd --flightlines }
    if {[::dlv_icc2::_is_true $opts(-no_labels)]}   { lappend cmd --no-labels }

    puts "DLV-INFO: Running QA: $cmd"
    set rc 0
    if {[catch {exec {*}$cmd >@ stdout 2>@ stderr} exec_err exec_opts]} {
        if {[dict exists $exec_opts -errorcode]} {
            set ec [dict get $exec_opts -errorcode]
            if {[lindex $ec 0] eq "CHILDSTATUS"} {
                set rc [lindex $ec 2]
            } else {
                puts "DLV-ERROR: Failed to launch '$opts(-bin)': $exec_err"
                set rc 2
            }
        } else {
            puts "DLV-ERROR: Unexpected execution failure: $exec_err"
            set rc 2
        }
    }

    set fh [open $log_path "w"]
    puts $fh "stage=$stage"
    puts $fh "exit_code=$rc"
    puts $fh "def=$def_path"
    puts $fh "png=$png_path"
    puts $fh "summary=$json_path"
    puts $fh "lefs=$lef_list"
    close $fh

    if {$rc == 0} {
        puts "DLV-INFO: Checkpoint '${stage}' QA PASSED (PNG: ${png_path}, JSON: ${json_path})"
    } elseif {$rc == 1} {
        puts "DLV-ERROR: Checkpoint '${stage}' QA FAILED with violations (see ${json_path})"
        if {[::dlv_icc2::_is_true $opts(-fail_on_qa)]} {
            error "DLV QA failed for stage '${stage}' (exit code 1). Inspect ${json_path}."
        }
    } else {
        puts "DLV-ERROR: Checkpoint '${stage}' QA tool error (exit code ${rc})"
        if {[::dlv_icc2::_is_true $opts(-fail_on_qa)]} {
            error "DLV invocation error for stage '${stage}' (exit code ${rc})."
        }
    }

    return $rc
}

# Example ICC2 checkpoint calls:
#   dlv_icc2_checkpoint "floorplan" -def_include {rows tracks blockages bounds specialnets}
#   dlv_icc2_checkpoint "place"     -show_obs 1 -flightlines 1
#   dlv_icc2_checkpoint "clock"     -strict 1
#   dlv_icc2_checkpoint "route"     -strict 1 -write_lef 1
