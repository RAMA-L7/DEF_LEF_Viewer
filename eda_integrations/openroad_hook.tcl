# ==============================================================================
# OpenROAD PnR Checkpoint Hook for DEF/LEF Viewer QA
# ==============================================================================
# Dumps a checkpoint DEF (and optional LEF) from an active OpenROAD session and
# invokes `def-lef-viewer` in headless mode to generate:
#   - Floorplan PNG snapshot (--export)
#   - JSON metrics & QA report (--summary)
#   - Automated QA pass/fail check (--check [--strict])
#
# Usage (inside an OpenROAD Tcl script):
#   source eda_integrations/openroad_hook.tcl
#   dlv_openroad_checkpoint "floorplan"
#
# Or override options via environment variables or procedure arguments:
#   set ::env(DLV_BIN)        "def-lef-viewer"
#   set ::env(DLV_OUT_DIR)    "reports/dlv"
#   set ::env(DLV_LEF_FILES)  "tech.lef stdcell.lef sram_macros.lef"
#   set ::env(DLV_TECH_LEF)   "tech.lef"
#   set ::env(DLV_MACRO_LEFS) "sram_1rw.lef pll.lef"
#   set ::env(DLV_STRICT)     "0"    ;# Set "1" to fail on WARNINGs as well
#   set ::env(DLV_FAIL_ON_QA) "1"    ;# Set "0" to log errors without aborting
#   set ::env(DLV_DPI)        "300"
#   set ::env(DLV_SHOW_OBS)   "0"
#   set ::env(DLV_FLIGHTLINES) "0"
#   set ::env(DLV_NO_LABELS)  "0"
#
# Exit codes returned by `def-lef-viewer`:
#   0 = QA passed (no ERRORs, and no WARNINGs when --strict is set)
#   1 = QA failed (ERRORs found, or WARNINGs when --strict is set)
#   2 = Missing/invalid input file or CLI argument error
# ==============================================================================

namespace eval ::dlv {
    # Helper: read an env var with a default value.
    proc _env_or_default {name default_val} {
        if {[info exists ::env($name)] && $::env($name) ne ""} {
            return $::env($name)
        }
        return $default_val
    }

    # Helper: normalize boolean-like env strings ("1", "true", "yes").
    proc _is_true {val} {
        return [expr {[string tolower $val] in {"1" "true" "yes" "on"}}]
    }

    # Helper: collect LEF paths from explicit arg and env vars, keeping unique
    # existing files in order (tech LEF -> stdcell/general LEFs -> macro LEFs).
    proc _collect_lefs {explicit_lefs dumped_lef} {
        set candidates {}
        if {[llength $explicit_lefs] > 0} {
            lappend candidates {*}$explicit_lefs
        } else {
            foreach env_name {DLV_TECH_LEF DLV_LEF_FILES DLV_STDCELL_LEF DLV_MACRO_LEFS} {
                set raw [_env_or_default $env_name ""]
                if {$raw ne ""} {
                    # Support both whitespace- and colon-separated lists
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
# dlv_openroad_checkpoint
#   stage        : Checkpoint name (e.g. floorplan, pre_place, place, cts, route)
#   args         : Optional -key value flags:
#                    -out_dir <dir>      Output directory (default: reports/dlv)
#                    -lef_files <list>   Explicit list of LEF files
#                    -write_lef <0|1>    Also call write_abstract_lef if available
#                    -bin <cmd>          Path/command for def-lef-viewer
#                    -dpi <int>          PNG export DPI (default: 300)
#                    -strict <0|1>       Pass --strict to --check
#                    -show_obs <0|1>     Pass --show-obs to --export
#                    -flightlines <0|1>  Pass --flightlines to --export
#                    -no_labels <0|1>    Pass --no-labels to --export
#                    -fail_on_qa <0|1>   Raise Tcl error if QA fails (exit 1/2)
# ------------------------------------------------------------------------------
proc dlv_openroad_checkpoint {stage args} {
    # Defaults from environment
    set opts(-out_dir)     [::dlv::_env_or_default DLV_OUT_DIR "reports/dlv"]
    set opts(-lef_files)   {}
    set opts(-write_lef)   [::dlv::_env_or_default DLV_WRITE_LEF "0"]
    set opts(-bin)         [::dlv::_env_or_default DLV_BIN "def-lef-viewer"]
    set opts(-dpi)         [::dlv::_env_or_default DLV_DPI "300"]
    set opts(-strict)      [::dlv::_env_or_default DLV_STRICT "0"]
    set opts(-show_obs)    [::dlv::_env_or_default DLV_SHOW_OBS "0"]
    set opts(-flightlines) [::dlv::_env_or_default DLV_FLIGHTLINES "0"]
    set opts(-no_labels)   [::dlv::_env_or_default DLV_NO_LABELS "0"]
    set opts(-fail_on_qa)  [::dlv::_env_or_default DLV_FAIL_ON_QA "1"]

    if {[llength $args] % 2 != 0} {
        error "dlv_openroad_checkpoint: optional arguments must be -key value pairs"
    }
    foreach {k v} $args {
        if {![info exists opts($k)]} {
            error "dlv_openroad_checkpoint: unknown option '$k'"
        }
        set opts($k) $v
    }

    # Sanitize stage name for filesystem paths
    regsub -all {[^A-Za-z0-9._-]} $stage "_" safe_stage
    file mkdir $opts(-out_dir)

    set def_path  [file join $opts(-out_dir) "${safe_stage}.def"]
    set png_path  [file join $opts(-out_dir) "${safe_stage}.png"]
    set json_path [file join $opts(-out_dir) "${safe_stage}.summary.json"]
    set log_path  [file join $opts(-out_dir) "${safe_stage}.qa.log"]
    set dump_lef  ""

    puts "DLV-INFO: Dumping OpenROAD checkpoint '${stage}' -> ${def_path}"
    if {[catch {write_def $def_path} err]} {
        puts "DLV-ERROR: write_def failed for stage '${stage}': $err"
        if {[::dlv::_is_true $opts(-fail_on_qa)]} {
            error "DLV write_def failed: $err"
        }
        return 2
    }

    # Optionally export an abstract LEF for the current block (useful for macro-level blocks)
    if {[::dlv::_is_true $opts(-write_lef)]} {
        set dump_lef [file join $opts(-out_dir) "${safe_stage}.abstract.lef"]
        if {[llength [info commands write_abstract_lef]] > 0} {
            puts "DLV-INFO: Writing abstract LEF -> ${dump_lef}"
            if {[catch {write_abstract_lef $dump_lef} err]} {
                puts "DLV-WARN: write_abstract_lef failed (continuing without it): $err"
                set dump_lef ""
            }
        } else {
            puts "DLV-WARN: write_abstract_lef command not available in this OpenROAD build."
            set dump_lef ""
        }
    }

    set lef_list [::dlv::_collect_lefs $opts(-lef_files) $dump_lef]
    if {[llength $lef_list] == 0} {
        puts "DLV-ERROR: No valid LEF files found. Set DLV_TECH_LEF / DLV_LEF_FILES / DLV_MACRO_LEFS or pass -lef_files."
        if {[::dlv::_is_true $opts(-fail_on_qa)]} {
            error "DLV aborted: no valid LEF files provided for stage '${stage}'."
        }
        return 2
    }

    # Build def-lef-viewer CLI invocation
    set cmd [list {*}$opts(-bin) \
        --def $def_path \
        --lef {*}$lef_list \
        --export $png_path \
        --dpi $opts(-dpi) \
        --summary $json_path \
        --check]

    if {[::dlv::_is_true $opts(-strict)]}      { lappend cmd --strict }
    if {[::dlv::_is_true $opts(-show_obs)]}    { lappend cmd --show-obs }
    if {[::dlv::_is_true $opts(-flightlines)]} { lappend cmd --flightlines }
    if {[::dlv::_is_true $opts(-no_labels)]}   { lappend cmd --no-labels }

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

    # Record invocation status for downstream CI parsing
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
        if {[::dlv::_is_true $opts(-fail_on_qa)]} {
            error "DLV QA failed for stage '${stage}' (exit code 1). Inspect ${json_path}."
        }
    } else {
        puts "DLV-ERROR: Checkpoint '${stage}' QA tool error (exit code ${rc})"
        if {[::dlv::_is_true $opts(-fail_on_qa)]} {
            error "DLV invocation error for stage '${stage}' (exit code ${rc})."
        }
    }

    return $rc
}

# Example quick-start snippet when sourcing standalone in OpenROAD:
#   dlv_openroad_checkpoint "floorplan" -lef_files [list tech.lef stdcell.lef sram.lef]
#   dlv_openroad_checkpoint "place"     -show_obs 1 -flightlines 1
#   dlv_openroad_checkpoint "cts"       -strict 1
#   dlv_openroad_checkpoint "route"     -strict 1 -dpi 300
