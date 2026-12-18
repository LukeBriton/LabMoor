"""Validate the bounded Batch V packet and exact transport outcome. No dispatch."""

import hashlib
import json

import physical_result as previous
import site_read as site

RANGES = dict(
    input=(0, 0),
    login=(0, 0),
    home=(1, 12),
    system=(0, 0),
    alias=(1, 1),
    physical=(1, 4),
    marker=(1, 2),
    chain=(0, 0),
    conda=(0, 2048),
    interpreter=(0, 3),
    library=(1, 3),
    dist_dir=(1, 2048),
    dist=(0, 2048),
    module_dir=(1, 3),
    module=(1, 3),
    fingerprint=(1, 3),
    output=(0, 0),
    internal=(1, 1024),
)
FIRST = {
    "input",
    "login",
    "home",
    "system",
    "alias",
    "physical",
    "marker",
    "chain",
    "internal",
    "output",
}
IO = set(
    "fdinfo_open fdinfo_read fdinfo_stream close fstat open_read open_path lstat search_check "
    "write_check readlink scandir readdir bin_open read eof proc_compare sys_compare resolve "
    "uname usage".split()
)
PREDICATES = IO | set(
    """
json_duplicate json_number json_decode json_object input_bytes canonical keys
scope boundary policy prefix identity_form step mount_id device_changed
inode_changed owner_changed group_changed mode_changed ctime_changed links_changed
size_changed mtime_changed mount_changed other_write owner_required
shared_group_write shared_effective_write component directory_link not_directory
file_link not_regular not_alias not_file_or_link mount_boundary device_boundary
search link_owner link_count enumeration_scope entry_limit appeared setid links
empty_file file_limit short_read grew system_path process_exe sys_exe system_owner
system_write system_links alias_owner alias_identity alias_literal real_uid
login_binding home_form home_owner home_write home_binding system_binding
metadata_limit headers name_header version_header package_name package_version
package_duplicate version_conflict executable_bit link_depth link_target link_loop
python_record python_version files_hash records_hash chain_hash binding_changed
static_hash encode output_limit unexpected_exception
home_depth part_count chain_input part_hash component_binding
""".split()
)


class Rejected(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise Rejected(code)


def validate_failure(detail, step):
    require(
        type(detail) is dict and set(detail) == {"stage", "index", "predicate", "error", "recheck"},
        "failure_schema",
    )
    stage, idx, code, err = (detail[k] for k in ("stage", "index", "predicate", "error"))
    require(all(type(v) is str for v in (stage, code, err)), "failure_types")
    require(stage in RANGES and (step != "chain" or stage in FIRST), "failure_stage")
    lo, hi = RANGES[stage]
    require(type(idx) is int and lo <= idx <= hi, "failure_index")
    require(type(detail["recheck"]) is bool, "failure_recheck")
    require(
        code in PREDICATES and (code == "unexpected_exception") == (stage == "internal"),
        "failure_predicate",
    )
    require(err in site.OS_ERRORS | {"OTHER", "NONE", "INVALID"}, "failure_errno")
    require(
        err not in site.OS_ERRORS | {"OTHER"} or code in IO or err == "ENOMEM", "failure_os_call"
    )
    return detail


def line(raw, packet, utc):
    require(0 < len(raw) <= 8192 and raw.isascii() and raw.endswith(b"\n"), "framing")
    row = json.loads(raw)
    require(type(row) is dict and site.encode(row) + b"\n" == raw, "canonical")
    require(row.get("request") == hashlib.sha256(packet).hexdigest(), "request")
    require(type(row.get("observed")) is int and abs(row["observed"] - utc) <= 60, "clock")
    return row


def validate(raw, packet, utc, first=None, prior=None):
    req = site.parse(packet)
    row = line(raw, packet, utc)
    require(
        set(row)
        == set(
            "request observed cpu_us peak_kib boundary roles chain parts facts fingerprint".split()
        ),
        "fields",
    )
    step = req["step"]
    require(
        (first is None) == (step == "chain") and (prior is None) == (step != "compare"), "sequence"
    )
    require(type(row["boundary"]) is bool, "boundary")
    previous.hashed(row["chain"])
    require(row["chain"] != site.ZERO, "empty_chain")
    parts = row["parts"]
    require(type(parts) is list and len(parts) == req["scope"]["depth"] + 8, "part_count")
    for part in parts:
        previous.hashed(part)
    require(site.digest(["p04-path-v2", req["scope"], parts]) == row["chain"], "part_binding")
    roles = row["roles"]
    require(
        type(roles) is list
        and roles
        and roles == sorted(set(roles))
        and set(roles) <= {"owner", "admin", "site"},
        "roles",
    )
    require(req["scope"]["policy"] != "owner" or roles == ["owner"], "owner_scope")
    previous.bounded(row["peak_kib"], 1, 256 * 1024)
    previous.bounded(row["cpu_us"], 1, 10_000_000)
    if first is None:
        require(row["facts"] is None and row["fingerprint"] is None, "unexpected_static")
        return row
    require(
        first["request"] == site.digest(dict(req, step="chain", chain=site.ZERO, parts=[])),
        "prior_scope",
    )
    require(first["chain"] == row["chain"] == req["chain"], "chain_drift")
    require(first["parts"] == parts == req["parts"], "component_drift")
    require(first["boundary"] == row["boundary"], "boundary_drift")
    require(set(first["roles"]) <= set(roles), "owner_drift")
    require(0 <= row["observed"] - first["observed"] < 300, "series_age")
    f = row["facts"]
    previous.facts(f)
    require(
        row["fingerprint"] == site.digest(["p04-site-v1", row["chain"], f]), "fingerprint_mismatch"
    )
    if prior is not None:
        require(prior["request"] == site.digest(dict(req, step="observe")), "observation_scope")
        require(row["observed"] >= prior["observed"], "clock_rollback")
        require(roles == prior["roles"], "role_drift")
        for key in (
            "executable",
            "modules",
            "libpython",
            "selected",
            "counts",
            "records_digest",
            "hardlinked_files",
            "metadata_bytes",
            "content_bytes",
            "files_digest",
        ):
            require(f[key] == prior["facts"][key], "drift_" + key)
        require(row["fingerprint"] == prior["fingerprint"], "drift_fingerprint")
    return row


def receive(meta, raw, err, packet, utc, *previous_rows):
    require(meta["sent"] is True and meta["both"] is True and meta["problem"] is None, "transport")
    require(meta["overflow"] is False and 0 < meta["elapsed_ns"] <= 20_000_000_000, "limits")
    for key, data in (("stdout", raw), ("stderr", err)):
        require(
            meta[key + "_length"] == len(data)
            and meta[key + "_sha"] == hashlib.sha256(data).hexdigest(),
            "capture",
        )
    require(err == b"", "stderr")
    code = meta["exit_code"]
    require(
        type(code) is int and code in (0, 2) and meta["accepted_transport"] is (code == 0), "exit"
    )
    if code == 0:
        return validate(raw, packet, utc, *previous_rows)
    row = line(raw, packet, utc)
    require(set(row) == {"request", "observed", "failure"} and len(raw) <= 512, "refusal")
    validate_failure(row["failure"], site.parse(packet)["step"])
    return row
