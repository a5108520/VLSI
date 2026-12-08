from redminelib import Redmine
import json
import argparse
import re

# -----------------------------
# CONFIG
# -----------------------------
REDMINE_URL = 'http://masl002.eda.renesas.com'
USERNAME = 'a5108520'
PASSWORD = 'Hellovietnam1*'

BUG_TRACKER = 26       # Bug tracker
TCR_TRACKER = [39,40]       # TCR tracker
SYN_TRACKER = 43       # Synthesis tracker
hier_cf_id = 186       # Custom field: Hierarchy list
hier_name_cf_id = None  # Will be discovered dynamically
project_list = None     # Will be discovered dynamically

parser = argparse.ArgumentParser(description='Generate Redmine ticket summary by hierarchy.')
parser.add_argument('--outdir', type=str, required=True, help='Output directory')
args = parser.parse_args()

# Create output directory if it doesn't exist
import os
os.makedirs(args.outdir, exist_ok=True)

output_bug_json = f"{args.outdir}/redmine_bug_ticket_sum.json"
output_tcr_json = f"{args.outdir}/redmine_tcr_ticket_sum.json"
output_syn_json = f"{args.outdir}/redmine_syn_ticket_sum.json"
output_sdc_json = f"{args.outdir}/redmine_sdc_ticket_sum.json"
keeplist_json = f"{args.outdir}/redmine_keeplist_ticket_sum.json"
output_fromlaytofe_json = f"{args.outdir}/redmine_fromlaytofe_ticket_sum.json"

# -----------------------------
# CONNECT
# -----------------------------
redmine = Redmine(
    REDMINE_URL,
    username=USERNAME,
    password=PASSWORD,
    requests={'verify': False}
)

# FUNCTION TO DISCOVER ALL PROJECTS AND EXTRACT IDs
# --------------------------------------------------
def discover_all_projects():
    """
    Fetch all projects from Redmine and return their IDs as a list.
    """
    try:
        all_projects = redmine.project.all()
        project_ids = [proj.id for proj in all_projects]
        print(f"\n--- All Projects Discovered ---")
        for proj in all_projects:
            print(f"  ID: {proj.id}, Name: {proj.name}")
        return project_ids
    except Exception as e:
        print(f"Error fetching projects: {e}")
        return []


# FUNCTION TO DISCOVER ALL CUSTOM FIELDS (from issues)
# -------------------------------------------------------
def discover_all_custom_fields():
    """
    Discover custom fields by scanning issues in all projects plus SHURA and X5Lv2.
    Returns mapping of field name -> id.
    """
    fields_map = {}
    print(f"\n--- Custom Fields (discovered from issues) ---")

    # Get all project IDs including SHURA and X5Lv2
    projects_to_scan = list(project_list) if project_list else []

    # Add SHURA and X5Lv2 projects by searching for them by name
    try:
        all_projects = redmine.project.all()
        for proj in all_projects:
            if proj.name.upper() in ['SHURA', 'X5LV2']:
                if proj.id not in projects_to_scan:
                    projects_to_scan.append(proj.id)
                    print(f"  Added project: {proj.name} (ID: {proj.id})")
    except Exception as e:
        print(f"  Warning: Could not search for SHURA/X5Lv2 projects: {e}")

    # Scan all projects for custom fields
    for proj in projects_to_scan:
        try:
            issues = redmine.issue.filter(project_id=proj, include='custom_fields', limit=10)
            for issue in issues:
                for cf in issue.custom_fields:
                    name = getattr(cf, 'name', f'Unknown_{cf.id}')
                    if name not in fields_map:
                        fields_map[name] = cf.id
                        print(f"  ID: {cf.id}, Name: {name}")
        except Exception as e:
            print(f"  Warning: Could not scan project {proj}: {e}")

    if not fields_map:
        print("  No custom fields found in scanned issues")

    return fields_map


# # List all trackers
# for tracker in redmine.tracker.all():
#     print(f"ID: {tracker.id}, Name: {tracker.name}")
# FUNCTION TO GET RECENTLY CREATED PROJECTS
# -----------------------------------------
def get_recent_projects(limit=10):
    """
    Get recently created projects from Redmine.
    Returns a list of project info sorted by creation date (most recent first).
    """
    try:
        all_projects = redmine.project.all()
        projects_list = []
        for proj in all_projects:
            created_on = getattr(proj, 'created_on', None)
            projects_list.append({
                'id': proj.id,
                'name': proj.name,
                'created_on': created_on,
                'identifier': getattr(proj, 'identifier', '')
            })
        # Sort by creation date descending (most recent first)
        projects_list.sort(key=lambda x: x['created_on'] if x['created_on'] else '', reverse=True)
        return projects_list[:limit]
    except Exception as e:
        print(f"Error fetching projects: {e}")
        return []


# FUNCTION TO EXTRACT BUG IDs WITH "HIER NAME" = "SHURA"
# -------------------------------------------------------
def extract_bugs_with_shura_hier():
    """
    Extract all bug IDs (tracker 26) with custom field "Hier Name" = "SHURA".
    Returns dict with project_id as key and list of bug IDs as value.
    """
    if not hier_name_cf_id or not project_list:
        print("⚠ Skipping SHURA extraction: custom field ID or project list not available")
        return {}

    results = {}

    for proj in project_list:
        bug_ids = []
        try:
            issues = redmine.issue.filter(
                project_id=proj,
                tracker_id=BUG_TRACKER,
                include='custom_fields'
            )

            for issue in issues:
                # Look for custom field "Hier Name"
                cf = next((cf for cf in issue.custom_fields if cf.id == hier_name_cf_id), None)
                if cf and cf.value:
                    hier_name_value = cf.value if isinstance(cf.value, str) else str(cf.value)
                    if hier_name_value.upper() == "SHURA":
                        bug_ids.append({
                            'id': issue.id,
                            'subject': getattr(issue, 'subject', ''),
                            'status': getattr(getattr(issue, 'status', None), 'name', ''),
                            'hier_name': hier_name_value
                        })
        except Exception as e:
            print(f"Error processing project {proj}: {e}")

        if bug_ids:
            results[proj] = bug_ids

    return results


# COMMON FUNCTION TO COLLECT
# ----------------------------
def collect_summary(tracker_id):
    summary = {}
    tracker_ids = tracker_id if isinstance(tracker_id, (list, tuple, set)) else [tracker_id]
    for proj in project_list:
        for tid in tracker_ids:
            issues = redmine.issue.filter(
                project_id=proj,
                tracker_id=tid,
                include='custom_fields'
            )

            for issue in issues:

                # Extract hierarchy CF
                cf = next((cf for cf in issue.custom_fields if cf.id == hier_cf_id), None)
                if not cf or not cf.value:
                    continue

                hier_list = cf.value if isinstance(cf.value, list) else [cf.value]
                status = issue.status.name.lower()
                is_closed = status in ("closed", "resolved")

                for hier in hier_list:

                    # Init bucket per hierarchy
                    if hier not in summary:
                        summary[hier] = {
                            "total": 0,
                            "open": 0,
                            "closed": 0,
                            "id": []
                        }

                    summary[hier]["total"] += 1

                    if is_closed:
                        summary[hier]["closed"] += 1
                        summary[hier]["id"].append(f'<a href="{REDMINE_URL}/issues/{issue.id}"><s>{issue.id}</s></a>')
                    else:
                        summary[hier]["id"].append(f'<a href="{REDMINE_URL}/issues/{issue.id}">{issue.id}</a>')
                        summary[hier]["open"] += 1

    return summary



# -----------------------------
# PRIORITY BUCKETS
# -----------------------------
PRIORITY_BUCKETS = ("Immediate", "Urgent", "High", "Others")

def bucket_priority(priority_name: str) -> str:
    """
    Map Redmine priority names to desired buckets:
      Immediate, Urgent, High, Others
    """
    p = (priority_name or "").strip().lower()
    if p == "immediate":
        return "Immediate"
    if p == "urgent":
        return "Urgent"
    if p == "high":
        return "High"
    return "Others"


# Accepted canonical hier codes
ALLOWED_HIERS = {
    "TOPE", "TOPS", "TOPN", "TOPW",      # TOP variants  (← added TOPE)
    "PER_STR", "VIO", "IM", "GPC", "NPU", "DSP", "DDR",
    "HSC_PCI6", "HSCN", "HSC_UCI", "PER_MP_IF",
    "RT", "APU", "CMN"
}

# TOP variants list used for expansion
TOP_VARIANTS = ("TOPE", "TOPS", "TOPN", "TOPW")  # ← added TOPE

# Aliases normalization
HIER_TAG_ALIASES = {
    "PER_STORAGE": "PER_STR",
    # add more aliases here if needed
}

def parse_hiers_from_subject(subject: str) -> list[str]:
    """
    Scan the subject and extract hierarchy tags from bracketed tokens:
      pattern: [<digits>_<TAG>] or [TAG] (uppercase, may contain underscores). TAG may end with '*' (TOP*).
    Examples:
      "[123_TOPN]"        → TOPN
      "[TOP*]"            → TOPE, TOPS, TOPN, TOPW
      "[TOP]"             → TOPE, TOPS, TOPN, TOPW
      "[PER_STORAGE]"     → PER_STR
      "[PER_MP_IF]"       → PER_MP_IF
    Returns an ordered, de-duplicated list of canonical hiers.
    """
    if not subject:
        return []

    tags = []
    # Find all bracketed tokens; allow underscores, digits, and a trailing '*' (e.g., TOP*)
    pattern = re.compile(r'\[(?:\d+)?_?([A-Z][A-Z0-9_]*\*?)\]')
    for m in pattern.finditer(subject):
        raw = m.group(1).strip().upper()

        # Normalize aliases first
        raw = HIER_TAG_ALIASES.get(raw, raw)

        # Expand any form of TOP* (or bare TOP) to all TOP variants
        # Matches: "TOP*", "TOP", "TOPXYZ*" (defensive for future tags)
        if raw == "TOP*" or raw == "TOP" or (raw.startswith("TOP") and raw.endswith("*")):
            tags.extend(TOP_VARIANTS)
            continue

        # Keep specific TOP variants directly
        if raw in TOP_VARIANTS:
            tags.append(raw)
            continue

        # Keep only allowed hier codes (others are ignored)
        if raw in ALLOWED_HIERS:
            tags.append(raw)

    # De-duplicate while preserving order
    seen = set()
    result = []
    for t in tags:
        if t not in seen:
            seen.add(t)
            result.append(t)
    return result

# -----------------------------
# COLLECT: SDC tickets by hierarchy for a given target version
# -----------------------------
from typing import List, Dict, Optional, Union

# Assuming these are defined somewhere
# PRIORITY_BUCKETS = ["Immediate", "Urgent", "High", "Others"]
# REDMINE_URL = "https://your-redmine.example.com"




def collect_sdc_by_target_versions(
    target_versions: Union[str, List[str]],
    exclude_trackers: Optional[List[int]] = None,     # ← new name
    include_trackers: Optional[List[int]] = None      # optional – can keep both if needed
) -> Dict[str, Dict]:
    """
    Collects SDC summary for one or multiple target versions.

    Args:
        target_versions: Single version string or list of version strings
        exclude_trackers: Tracker IDs to EXCLUDE (most common use-case)
        include_trackers: Tracker IDs to INCLUDE (alternative / whitelist mode)

    Returns:
        Nested summary dictionary
    """
    if isinstance(target_versions, str):
        target_versions = [target_versions]

    target_versions = [v.strip() for v in target_versions if v and v.strip()]
    if not target_versions:
        return {}

    # Prepare exclusion set for fast lookup
    exclude_set = set(exclude_trackers) if exclude_trackers else set()

    summary: Dict[str, Dict] = {}

    for proj in project_list:
        filter_params = {
            'project_id': proj,
            'include': 'custom_fields',
        }

        # Only apply positive filter if you're using whitelist mode
        if include_trackers:
            filter_params['tracker_id'] = '|'.join(map(str, include_trackers))

        issues = redmine.issue.filter(**filter_params)

        for issue in issues:

            # ── Exclusion check ────────────────────────────────
            tracker_id = getattr(getattr(issue, "tracker", None), "id", None)
            if tracker_id is not None and tracker_id in exclude_set:
                continue

            # Get target version safely
            target_version = getattr(getattr(issue, "version", None), "name", None)
            if not target_version or target_version.strip() not in target_versions:
                continue

            subject = getattr(issue, "subject", "") or ""
            hier_list = parse_hiers_from_subject(subject)
            # print(f'DEBUG:{subject}:{hier_list}')
            if not hier_list:
                continue

            # Status
            status_name = getattr(getattr(issue, "status", None), "name", "").lower()
            is_closed = status_name in ("closed", "resolved")

            # Priority
            prio_name = getattr(getattr(issue, "priority", None), "name", "")
            prio_bucket = bucket_priority(prio_name)

            # Build link
            issue_url = f"{REDMINE_URL}/issues/{issue.id}"
            link = (f'<a href="{issue_url}"><s>{issue.id}</s></a>'
                    if is_closed else
                    f'<a href="{issue_url}">{issue.id}</a>')

            # Accumulate
            for hier in hier_list:
                if hier not in summary:
                    summary[hier] = {
                        "total": 0,
                        "open": 0,
                        "closed": 0,
                        "priority": {b: 0 for b in PRIORITY_BUCKETS},
                        "id": {b: [] for b in PRIORITY_BUCKETS}
                    }

                buck = summary[hier]
                buck["total"] += 1
                buck["priority"][prio_bucket] += 1

                if is_closed:
                    buck["closed"] += 1
                else:
                    buck["open"] += 1

                buck["id"][prio_bucket].append(link)

    return summary

# -----------------------------
# COLLECT: FromLAYtoFE tickets by hierarchy for a given target version
# -----------------------------
def collect_fromlaytofe(trackers=None):
    """
    Summary structure (by hierarchy):
    {
      "<Hierarchy>": {
        "total": int,
        "open": int,
        "closed": int,
        "id": []
      },
      ...
    }
    Hierarchies are extracted from the issue subject via bracketed tags.
    """
    summary = {}

    for proj in project_list:
        # Filter by tracker IDs if provided; otherwise fetch all
        if trackers:
            issues = redmine.issue.filter(project_id=proj, include='custom_fields', tracker_id='|'.join(map(str, trackers)))
        else:
            issues = redmine.issue.filter(project_id=proj, include='custom_fields')

        for issue in issues:

            # Hier list from subject
            subject = getattr(issue, "subject", "") or ""
            if not 'FromLAYtoFE' in subject:
                continue
            hier_list = parse_hiers_from_subject(subject)
            if not hier_list:
                # No hier tags found in subject → skip
                continue

            # Status / closed?
            status_name = (getattr(issue, "status", None).name or "").lower()
            is_closed = status_name in ("closed", "resolved")

            # Accumulate per hierarchy
            for hier in hier_list:
                 # Init bucket per hierarchy
                if hier not in summary:
                    summary[hier] = {
                        "total": 0,
                        "open": 0,
                        "closed": 0,
                        "id": []
                    }

                summary[hier]["total"] += 1

                if is_closed:
                    summary[hier]["closed"] += 1
                    summary[hier]["id"].append(f'<a href="{REDMINE_URL}/issues/{issue.id}"><s>{issue.id}</s></a>')
                else:
                    summary[hier]["id"].append(f'<a href="{REDMINE_URL}/issues/{issue.id}">{issue.id}</a>')
                    summary[hier]["open"] += 1

    return summary



# -----------------------------
# ========================================
# DISCOVER ALL PROJECTS AND CUSTOM FIELDS
# ========================================
print("=" * 60)
print("DISCOVERING ALL PROJECTS AND CUSTOM FIELDS...")
print("=" * 60)

project_list = discover_all_projects()
custom_fields_map = discover_all_custom_fields()

# Find the custom field ID for "Hier Name"
hier_name_cf_id = custom_fields_map.get("Hier Name")
if hier_name_cf_id:
    print(f"\n✓ Found 'Hier Name' custom field: ID = {hier_name_cf_id}")
else:
    print(f"\n✗ 'Hier Name' custom field NOT found. Available fields: {list(custom_fields_map.keys())}")

# ========================================
# SAVE DISCOVERY RESULTS AS JSON
# ========================================
print("\n--- Saving Discovery Results ---")

# Get projects as key-value pairs (project_name: project_id)
all_projects = redmine.project.all()
projects_data = {}
for proj in all_projects:
    projects_data[proj.name] = proj.id

projects_json = f"{args.outdir}/redmine_projects_list.json"
with open(projects_json, "w", encoding="utf-8") as f:
    json.dump(projects_data, f, indent=4, ensure_ascii=False)
print(f"✓ Projects saved -> {projects_json}")

# Save custom fields as key-value pairs (custom_field_name: custom_field_id)
custom_fields_json = f"{args.outdir}/redmine_custom_fields_list.json"
with open(custom_fields_json, "w", encoding="utf-8") as f:
    json.dump(custom_fields_map, f, indent=4, ensure_ascii=False)
print(f"✓ Custom Fields saved -> {custom_fields_json}")

print("\n" + "=" * 60)
print("STARTING DATA EXTRACTION...")
print("=" * 60)

# BUILD BUG JSON (tracker 26)
# -----------------------------
bug_summary = collect_summary(BUG_TRACKER)
with open(output_bug_json, "w", encoding="utf-8") as f:
    json.dump(bug_summary, f, indent=4, ensure_ascii=False)

print(f"BUG JSON -> {output_bug_json}")
# -----------------------------
# BUILD TCR JSON (tracker 39&40)
# -----------------------------
tcr_summary = collect_summary(TCR_TRACKER)
with open(output_tcr_json, "w", encoding="utf-8") as f:
    json.dump(tcr_summary, f, indent=4, ensure_ascii=False)

print(f"TCR JSON -> {output_tcr_json}")

# -----------------------------
# BUILD SYN JSON (tracker 46)
# -----------------------------
syn_summary = collect_summary(SYN_TRACKER)
with open(output_syn_json, "w", encoding="utf-8") as f:
    json.dump(syn_summary, f, indent=4, ensure_ascii=False)

print(f"SYN JSON -> {output_syn_json}")


#------------------------------
# BUILD SDC JSON
# -----------------------------
sdc_summary = collect_sdc_by_target_versions(["USER_SDC","DFT_SDC","FBIST_SDC"],exclude_trackers=[28])
with open(output_sdc_json, "w", encoding="utf-8") as f:
    json.dump(sdc_summary, f, indent=2, ensure_ascii=False)

print(f"SDC (version='USER_SDC, DFT_SDC') -> {output_sdc_json}")

# #------------------------------
# # BUILD KEEPLIST JSON
# # -----------------------------
# keeplist_summary = collect_sdc_by_target_versions(["[02_03_Coding]_MASTER_KEEPLIST_CF"])
# with open(keeplist_json, "w", encoding="utf-8") as f:
#     json.dump(keeplist_summary, f, indent=2, ensure_ascii=False)

# print(f"KEEPLIST -> {keeplist_json}")

#------------------------------
# BUILD FromLayToFE JSON
# -----------------------------
fromlaytofe_summary = collect_fromlaytofe()
with open(output_fromlaytofe_json, "w", encoding="utf-8") as f:
    json.dump(fromlaytofe_summary, f, indent=2, ensure_ascii=False)

print(f"FromLaytoFE -> {output_fromlaytofe_json}")

# ========================================
# EXTRACT RECENTLY CREATED PROJECTS
# ========================================
print("\n--- Recently Created Projects ---")
recent_projects = get_recent_projects(limit=10)
for proj in recent_projects:
    print(f"ID: {proj['id']}, Name: {proj['name']}, Created: {proj['created_on']}")

recent_projects_json = f"{args.outdir}/redmine_recent_projects.json"
with open(recent_projects_json, "w", encoding="utf-8") as f:
    json.dump(recent_projects, f, indent=4, ensure_ascii=False)
print(f"\nRecent Projects JSON -> {recent_projects_json}")

# ========================================
# EXTRACT BUG IDs WITH "HIER NAME" = SHURA
# ========================================
print("\n--- Bugs with 'Hier Name' = SHURA ---")
shura_bugs = extract_bugs_with_shura_hier()

all_bug_ids = []
for proj_id, bugs in shura_bugs.items():
    print(f"\nProject {proj_id}:")
    for bug in bugs:
        print(f"  - ID: {bug['id']}, Subject: {bug['subject']}, Status: {bug['status']}")
        all_bug_ids.append(bug['id'])

shura_bugs_json = f"{args.outdir}/redmine_shura_bugs.json"
with open(shura_bugs_json, "w", encoding="utf-8") as f:
    json.dump(shura_bugs, f, indent=4, ensure_ascii=False)

print(f"\nShura Bugs JSON -> {shura_bugs_json}")
print(f"Total Bug IDs with SHURA: {len(all_bug_ids)}")
print(f"Bug IDs: {all_bug_ids}")

