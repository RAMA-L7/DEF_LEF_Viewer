# ==============================================================================
# Cadence Innovus PnR Checkpoint Hook for DEF/LEF Viewer QA
# ==============================================================================
# Exports a checkpoint DEF (via `defOut`) and optionally an abstract LEF
# (via `write_lef_abstract`) from an active Innovus session, then invokes
# `def-lef-viewer` in headless mode to generate:
#   - Floorplan PNG snapshot (--export)
#   - JSON metrics & QA report (--summary)
#   - Automated QA pass/fail check (--check [--strict])
#
# Usage (inside an Innovus Tcl script):
#   source eda_integrations/innovus_hook.tcl
#   dlv_innovus_checkpoint "floorplan"
#
# Environment variables (optional):
#   DLV_BIN          : CLI executable (default: def-lef-viewer)
#   DLV_OUT_DIR      : Output directory (default: reports/dlv)
#   DLV_TECH_LEF     : Technology LEF path(s)
#   DLV_LEF_FILES    : General/stdcell LEF path(s)
#   DLV_MACRO_LEFS   : Hard macro LEF path(s)
#   DLV_WRITE_LEF    : "1" to also run write_lef_abstract (default: 0)
#   DLV_DEF_OPTIONS  : Extra flags passed to defOut (default: -floorplan -routing)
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

namespace eval ::dlv_innovus {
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
# dlv_innovus_checkpoint
#   stage : Checkpoint label (e.g. floorplan, preplace, place, cts, route)
#   args  : Optional -key value overrides:
#             -out_dir <dir>
#             -lef_files <list>
#             -write_lef <0|1>
#             -def_options <list>  (default: {-floorplan -routing})
#             -bin <cmd>
#             -dpi <int>
#             -strict <0|1>
#             -show_obs <0|1>
#             -flightlines <0|1>
#             -no_labels <0|1>
#             -fail_on_qa <0|1>
# ------------------------------------------------------------------------------
proc dlv_innovus_checkpoint {stage args} {
    set opts(-out_dir)     [::dlv_innovus::_env_or_default DLV_OUT_DIR "reports/dlv"]
    set opts(-lef_files)   {}
    set opts(-write_lef)   [::dlv_innovus::_env_or_default DLV_WRITE_LEF "0"]
    set opts(-def_options) [::dlv_innovus::_env_or_default DLV_DEF_OPTIONS "-floorplan -routing"]
    set opts(-bin)         [::dlv_innovus::_env_or_default DLV_BIN "def-lef-viewer"]
    set opts(-dpi)         [::dlv_innovus::_env_or_default DLV_DPI "300"]
    set opts(-strict)      [::dlv_innovus::_env_or_default DLV_STRICT "0"]
    set opts(-show_obs)    [::dlv_innovus::_env_or_default DLV_SHOW_OBS "0"]
    set opts(-flightlines) [::dlv_innovus::_env_or_default DLV_FLIGHTLINES "0"]
    set opts(-no_labels)   [::dlv_innovus::_env_or_default DLV_NO_LABELS "0"]
    set opts(-fail_on_qa)  [::dlv_innovus::_env_or_default DLV_FAIL_ON_QA "1"]

    if {[llength $args] % 2 != 0} {
        error "dlv_innovus_checkpoint: optional arguments must be -key value pairs"
    }
    foreach {k v} $args {
        if {![info exists opts($k)]} {
            error "dlv_innovus_checkpoint: unknown option '$k'"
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

    # Dump DEF using Cadence Innovus `defOut`
    puts "DLV-INFO: Dumping Innovus checkpoint '${stage}' -> ${def_path}"
    set defout_cmd [list defOut {*}$opts(-def_options) $def_path]
    if {[catch {eval $defout_cmd} err]} {
        puts "DLV-ERROR: defOut failed for stage '${stage}': $err"
        if {[::dlv_innovus::_is_true $opts(-fail_on_qa)]} {
            error "DLV defOut failed: $err"
        }
        return 2
    }

    # Optional: export block-level abstract LEF (useful for hierarchical flows)
    if {[::dlv_innovus::_is_true $opts(-write_lef)]} {
        set dump_lef [file join $opts(-out_dir) "${safe_stage}.abstract.lef"]
        puts "DLV-INFO: Writing Innovus abstract LEF -> ${dump_lef}"
        if {[catch {write_lef_abstract $dump_lef -stripePin -PGPinLayers} err]} {
            # Fallback to minimal signature on older/newer Innovus releases
            if {[catch {write_lef_abstract $dump_lef} err2]} {
                puts "DLV-WARN: write_lef_abstract failed (continuing without it): $err2"
                set dump_lef ""
            }
        }
    }

    set lef_list [::dlv_innovus::_collect_lefs $opts(-lef_files) $dump_lef]
    if {[llength $lef_list] == 0} {
        puts "DLV-ERROR: No valid LEF files found. Set DLV_TECH_LEF / DLV_LEF_FILES / DLV_MACRO_LEFS or pass -lef_files."
        if {[::dlv_innovus::_is_true $opts(-fail_on_qa)]} {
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

    if {[::dlv_innovus::_is_true $opts(-strict)]}      { lappend cmd --strict }
    if {[::dlv_innovus::_is_true $opts(-show_obs)]}    { lappend cmd --show-obs }
    if {[::dlv_innovus::_is_true $opts(-flightlines)]} { lappend cmd --flightlines }
    if {[::dlv_innovus::_is_true $opts(-no_labels)]}   { lappend cmd --no-labels }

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
        if {[::dlv_innovus::_is_true $opts(-fail_on_qa)]} {
            error "DLV QA failed for stage '${stage}' (exit code 1). Inspect ${json_path}."
        }
    } else {
        puts "DLV-ERROR: Checkpoint '${stage}' QA tool error (exit code ${rc})"
        if {[::dlv_innovus::_is_true $opts(-fail_on_qa)]} {
            error "DLV invocation error for stage '${stage}' (exit code ${rc})."
        }
    }

    return $rc
}

# Example Innovus checkpoint calls:
#   dlv_innovus_checkpoint "floorplan" -def_options "-floorplan -netlist" -show_obs 1
#   dlv_innovus_checkpoint "place"     -def_options "-floorplan -netlist -routing"
#   dlv_innovus_checkpoint "cts"       -strict 1
#   dlv_innovus_checkpoint "route"     -strict 1 -write_lef 1
