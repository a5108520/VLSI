#!/shsv/rcid5/RCID5/user/baophan/99_Scripts/08_Python/python-3.9.0/bin/python3.9
#-----------------------------------------------------------------------------------------------------------#
#History
# Oct 10, 2024     BaoPhan    + New creation
#                             + Support to summarize the status of subtickets in the parent ticket description + html
#                             + Support to create subtickets based on the table in the description, please do NOT use any special format for table
# Oct 11, 2024     BaoPhan    + Support to update subtickets based on the table in the description
#                             + Support summarizing multi tickets
# Oct 18, 2024     BaoPhan    + Support to Monitor tickets based on multiple+regex filters such as subject, assignee, trackers, priority, status
# Oct 19, 2024     BaoPhan    + Support "Get" & "Get with children" to allow getting tickets information and write to excel
# Mar 29, 2025     BaoPhan    + Support "MonitorPrj" to get TS/Bug fixing tickets and fill in X5Hv2_IP_dev_progress.xlsx template file for Managers
#                             + (Not worked) Support to auto link tickets to a ticket
# Apr 01, 2025     BaoPhan    + Support create tickets based on Parent ticket's subject, allowing us to generate parent ticket and subticket in the same time
#-----------------------------------------------------------------------------------------------------------#
from redminelib import Redmine
from redminelib.exceptions import ResourceNotFoundError
from bs4 import BeautifulSoup
import markdown2
import os
import re
import requests
from argparse import ArgumentParser
from datetime import date, timedelta
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
import json
from jinja2 import Environment, FileSystemLoader
from html import escape as html_escape
import pandas as pd
import numpy as np
from openpyxl import load_workbook
from openpyxl import Workbook
from openpyxl.styles import NamedStyle, Font, Border, Side, PatternFill, Alignment, numbers
import shutil
import glob
import time
import sys
from openpyxl.cell.cell import Cell

#-----------------------------------------------------------------------------------------------------#
def parse_arguments():
    argparser = ArgumentParser()
    argparser.add_argument('--get_related_tickets', type=str, default="no",
                           help='get related tickets or not (ex. yes/no)')
    argparser.add_argument('--base_redmine_url', type=str, default='http://masl002.eda.renesas.com',
                           help='URL of the redmine (ex. http://masl002.eda.renesas.com)')
    argparser.add_argument('--excel_config', type=str, default='',
                           help='an excel file configurating the redmine')
    argparser.add_argument('--excel_output_status_file', type=str, default='',
                           help='an excel file to fill in for Project status collection (ex: X5Hv2_IP_dev_progress)')
    argparser.add_argument('--status_sheet', type=str, default='',
                           help='an excel sheet of Project status collection (ex: GPU, SEC, ...)')
    argparser.add_argument('--sheet', type=str, default='',
                           help='an excel sheet configurating the redmine')
    argparser.add_argument('--bug_sum', type=str, default='',
                           help='an excel sheet in Configuration.xlsx dedicated for bug analysis (ex. X5Hv2_Bugs)')
    argparser.add_argument('--sheet_w_classification', dest='class_sum', type=str, default='',
                           help='Excel sheet(s) of Configuration.xlsx (separated by ;) of ANY kind of Redmine tickets that are summarised like a --sheet sheet AND classified by hierarchy / function team '
                                '(hierarchy custom field -> Module/IP name -> subject; every value of a multi-value field), without being labelled "Bug" (--bug_sum) or "IP release" '
                                '(--ip_release_sum): the page is called "Classified Report" and the My_Task entries are of type Redmine. Custom field columns: --bug_fields')
    argparser.add_argument('--ip_release_sum', type=str, default='',
                           help='an excel sheet in Configuration.xlsx listing IP release tickets (ex. X5Lv2_IP_RELEASE); tickets are classified by hierarchy using their BOM file and --master_mod_list_url')
    argparser.add_argument('--bom_sum', type=str, default='',
                           help='an excel sheet in Configuration.xlsx (columns: Name, IP SVN = folder of the IP BOMs, SOC SVN = folder of the hierarchy + project BOMs; '
                                'optional Project BOM = file name, IP SVN Root / SOC SVN Root = repository root that the paths inside the BOMs are relative to, SEC SVN = repository folder of the secured IP files, e.g. .../shura_sec/trunk_IP, with SEC Folders = their folder names, default MASTER_CONF_RTL_IP) '
                                'to check the BOM chain IP BOM -> hierarchy BOM -> project BOM (needs --master_mod_list_url). Writes BOM_Summary.html, then stops (no ticket work)')
    argparser.add_argument('--notify', type=str, default='no',
                           help='Teams notifications after the run, one message per row of the --notify_sheet sheet: no (default) | test (print the messages, send nothing) | yes (send)')
    argparser.add_argument('--notify_sheet', type=str, default='Notify',
                           help='Configuration.xlsx sheet with the notification rules (columns: Name, Type=teams, Target=webhook name, Report=digest|bom|iprelease, optional Sheet, Hierarchy, Assignee, Days, Max, Action)')
    argparser.add_argument('--teams_webhook_file', type=str, default='~/.teams_webhook',
                           help='text file with one "<name>=<Teams Workflows webhook URL>" per line (# = comment); keep it in your home directory and chmod 600 it. The Target column of the Notify sheet names the line to use')
    argparser.add_argument('--notify_proxy', type=str, default='auto',
                           help='how the Teams messages leave the host: auto (default: the http_proxy / https_proxy of the environment, as requests does), no (direct, ignore any proxy variable) or a proxy URL (http://host:port)')
    argparser.add_argument('--notify_force', type=str, default='no',
                           help='yes = send the rows of the Notify sheet now, ignoring their Frequency, Time, Min and Only on change columns (for a manual send)')
    argparser.add_argument('--notify_only', type=str, default='',
                           help='send / print only the rule(s) of the Notify sheet with this Name (comma separated), e.g. to test one channel')
    argparser.add_argument('--dashboard_url', type=str, default='http://mlsl006.eda.renesas.com:8765/',
                           help='address of the dashboard server, used for the "Open the dashboard" buttons of the Teams messages (default http://mlsl006.eda.renesas.com:8765/); '
                                'use the full host name that the other users can open')
    argparser.add_argument('--bom_only', type=str, default='no',
                           help='--bom_sum: yes = stop after writing BOM_Summary.html (no ticket work); no (default) = write it, then continue with the normal run')
    argparser.add_argument('--bom_quality', type=str, default='yes',
                           help='--bom_sum: also check that every file listed in an IP BOM exists in SVN and that its listed revision is not older than the last change in SVN (yes/no; slow for many IPs)')
    argparser.add_argument('--bom_release', type=str, default='yes',
                           help='--bom_sum with --ip_release_sum: yes (default) = an IP BOM revision newer than the last official IP release ticket (Closed / Approved&Closed; '
                                '"BOM File Name" + "BOM File version" of its description) is an error; no = do not check')
    argparser.add_argument('--bom_diff', type=str, default='log',
                           help='--bom_release: compare IP BOMs of two official releases (and the last release with the IP BOM now): no | bom (added / removed / changed files) | '
                                'log (default: also the SVN commits of the changed files). The results are cached in bom_diff_cache.json (a pair of revisions never changes)')
    argparser.add_argument('--ip_dev_sum', type=str, default='',
                           help='sheet(s) of Configuration.xlsx (separated by ;) for the IP development progress pages (IP Central Shelf): columns Name and Manifest = the address of an ip_manifest.yaml, '
                                'OR of a folder: every *manifest*.yaml below it is read (--ip_manifest_depth). Address = SVN over http(s) (read with the Redmine login), '
                                'svn:// / svn+ssh:// / file:// (read with the svn command and its cached login) or a local path; @123 (or ?p=123) pins a revision. One line per IP (or per folder of IPs); '
                                'each sheet = one group of the Summary and one page output/IPDEV_<sheet>.html (overview, catalog, version panel, approval)')
    argparser.add_argument('--ip_maturity_schema', type=str, default='',
                           help='URL / path of a maturity_schema.yaml (levels alpha / beta / ga with design_status, checks_min, coverage_min, docs, blocking_bugs); '
                                'default = the schema of the IP Central Shelf proposal')
    argparser.add_argument('--ip_manifest_depth', type=int, default=4,
                           help='--ip_dev_sum folder rows: how many sub-folder levels are searched for *manifest*.yaml files (default 4)')
    argparser.add_argument('--ip_manifest_history', type=int, default=0,
                           help='--ip_dev_sum: ONE manifest file kept in SVN for all versions of an IP (no folder / tag per version): read the last N '
                                'revisions that changed it (svn log) and make one version per ip.version (its newest revision). Only for a manifest FILE '
                                'without a pinned revision, read with the svn command (svn://, svn+ssh://, file://, or http(s) when svn is installed). '
                                '0 = off (default; the file is read once, its newest content). The optional sheet column History (a number, yes, no) overrides it per row')
    argparser.add_argument('--3ds_sum', dest='ds3_sum', type=str, default='',
                           help='name of a sheet of Configuration.xlsx with 3DS requirement specifications (columns: Name, Action, Object_ID, HTML_File_Name, Security_Context optional): each row '
                                'is read from the 3DEXPERIENCE system and written as an HTML page (output/<HTML_File_Name>.html, left navigation + content); the sheet is a group of the Summary')
    argparser.add_argument('--3ds_cred_file', dest='ds3_cred_file', type=str, default='',
                           help='file with the 3DS login, ONE line "user:password" (keep it readable only by you: chmod 600). Without it: --3ds_cred or the environment variable DS3_CRED')
    argparser.add_argument('--3ds_cred', dest='ds3_cred', type=str, default='',
                           help='3DS login "user:password" (visible in the process list: prefer --3ds_cred_file)')
    argparser.add_argument('--3ds_dump', dest='ds3_dump', type=str, default='no',
                           help='yes = print the key names (and short values, never the content) of the first 3DS answers in the log, to see which facts (who / when modified) 3DS gives for the change tracking')
    argparser.add_argument('--3ds_ticket_write', dest='ds3_ticket_write', type=str, default='yes',
                           help='--3ds_sum, column "Ticket" of the 3DS sheet (one Redmine ticket per specification row): yes (default) = the changes of that specification found in a run '
                                'are added to the journal of its ticket (one note per run); dry = only write the previews output/3DS_ticket_<ticket>.textile.txt (nothing in Redmine)')
    argparser.add_argument('--3ds_reopen', dest='ds3_reopen', type=str, default='yes',
                           help='yes (default) = a 3DS requirement whose CONTENT changed in this run: every open or closed ticket of it gets a journal note listing the content '
                                'changes; a FUNCTIONAL content change also reopens a closed ticket using --3ds_reopen_status, while minor/editorial (English/punctuation) and '
                                'formatting-only changes add a note without changing ticket status; ended tickets (aborted / stopped / suspended ...) are not touched (made with '
                                'the Redmine account of this script; title / revision / maturity / move changes post nothing); no = never change a ticket')
    argparser.add_argument('--3ds_reopen_status', dest='ds3_reopen_status', type=str, default='Feedback,In progress,Assigned,New',
                           help='--3ds_reopen: comma-separated priority list of Redmine open statuses to reopen a closed ticket to on a functional 3DS content change '
                                '(default: "Feedback,In progress,Assigned,New"). Uses the first status allowed by the ticket\'s tracker workflow')
    argparser.add_argument('--3ds_verify', dest='ds3_verify', type=str, default='yes',
                           help='certificate check of the 3DS server: yes (default; the CA list of Python, or the file named by REQUESTS_CA_BUNDLE), the PATH of a PEM file with the Renesas CA '
                                '(recommended on Linux), no = no check (for a first test only: the password is sent over that connection)')
    argparser.add_argument('--3ds_server', dest='ds3_server', type=str, default='3ds.eapp.renesas.com', help='host of 3dpassport / 3dspace (port 443)')
    argparser.add_argument('--3ds_security_context', dest='ds3_secctx', type=str, default='VPLMCreator.BU-0000009.Renesas',
                           help='SecurityContext header of the structure request (a wrong role gives HTTP 500); a row may name its own in the column Security_Context')
    argparser.add_argument('--dft_ticket', type=str, default='',
                           help='DEPRECATED: put the DFT spec summary ticket in the column "DFT Ticket" of the --bom_sum sheet (one per project row; empty = no ticket for that project). '
                                'This option is used for EVERY project only while no row of the sheet has a DFT Ticket, and ignored (with a warning) once one has')
    argparser.add_argument('--dft_sum', type=str, default='auto',
                           help='--bom_sum: the DFT spec dashboard page (output/DFT_Summary.html: table with filters / export / copy, charts) and its separate group "DFTSPEC" in the Summary: '
                                'yes = on, no = off, auto (default) = on for a project that has a DFT Ticket. It is the DEFAULT of the column "DFT Sum" of the --bom_sum sheet (yes / no / auto per project row; an empty cell = this option)')
    argparser.add_argument('--dft_ticket_write', type=str, default='yes',
                           help='the DFT Ticket(s) of the --bom_sum sheet: yes (default) = write the description / journal in Redmine; dry = only write output/DFT_Summary_<ticket>.textile.txt (a preview), nothing in Redmine')
    argparser.add_argument('--bom_diff_max', type=int, default=400,
                           help='--bom_diff: at most this many NEW comparisons per run (the rest follow in the next runs, the cache keeps the done ones)')
    argparser.add_argument('--bom_release_never', type=str, default='error',
                           help='--bom_release: an IP BOM revision that no IP release ticket covers is "not released". error (default) = it counts as an error even when the BOM file '
                                'never had any ticket; info = amber tag only, not counted (use it to avoid a flood of old IPs in the first runs)')
    argparser.add_argument('--master_mod_list_url', type=str, default='',
                           help='http(s) URL (or local path) of the master module list: an Excel file (.xlsx / .xlsm, sheets ModuleList + CommonList, columns "Module Name" / "1st Hierarchy instance" / "x:deleted") or the older text file (header row starts with !NAME, hierarchy column HIER_INS)')
    argparser.add_argument('--clock_spec', type=str, default='',
                           help='http(s) URL (or local path) of the clock spec workbook (ex. RCarX5Lv2_Clock_user.xlsm: sheets Clock_USER, False_USER, Initial_Clocks ...). It is saved as clock_spec.xlsm in the data folder and the Clock tab of Chip_Explorer.html loads it by itself (/api/chip/clock)')
    argparser.add_argument('--master_mod_list_team_column', type=str, default='Function Team',
                           help='title of the function team column of the Excel master module list (default "Function Team"; a title containing "function" and "team" is used when there is no exact match)')
    argparser.add_argument('--master_mod_list_group_column', type=str, default='Synthesis group',
                           help='title of the synthesis group column of the Excel master module list (default "Synthesis group"; a title containing "synthesis" and "group" is used when there is no exact match). '
                                'A module with an empty "1st Hierarchy instance" gets the hierarchy of the other modules of its group')
    argparser.add_argument('--master_mod_list_alias_columns', type=str, default='instance;redmine gen;ut;ct',
                           help='titles (words, separated by ;) of the Excel master module list columns that hold other names of an IP (instance name, '
                                'Redmine Gen / UT / CT names ...). Last-choice classification: a name found in the SUBJECT of a ticket gives the IP(s) '
                                'that own it (one name may belong to several IPs = several hierarchies). Columns with "hierarchy" in the title are ignored')
    argparser.add_argument('--master_mod_list_alias_exclude', default='',
                           help='optional, comma separated words: master-list columns whose title (before any bracket) contains one of them are NOT used as '
                                'alias names, e.g. "pic,leader" to leave out the people columns "CT PIC" / "UT Leader". Default: none (all UT / CT / instance / Redmine Gen columns)')
    argparser.add_argument('--subject_ignore', default='',
                           help='words (comma / space separated) that must never classify a ticket from its subject, e.g. "csd,dv" (tags that are not an IP)')
    argparser.add_argument('--bom_search_depth', type=int, default=3,
                           help='when the BOM file path of an IP release ticket cannot be read, the BOM file NAME is searched in the nearest readable '
                                'parent folder of that path and in its sub-folders down to this depth (default 3, 0 = do not search)')
    argparser.add_argument('--subject_ip_regex', action='append', default=[],
                           help='optional regular expression (repeatable) whose first group is an IP / instance name inside the subject, tried before the '
                                'automatic search (e.g. "^\\[?(\\w+?)_BOM"). Without it every word of the subject, and every _-separated part of a word '
                                '(vcon_BOM_DF1 -> vcon_bom, vcon), is looked up')
    argparser.add_argument('--master_mod_list_sheets', type=str, default='ModuleList;CommonList',
                           help='sheets of the Excel master module list to scan, separated by ; (default: ModuleList;CommonList)')
    argparser.add_argument('--jira_url', type=str, default='',
                           help='base URL of your Jira (ex. https://jira.mycompany.com or https://mycompany.atlassian.net)')
    argparser.add_argument('--jira_sum', type=str, default='',
                           help='excel sheet(s) in Configuration.xlsx with one Jira query per row (columns: JQL, or ProjectName/Status/Priority/Tracker/Assignee/Subject; optional Name, Action)')
    argparser.add_argument('--jira_token', type=str, default='',
                           help='Jira personal access token (Server/Data Center) or API token (Cloud, together with --jira_user = your e-mail)')
    argparser.add_argument('--jira_user', type=str, default='',
                           help='Jira user (default: --username); with --jira_token it is the account e-mail of a Cloud API token')
    argparser.add_argument('--jira_password', type=str, default='',
                           help='Jira password when no token is used (default: --password)')
    argparser.add_argument('--jira_cred', action='append', default=[],
                           help='login of ONE Jira site, repeatable: "<jira url>=<user>:<password>" or "<jira url>=token:<token>"; '
                                'used instead of --jira_user / --jira_password / --jira_token for that site')
    argparser.add_argument('--jira_cred_file', type=str, default='',
                           help='text file with one --jira_cred value per line (# = comment): keeps passwords out of the .csh (chmod 600 it)')
    argparser.add_argument('--jira_hier', type=str, default='auto',
                           help="classify the tickets of --jira_sum sheets by hierarchy like the IP release sheets: yes | no | auto (= yes when --master_mod_list_url is given)")
    argparser.add_argument('--jira_limit', type=int, default=2000,
                           help='maximum number of Jira issues read per query row (default 2000)')
    argparser.add_argument('--jira_info', type=str, default='no',
                           help='yes = write every field / project / issue type / status / priority your Jira login can use in a filter to jira_info.txt, then stop')
    argparser.add_argument('--bug_fields', type=str, default='default',
                           help="custom fields initially shown on --bug_sum pages: 'default', 'all', or a comma list of field names/ids (ex. 'default,Trace tag,183'). Users can change it in the page with the Columns button")
    argparser.add_argument('--data_dir', type=str, default='',
                           help='folder (e.g. a shared disk) that receives Summary.html, output/, the .json data and the fixed pages (My_Work.html ...); '
                                'default: the current folder. Start redmine_dashboard_server.py with the same --dir')
    argparser.add_argument('--workers', type=int, default=8,
                           help='parallel Redmine requests when prefetching tickets (1 = off)')
    argparser.add_argument('--embed_details', type=str, default='no',
                           help="yes = embed description+journals of every ticket (all sheets) in the HTML (slow, works offline); no = load them on click via redmine_dashboard_server.py (fast)")
    argparser.add_argument('--tickets', type=str, default='',
                           help='a list of ticket numbers to be processed (ex. 23008,12345)')
    argparser.add_argument('--username', type=str, default='',
                           help='your redmine user name (ex. a5108520)')
    argparser.add_argument('--password', type=str, default=[],
                           help='your redmine password (ex. 1234)')
    args = argparser.parse_args()
    return args
# Function to format date as "Oct 12, 2024"
def format_date(date_obj):
    # return date_obj.strftime("%b %d, %Y") if isinstance(date_obj, datetime) else date_obj
    return date_obj.strftime("%b %d, %Y")
# Function to convert any date string to Redmine's format (YYYY-MM-DD)
def convert_to_redmine_format(date_string):
    # List of possible date formats that might be passed
    possible_formats = [
        '%Y-%m-%d',       # Redmine format
        '%d-%m-%Y',       # European format
        '%m/%d/%Y',       # US format
        '%B %d, %Y',      # Full Month name format (e.g. October 12, 2024)
        '%b %d, %Y',      # Abbreviated Month name format (e.g. Oct 12, 2024)
        '%d %B %Y',       # Day Month Year format (e.g. 12 October 2024)
        '%d %b %Y',       # Day Abbr Month Year format (e.g. 12 Oct 2024)
        '%Y/%m/%d',       # Slashes with year first
        '%Y.%m.%d',       # Dots with year first
        '%d.%m.%Y',        # European with dots
        '%Y-%m-%d %H:%M:%S'
    ]
    
    # Try each format and attempt conversion
    if pd.isna(date_string) or date_string in ['NaT', 'nan', 'None', '']:
        pass
    else:
        for date_format in possible_formats:
                try:
                    # Parse the input date string based on the current format
                    parsed_date = datetime.strptime(date_string, date_format)
                    
                    # Return the date in Redmine's 'YYYY-MM-DD' format
                    return parsed_date.strftime('%Y-%m-%d')
                except ValueError:
                    # If parsing fails, continue to the next format
                    continue
        # If no format matches, return an error message or raise an exception
        raise ValueError(f"Cannot parse date string: {date_string}")

# Function to create a progress bar in HTML
def create_excel_progress_bar(done_ratio):
    done_ratio = min(max(done_ratio, 0), 100)  # Ensure it is between 0 and 100
    # full_blocks = int(done_ratio / 10)  # Scale to 10-blocks for visibility
    # bar = "█" * full_blocks + " " * (10 - full_blocks)  # Unicode blocks for bar
    # # Set color based on the progress
    if done_ratio >= 70:
        progress_color = 'C1F0C8'  # Green for on-track
    elif done_ratio >= 30:
        progress_color = 'e6c045'  # Yellow for moderate progress
    else:
        progress_color = 'ff9999'  # Red for overdue
    return PatternFill(start_color=progress_color, end_color=progress_color, fill_type="solid")
# Function to create a progress bar in excel
def create_progress_bar(done_ratio):
    done_ratio = min(max(done_ratio, 0), 100)  # Ensure it is between 0 and 100
    return f'<div style="height: 100%; width: 100%; background-color: #ADD8E6; white-space:nowrap; border-radius: 5px; overflow: hidden;"><div style="height: 100%; width: {done_ratio}%; background-color: #C1F0C8; text-align: left; color: black;">{done_ratio}%</div></div>'
# Function to create a progress bar in HTML for time progress
def create_time_progress_bar(start_date, due_date, status):
    current_date = date.today()
    # Calculate total duration and time passed
    total_duration = (due_date - start_date).days
    time_passed = (current_date - start_date).days

    # Calculate percentage of time passed
    if total_duration > 0:
        time_progress = int((time_passed / total_duration) * 100)
        time_progress = min(max(time_progress, 0), 100)  # Ensure between 0 and 100%
    else:
        time_progress = 100  # If due date is in the past

    # Set color based on the progress
    if time_progress >= 70:
        progress_color = '#ff9999'  # Red for overdue
    elif time_progress >= 30:
        progress_color = '#e6c045'  # Yellow for moderate progress
    else:
        progress_color = '#C1F0C8'  # Green for on-track

    # Create the progress bar HTML
    if status in ['Closed','Stopped','Aborted','Approved&Closed']:
        return (
            f'<div style="height: 100%; width: 100%; background-color: #ADD8E6; '
            f'white-space: nowrap; border-radius: 5px; overflow: hidden;">'
            f'<div style="height: 100%; width: 100%; '
            f'background-color: #C1F0C8; text-align: center; color: black; '
            f'line-height: 20px;">{due_date}</div></div>'
        )
    else:
        return (
            f'<div style="height: 100%; width: 100%; background-color: #ADD8E6; '
            f'white-space: nowrap; border-radius: 5px; overflow: hidden;">'
            f'<div style="height: 100%; width: {time_progress}%; '
            f'background-color: {progress_color}; text-align: center; color: black; '
            f'line-height: 20px;">{due_date}</div></div>'
        )

#-----------------------------------------------------------------------------------------------------#
# Issue cache + parallel prefetch: every ticket is requested from Redmine at most once per run
#-----------------------------------------------------------------------------------------------------#
issue_cache = {}        # (issue_id, include) -> redminelib Issue
fetch_workers = 8       # --workers

def get_issue(issue_id, include=None):
    key = (int(float(issue_id)), include)
    iss = issue_cache.get(key)
    if iss is None:
        iss = redmine.issue.get(key[0], include=include) if include else redmine.issue.get(key[0])
        issue_cache[key] = iss
    return iss

def prefetch_issues(ids, include=None):
    """Fetch many issues concurrently into the cache; failures are left for the normal (serial) path to report."""
    todo = []
    for i in ids:
        try:
            k = int(float(i))
        except (TypeError, ValueError):
            continue
        if (k, include) not in issue_cache and k not in todo:
            todo.append(k)
    if len(todo) < 2 or fetch_workers < 2:
        return
    def one(k):
        try:
            get_issue(k, include)
            if include == 'journals':
                get_rendered_html(k)
        except Exception:
            pass
    if include == 'journals':
        get_redmine_web_session()   # log in once, before the threads start
    with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
        list(ex.map(one, todo))

def create_new_ticket(**kwargs):
    issue_cache.clear()   # data is about to change
    # Create the issue
    if pd.isna(kwargs['watcher_id']) or kwargs['watcher_id'] in ['NaT', 'nan', 'None', '']:
        watcher_id_list = None
    else:
        watcher_id_list = [redmine_users_dict.get(x.strip(),'') for x in kwargs['watcher_id'].split(';')]
    ### Process the parent_issue_id: ###
    # If have a specific parent issue id, just go ahead
    # Else, the parent isssue id is retrieved from the parent ticket subject
    if kwargs['parent_issue_id'] not in ['NaT', 'nan', 'None', '']:
        if re.search(r'^[\d\.]+$',str(kwargs['parent_issue_id']).strip()):
           parent_id = int(float(kwargs['parent_issue_id']))
           print('OK')
        else:
            parent_issues = redmine.issue.filter(project_id=kwargs['project_id'],subject=kwargs['parent_issue_id'])
            if parent_issues:
                parent_id_l = [parent_issue.id for parent_issue in parent_issues]
                parent_id = parent_id_l[0]
            else:
                parent_id = 'Error'
                print('--> ERROR: No valid parrent ticket ID found, skip creating for this ticket')
    else:
        parent_id = int(float(kwargs['parent_issue_id']))
    if parent_id != 'Error':
        issue = kwargs['redmine'].issue.create(
            project_id=kwargs['project_id'],
            parent_issue_id=parent_id,
            subject=kwargs['subject'],
            description=kwargs['description'],
            assigned_to_id=kwargs['assignee_id'],  # Optional
            watcher_user_ids=watcher_id_list,
            priority_id=kwargs.get('priority_id','Normal'), 
            tracker_id=kwargs.get('tracker_id','Original issue'),  # Optional
            due_date=kwargs['due_date'],
            start_date=kwargs['start_date'] if (kwargs.get('start_date') and kwargs['start_date']) else datetime.now().strftime('%Y-%m-%d'),
        )
        # Output the created issue details
        print(f"--> Issue #{issue.id} created: {issue.subject}")
        return issue
    else:
        return 'ERROR'

def update_ticket(**kwargs):
    issue_cache.clear()   # data is about to change
    try:
        ### Retrieve the existing ticket ###
        issue = kwargs['redmine'].issue.get(int(float(kwargs['issue_id'])))
        ### Modify the attributes you want to update ###
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['parent_issue_id'])):
            issue.parent_issue_id = int(float(kwargs['parent_issue_id']))
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['subject'])):
            issue.subject = kwargs['subject'] 
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['status_id'])):
            issue.status_id = kwargs['status_id']  
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['assignee_id'])):
            issue.assigned_to_id = kwargs['assignee_id']  
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['tracker_id'])):
            issue.tracker_id=kwargs['tracker_id'] 
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['priority_id'])): 
            issue.priority_id=kwargs['priority_id']
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['start_date'])):
            issue.start_date=kwargs['start_date'] 
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['due_date'])):
            issue.due_date=kwargs['due_date'] 
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['project_id'])):
            issue.project_id=kwargs['project_id'] 
            print(f'Project id: {issue.project_id}')
        ### For post a comment ###
        if not re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['comment'])):
            issue.notes = kwargs['comment']
        ### For description updates ###
        desc_lines = str(kwargs['description']).splitlines()  # Split into multiple lines
        append_lines = []
        if desc_lines:
            desc_en = 0
            for line in desc_lines:
                if pt:=re.search(r'^\s*\[Overwrite\](.*)',line):
                    issue.description = '\n' + pt.group(1)
                    desc_en = 1
                elif pt:=re.search(r'^\s*\[Append\](.*)',line):
                    issue.description += '\n' + pt.group(1)
                    desc_en = 2
                elif desc_en == 1:
                    issue.description += '\n' + line
                elif desc_en == 2:
                    issue.description += '\n' + line
                else:
                    pass
        ### For watchers ###
        if re.search(r'^\s*$|^\s*None\s*$|^\s*nan\s*$',str(kwargs['watcher_id'])): 
            pass
        ### Add watchers ###
        elif '[Add]' in kwargs['watcher_id']:
            for watcher_id in kwargs['watcher_id'].replace('\[Add\]','').split(';'):
                watcher_id = redmine_users_dict.get(watcher_id.strip(),'')
                try:
                    issue.watcher.add(watcher_id)
                    print(f"--> Added: users {watcher_id} to watchers.")
                except Exception as e:
                    print(f"--> Failed to add watchers: {e}")
        ### Remove watchers ###
        elif '[Remove]' in kwargs['watcher_id']:
            for watcher_id in kwargs['watcher_id'].replace('\[Remove\]','').split(';'):
                watcher_id = redmine_users_dict.get(watcher_id.strip(),'')
                try:
                    issue.watcher.remove(watcher_id)
                    print(f"--> Removed: users {watcher_id} from watchers.")
                except Exception as e:
                    print(f"--> Failed to remove watchers: {e}")
        ### Clear all watchers ###
        elif '[Clear]' in kwargs['watcher_id']:
            watcher_id_list = [watcher.id for watcher in issue.watchers]
            print(f"--> Clearing: all watchers.")
            for watcher_id in watcher_id_list:
                try:
                    issue.watcher.remove(watcher_id)
                    print(f"----> Cleared: user {watcher_id} from watchers")
                except Exception as e:
                    print(f"--> Failed to clear watchers: {e}")
        else:
            pass
            
        ### Update the ticket ###
        issue.save()
        print(f'--> Update: #{int(float(kwargs["issue_id"]))} successfully')
        return 'Done'

    except Exception as e:
        print(f'--> Update: #{int(float(kwargs["issue_id"]))}: failed -> {str(e)}')
        return 'Failed'

def delete_ticket(redmine,issue_id):
    issue_cache.clear()   # data is about to change
    issue = redmine.issue.get(issue_id)
    issue.delete()
    print(f'--> Issue #{issue_id} has been deleted.')

def get_all_redmine_issue_attributes(issue_id):
    issue = redmine.issue.get(issue_id)
    # Print all attributes of the issue
    for attr in dir(issue):
        # Ignore special and callable attributes
        if not attr.startswith('_') and not callable(getattr(issue, attr)):
            print(f"{attr}: {getattr(issue, attr)}")

def add_or_update_checklist(issue_id, checklist_subject, is_done=False, position=None, delete=False):
    issue_cache.clear()   # data is about to change
    """
    Adds, updates, or deletes a checklist item for an issue.
    
    :param issue_id: ID of the issue
    :param checklist_subject: The subject of the checklist item (text)
    :param is_done: Boolean indicating if the checklist item is done
    :param position: Position of the checklist item in the list (optional)
    :param delete: Boolean indicating whether to delete the checklist item (optional, default False)
    """
    # Get the issue
    issue = redmine.issue.get(issue_id)

    # Check if the checklist plugin is installed and available on the issue
    if hasattr(issue, 'checklists'):
        checklist_found = False
        # Search for an existing checklist with the same subject
        for checklist in issue.checklists:
            if checklist.subject == checklist_subject:
                checklist_found = True
                
                if delete:
                    # If 'delete' is True, remove the checklist item
                    checklist.delete()
                    print(f"Checklist item '{checklist_subject}' deleted successfully!")
                else:
                    # If not deleting, update the existing checklist item
                    checklist.is_done = checklist.is_done
                    checklist.save()
                    print(f"Checklist item '{checklist_subject}' updated successfully!")
                break

        # If no matching checklist was found, and we are not deleting, create a new one
        if not checklist_found and not delete:
            new_checklist = issue.checklists.create(
                is_done=is_done,
                subject=checklist_subject,
                position=position if position is not None else len(issue.checklists) + 1
            )
            print(f"Checklist item '{new_checklist.subject}' created successfully!")
    
    else:
        print("Checklists not available for this issue. Ensure the plugin is installed and active.")

# Get related tickets
def get_related_tickets(issue):
    try:
        # Check if the issue has relations
        if issue.relations:
            related_tickets = []
            for relation in issue.relations:
                print(f'--> Related ticket: #{relation.issue_to_id}')
                # Check the relation type
                if relation.relation_type in ['relates', 'duplicates', 'blocked']:
                    related_ticket_id = relation.issue_to_id
                    related_tickets.append(related_ticket_id)
            return related_tickets
        else:
            print("No related tickets found.")
            return []

    except Exception as e:
        print(f"Error fetching issue: {e}")
        return []

# Link tickets to ticket
def add_related_tickets(ticket_id,related_ticket_id):
    issue_cache.clear()   # data is about to change
    # Get the existing ticket
    issue = redmine.issue.get(ticket_id, include='relations')

    # Check if the relation already exists
    already_linked = any(rel.issue_id == related_ticket_id for rel in issue.relations)

    if already_linked:
        print(f"--> Ticket {ticket_id} is already linked to {related_ticket_id}")
    else:
        # Add a relation only if it's not already linked
        redmine.relation.create(issue_id=ticket_id, issue_to_id=related_ticket_id, relation_type='relates')
        print(f"--> Ticket {ticket_id} is now linked to {related_ticket_id}")

#-----------------------------------------------------------------------------------------------------#
# Bug Analysis Helper Functions
#-----------------------------------------------------------------------------------------------------#
# Hierarchy names that contain underscores; matched before the single-token patterns.
# Add new ones here (e.g. 'per_xxx'); longest names are tried first.
BUG_MULTI_TOKEN_HIERS = ['per_mp_if', 'per_storage']

def extract_hierarchy(raw_hier):
    """
    Extract the (UPPERCASE) hierarchy name from a raw hierarchy string.
    e.g. u7800hrcarx5h_gpc0_gpc_other -> GPC0
         u7800hrcarx5h_per_mp_if_xxx  -> PER_MP_IF
         u7800hrcarx5h_per_storage_x  -> PER_STORAGE
         05_GPC -> GPC
    """
    if not raw_hier or raw_hier in ['-', '', 'N/A']:
        return 'UNKNOWN'
    raw_hier = str(raw_hier).strip()
    # Pattern 0: known multi-token hierarchies (e.g. per_mp_if, per_storage)
    for h in sorted(BUG_MULTI_TOKEN_HIERS, key=len, reverse=True):
        if re.search(r'(?<![a-z0-9])' + re.escape(h) + r'(?![a-z0-9])', raw_hier.lower()):
            return h.upper()
    # Pattern 1: u<digits>h..._<hierarchy>_...
    m = re.search(r'u\d+h[a-zA-Z0-9]*_([a-zA-Z0-9]+)', raw_hier, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    # Pattern 2: <digits>_<hierarchy> e.g. 05_GPC
    m = re.search(r'\d+_([a-zA-Z0-9]+)', raw_hier, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    # Pattern 3: shura_<hierarchy> or rcarx5h_<hierarchy> or x5h_<hierarchy>
    m = re.search(r'(?:rcarx5h|shura|x5h|x5l)_([a-zA-Z0-9]+)', raw_hier, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    # Fallback: use the raw value uppercased
    return re.sub(r'[^a-zA-Z0-9_]', '', raw_hier).upper() or 'UNKNOWN'

def master_hierarchy(raw_hier):
    """The 1st hierarchy of a hierarchy custom field value (e.g. SHURA field) according to the master module list: the value
    (or one of its words) is a synthesis group or a module name. '' when the master list does not know it."""
    raw = str(raw_hier or '').strip().lower()
    if not raw or raw in ('-', 'n/a') or not (group_hier or mod_hier):
        return ''
    toks = [raw] + [t for t in re.split(r'[\s,;/|]+', raw) if t]
    for tok in toks:                                   # 1) the value is a synthesis group or a module name of the master list
        if tok in group_hier:
            return group_hier[tok]
        if tok in mod_hier:
            return mod_hier[tok]
    # 2) the value is a group written another way (chip id u7808h / u7800h, missing "_grp"): compare without those parts
    def norm(s):
        return re.sub(r'_grp$', '', re.sub(r'^u\d+h', '', s.strip().lower()))
    gidx = {}
    for g, h in group_hier.items():
        gidx.setdefault(norm(g), set()).add(h)
    for tok in toks:
        n = norm(tok)
        if len(n) < 6:
            continue
        hs = gidx.get(n) or set().union(*[v for k, v in gidx.items() if k.startswith(n) or n.startswith(k)] or [set()])
        if len(hs) == 1:
            return next(iter(hs))
    # 3) a word of the value is a hierarchy of the master list (gpc0 / gpc1 are instances of the hierarchy GPC: digits at the end are dropped)
    known = {h.upper() for h in mod_hier.values()}
    for tok in toks[1:] or toks:
        for w in re.split(r'[^a-z0-9]+', re.sub(r'^u\d+h[a-z0-9]*_', '', tok)):
            if w and w not in SUBJECT_STOP:
                for cand in (w, w.rstrip('0123456789')):
                    if cand and cand.upper() in known:
                        return cand.upper()
    return ''

def field_hierarchy(raw_hier):
    """(hierarchy, note) of a hierarchy custom field value. The result must be a '1st Hierarchy instance' of the master module list:
    the master list decides first (synthesis group / module name); else the name taken from the value is mapped to a known hierarchy
    (gpc0 -> GPC: digits at the end are dropped, or another word of the value is a hierarchy); a name the master list does not know gives
    UNKNOWN. Without a master list the name is used as it is."""
    s = str(raw_hier).strip()
    if re.match(r'^\d{1,2}[_\-\s]+[A-Za-z]', s):          # list items of the field "Hierarchy Name of X5Lv2" are numbered like the lead sheet: "05_GPC", "12_HSC_UCI"
        s = re.sub(r'^\d{1,2}[_\-\s]+', '', s)
        sq = re.sub(r'[^A-Z0-9]', '', s.upper())
        for h in sorted({str(x) for x in mod_hier.values()}):      # the name equals a known 1st hierarchy when _ - and spaces are ignored
            if sq and re.sub(r'[^A-Z0-9]', '', h.upper()) == sq:
                return h.upper(), ''
        raw_hier = s
    hier = master_hierarchy(raw_hier)
    if hier:
        return hier, ''
    hier = extract_hierarchy(raw_hier)
    known = {h.upper() for h in mod_hier.values()}
    if not known or hier == 'UNKNOWN' or hier in known:
        return hier, ''
    cands = [hier.rstrip('0123456789')] + [w for w in re.split(r'[^a-z0-9]+', re.sub(r'^u\d+h[a-z0-9]*_', '', str(raw_hier).lower())) if w]
    for c in cands:
        for x in (c.upper(), c.upper().rstrip('0123456789')):
            if x and x in known and x not in {w.upper() for w in SUBJECT_STOP}:
                return x, f'Field value "{str(raw_hier)[:60]}" is not a 1st hierarchy of the master module list as it is: {hier} mapped to {x}'
    return 'UNKNOWN', f'Field value "{str(raw_hier)[:60]}" does not map to a 1st hierarchy of the master module list ({hier} is not one)'

def get_custom_field_value(issue, field_ids, default='-'):
    """
    Get custom field value from a Redmine issue object.
    field_ids: list of integer custom field IDs to check (first match wins).
    """
    if hasattr(issue, 'custom_fields'):
        for cf in issue.custom_fields:
            if cf.id in field_ids:
                val = str(cf.value).strip() if cf.value else ''
                if val and val not in ['None', 'nan', '']:
                    return val
    return default

# Custom fields shown by default in bug analysis pages (IDs: see redmine_custom_fields_data.json)
#   203 ECO Cmd Applied | 209 IP release required | 199 ECO Cmd Path | 198 Bug_after_CN Fix Type
#   121 ECO Release type | 97/207 Approved by | 132 Bug Conclusion Item | 139 Effect to the other products
BUG_DEFAULT_FIELD_IDS = [219, 208, 186, 97, 207, 132, 198, 121, 203, 199, 209, 139]
# Hierarchy fields (first non-empty wins): 219 X5Lv2, 208 SHURA, 186 X5Hv2, 115 Hierarchical name
BUG_HIER_FIELD_IDS = [219, 208, 186, 115]
# 2nd choice when none of those fields has a value: 11 'Module/IP name' (names known to the master module list give hierarchy + function team)
BUG_MODULE_FIELD_ID = 11
BUG_CORE_COLUMNS = ['Project', 'ID', 'Tracker', 'Subject', 'Review', 'Status', 'Hierarchy', '% Done',
                    'Priority', 'Assigned To', 'Start Date', 'Due Date']
# Bug rows are carried through the existing html string buckets as JSON between these markers.
# The real <td> cells are generated at page-write time (build_bug_table), because the set of
# custom-field columns is only known once all tickets of a page have been read.
BUG_ROW_START = '@@BUGROW@@'
BUG_ROW_END = '@@ENDROW@@'
cf_id_to_name = {}      # custom field id -> name (filled from redmine_custom_fields_data.json)
bug_field_tokens = {'default'}

def format_cf_value(val):
    if val is None:
        return ''
    if isinstance(val, (list, tuple)):
        val = ', '.join(str(v) for v in val if v not in (None, ''))
    val = str(val).strip()
    return '' if val in ('None', 'nan') else val

_MULTI_HIER_LOG = [0]

def get_issue_bug_info(issue):
    """
    Extract ALL custom fields of a Redmine issue plus the classified hierarchy.
    Returns {'hierarchy': 'gpc0', 'raw_hierarchy': '...', 'cf': [[id, name, value], ...]}
    """
    cfs = []
    raw_by_id = {}
    for cf in (getattr(issue, 'custom_fields', None) or []):
        try:
            name = str(cf.name).strip()
        except Exception:
            name = cf_id_to_name.get(cf.id, f'CF {cf.id}')
        try:
            value = format_cf_value(cf.value)
        except Exception:
            value = ''
        cfs.append([cf.id, name, value])
        raw_by_id[cf.id] = value
    raw_hier = next((raw_by_id[i] for i in BUG_HIER_FIELD_IDS if raw_by_id.get(i)), '-')
    module_ip = next((c[2] for c in cfs if c[2] and (c[0] == BUG_MODULE_FIELD_ID or re.sub(r'\s+', '', str(c[1]).lower()) == 'module/ipname')), '')
    # A hierarchy field can hold SEVERAL values (a multi-select list: "u7808hshura000, u7800hrcarx5h000_top_nmain, ..."): every value is classified and the ticket belongs to ALL the
    # hierarchies found (listed under each, like an IP release ticket of several hierarchies). Before, only the first value the master list knew decided.
    vals = [v.strip() for v in re.split(r'[;,\n]+', str(raw_hier)) if v.strip()] if raw_hier not in ('', '-', None) else []
    hs, notes, per_val = [], [], []
    for v in vals:
        h1, n1 = field_hierarchy(v)
        per_val.append((v, h1))
        if h1 not in hs:
            hs.append(h1)
        if n1 and n1 not in notes:
            notes.append(n1)
    if len(vals) > 1 and _MULTI_HIER_LOG[0] < 30:                          # the log shows how each value of a multi-valued field was classified (first 30 tickets)
        _MULTI_HIER_LOG[0] += 1
        print(f'--> #{getattr(issue, "id", "?")}: hierarchy field values -> ' + '; '.join(f'{v} => {h}' for v, h in per_val))
    if len(hs) > 1:
        hs = [h for h in hs if h != 'UNKNOWN'] or hs                      # a value the master list does not know is only a note when other values are known
    if hs:
        hier, hnote = ', '.join(hs), '; '.join(notes[:3])
    else:
        hier, hnote = field_hierarchy(raw_hier)
    info = {'hierarchy': hier, 'raw_hierarchy': raw_hier, 'cf': cfs,
            'module_ip': module_ip,
            'has_hier_cf': any(i in raw_by_id for i in BUG_HIER_FIELD_IDS)}      # the field exists on the ticket (even if empty)
    if len(hs) > 1:
        info['hiers'] = hs
    if hnote:
        info['note'] = hnote
    return info

redmine_web = None            # logged-in requests.Session used to read Redmine's rendered HTML
redmine_web_failed = False

def get_redmine_web_session():
    """Log in to the Redmine web UI once (the REST API only returns raw text, not rendered wiki)."""
    global redmine_web, redmine_web_failed
    if redmine_web is not None or redmine_web_failed:
        return redmine_web
    try:
        requests.packages.urllib3.disable_warnings()
        s = requests.Session()
        s.verify = False
        r = s.get(f'{base_redmine_url}/login', timeout=30)
        tok = BeautifulSoup(r.text, 'html.parser').find('input', {'name': 'authenticity_token'})
        data = {'username': username, 'password': password, 'login': 'Login'}
        if tok:
            data['authenticity_token'] = tok.get('value', '')
        r = s.post(f'{base_redmine_url}/login', data=data, timeout=30)
        if '/logout' not in r.text:
            raise RuntimeError('login page did not accept the credentials')
        redmine_web = s
    except Exception as e:
        redmine_web_failed = True
        print(f'--> WARNING: cannot read rendered Redmine pages ({e}); ticket details will be shown as plain text')
    return redmine_web

rendered_cache = {}     # issue id -> (description_html, {journal_id: notes_html})

def get_rendered_html(issue_id):
    key = int(float(issue_id))
    if key not in rendered_cache:
        rendered_cache[key] = _fetch_rendered_html(key)
    return rendered_cache[key]

def _fetch_rendered_html(issue_id):
    """Return (description_html, {journal_id: notes_html}) exactly as Redmine renders them, or (None, {})."""
    s = get_redmine_web_session()
    if s is None:
        return None, {}
    try:
        r = s.get(f'{base_redmine_url}/issues/{issue_id}', timeout=60)
        soup = BeautifulSoup(r.text, 'html.parser')

        def clean(node):
            if node is None:
                return None
            for t in node.select('a.wiki-anchor, div.contextual'):
                t.decompose()
            for a in node.select('a[href]'):
                if a['href'].startswith('/'):
                    a['href'] = base_redmine_url + a['href']
                a['target'] = '_blank'
            for im in node.select('img[src]'):
                if im['src'].startswith('/'):
                    im['src'] = base_redmine_url + im['src']
            return node.decode_contents()

        desc = clean(soup.select_one('div.issue div.description div.wiki'))
        notes = {}
        for n in soup.select('div[id^="journal-"][id$="-notes"]'):
            m = re.match(r'journal-(\d+)-notes', n.get('id', ''))
            if m:
                notes[int(m.group(1))] = clean(n)
        return desc, notes
    except Exception:
        return None, {}

# ---- IP release tickets (--ip_release_sum): hierarchy of an IP release = hierarchy of the modules in its BOM file ----
ip_sheets = []          # sheets given with --ip_release_sum
mod_hier = {}           # master module list: module NAME (lower case) -> HIER_INS (UPPER case)
svn_cache = {}          # url -> file content (None when it could not be read)
sheet_unique = {}       # sheet -> {ticket id: (is_closed, is_overdue)}: totals count a ticket once even if it has several hierarchies
sheet_rows = {}         # sheet -> {ticket id: row data}: source of the flat (non hierarchy) view
BOM_BASENAME_RE = re.compile(r'/([A-Za-z0-9_]+)\.(?:sv|v)(?![A-Za-z0-9_])')
# description-table fields hidden by default in the IP release pages (still selectable with the Columns button)
IP_HIDDEN_FIELDS = {'bom file name', 'bom file path', 'ip top rtl name'}

def svn_read(url):
    """Content of a file kept in SVN: http(s) URL (read with your Redmine/SVN login) or a local path."""
    url = (url or '').strip()
    if not url:
        return None
    if url in svn_cache:
        return svn_cache[url]
    text = None
    try:
        if re.match(r'https?://', url):
            requests.packages.urllib3.disable_warnings()
            r = requests.get(url, auth=(username, password), verify=False, timeout=60)
            if r.status_code == 200:
                text = r.content.decode('utf-8', errors='replace').lstrip('﻿')   # SVN serves raw bytes; drop a UTF-8 BOM
                if '<html' in text[:500].lower():
                    print(f'--> WARNING: {url} returned an HTML page, not the file (login/redirect page?)')
            else:
                print(f'--> WARNING: cannot read {url} (HTTP {r.status_code})')
        elif os.path.exists(url):
            with open(url, 'r', errors='replace') as fh:
                text = fh.read()
        else:
            print(f'--> WARNING: {url} is neither an http(s) URL nor an existing file')
    except Exception as e:
        print(f'--> WARNING: cannot read {url} ({e})')
    svn_cache[url] = text
    return text

svn_dir_cache = {}      # folder URL -> [(entry name, is folder)] (None when the folder cannot be listed)
svn_find_cache = {}     # (folder URL, file name) -> URL found or ''

def svn_listing(durl):
    """Entries of an SVN folder served over http(s) (the HTML index of mod_dav_svn): [(name, is_folder)], None when not readable."""
    durl = durl.rstrip('/') + '/'
    if durl in svn_dir_cache:
        return svn_dir_cache[durl]
    out = None
    try:
        requests.packages.urllib3.disable_warnings()
        r = requests.get(durl, auth=(username, password), verify=False, timeout=60)
        if r.status_code == 200 and 'href' in r.text.lower():
            out = []
            for h in re.findall(r'<a\s+href="([^"]+)"', r.text, re.I):
                if h.startswith(('?', '#', '/', 'http', '.')) or '..' in h:
                    continue
                out.append((requests.utils.unquote(h.rstrip('/')), h.endswith('/')))
    except Exception:
        out = None
    svn_dir_cache[durl] = out
    return out

def svn_find_file(url, fname):
    """The BOM file path of a ticket is wrong or moved: find the file by its NAME. Starts at the nearest readable parent folder of the
    given path and searches its sub-folders breadth-first down to --bom_search_depth (at most 150 folders listed per search).
    The first match is used (the log shows it). Returns the file URL or ''."""
    fname = (fname or '').strip()
    if not fname or '.' not in fname:
        return ''
    parts = url.rstrip('/').split('/')
    m = re.match(r'^(https?://[^/]+/svn/[^/]+)', url)
    root = m.group(1) if m else None
    if not root:
        return ''
    start, ups = '/'.join(parts[:-1]), 0
    while len(start) > len(root) and svn_listing(start) is None and ups < 8:
        start, ups = start.rsplit('/', 1)[0], ups + 1
    if svn_listing(start) is None:
        return ''
    key = (start, fname.lower())
    if key in svn_find_cache:
        return svn_find_cache[key]
    found, queue, listed = '', [(start, 0)], 0
    while queue and not found and listed < 150:
        d, depth = queue.pop(0)
        ents = svn_listing(d) or []
        listed += 1
        for n, is_dir in ents:
            if not is_dir and n.lower() == fname.lower():
                found = d.rstrip('/') + '/' + n
                break
        if not found and depth < args.bom_search_depth:
            queue += [(d.rstrip('/') + '/' + n, depth + 1) for n, is_dir in ents if is_dir and n not in ('tags', 'branches')]
    svn_find_cache[key] = found
    return found

mod_group = {}          # master module list (Excel): module NAME (lower case) -> Synthesis group (fallback hierarchy when "1st Hierarchy instance" is empty)
group_hier = {}         # synthesis group (lower case) -> 1st hierarchy (UPPER case), the most frequent one of the modules of the group
mod_hier_src = {}       # module NAME -> 'synthesis group' when its hierarchy was not in "1st Hierarchy instance"
mod_info = {}           # master module list (Excel): module NAME (lower case) -> {column title: value} of its row (all columns)
mod_team = {}           # master module list (Excel): module NAME (lower case) -> [function team, ...]
mod_alias = {}          # master module list (Excel): other name (instance / Redmine Gen / UT / CT name, lower case) -> {module NAME, ...}
subject_idx_cache = {}
# words that are never taken as an IP name when found alone in a subject / alias column (milestones, generic words, empty values)
SUBJECT_STOP = {'bom', 'ip', 'df1', 'df2', 'df3', 'cf1', 'cf2', 'cf', 'cn', 'dn', 'dn1', 'dn2', 'release', 'rel', 'rtl', 'top', 'eco',
                'bug', 'for', 'the', 'and', 'new', 'update', 'fix', 'req', 'scr', 'ut', 'ct', 'none', 'n/a', 'tbd', 'yes', 'no', 'null'}

def _mod_tf(names):
    """The first rows of the description table of a ticket: its IP modules and (Excel master list) their function teams."""
    row = [['IP Modules', ', '.join(names) or '-']]
    if mod_team:
        teams = []
        for n in names:
            for t in mod_team.get(n, []):
                if t not in teams:
                    teams.append(t)
        row.append(['Function Team', ', '.join(teams) or '-'])
    return row

def row_teams(r):
    """Function teams of a dashboard row (from its 'IP Modules' / 'Function Team' fields); ['UNKNOWN'] when none is known."""
    for k, v in (r.get('tf') or []):
        if k == 'Function Team':
            ts = [t.strip() for t in str(v).split(',') if t.strip() and t.strip() != '-']
            return ts or ['UNKNOWN']
    return ['UNKNOWN']
bin_cache = {}

def read_bytes(url):
    """Raw bytes of a file kept in SVN (http(s) URL, read with your login) or of a local file; None when it cannot be read."""
    url = (url or '').strip()
    if url in bin_cache:
        return bin_cache[url]
    data = None
    try:
        if re.match(r'https?://', url):
            requests.packages.urllib3.disable_warnings()
            r = requests.get(url, auth=(username, password), verify=False, timeout=120)
            if r.status_code == 200:
                data = r.content
            else:
                print(f'--> WARNING: cannot read {url} (HTTP {r.status_code})')
        elif os.path.exists(url):
            with open(url, 'rb') as fh:
                data = fh.read()
        else:
            print(f'--> WARNING: {url} is neither an http(s) URL nor an existing file')
    except Exception as e:
        print(f'--> WARNING: cannot read {url} ({e})')
    bin_cache[url] = data
    return data

def _hdr_key(v):
    return re.sub(r'\s+', ' ', str(v).replace('\xa0', ' ')).strip().lower()

def load_master_mod_list_excel(url):
    """Fill mod_hier from an Excel master module list (.xlsx / .xlsm): in every sheet of --master_mod_list_sheets
    (default ModuleList; CommonList) the IP name is the 'Module Name' column, its hierarchy the '1st Hierarchy instance'
    column; a row with 'x' in the 'x:deleted' column is skipped. All other columns are kept in mod_info."""
    from io import BytesIO
    if re.match(r'https?://', url):
        url = _normalize_bom_url(url)          # a Redmine repository viewer link -> the raw SVN file
    data = read_bytes(url)
    if not data:
        print('--> WARNING: master module list not loaded: IP release / Jira tickets will be classified as UNKNOWN')
        return
    if data[:2] != b'PK':
        print(f'--> WARNING: {url} is not an Excel (xlsx / xlsm) file (login page or wrong link?)')
        return
    try:                                          # the same workbook for the Chip Explorer page (served by the dashboard server: /api/chip/master)
        with open('master_mod_list.xlsx.tmp', 'wb') as _fh:
            _fh.write(data)
        os.replace('master_mod_list.xlsx.tmp', 'master_mod_list.xlsx')
    except OSError as e:
        print(f'--> WARNING: cannot save master_mod_list.xlsx ({e}): the Chip Explorer cannot load the list by itself')
    try:
        book = pd.read_excel(BytesIO(data), sheet_name=None, header=None, dtype=str, engine='openpyxl')
    except Exception as e:
        print(f'--> WARNING: cannot open the master module list as Excel ({e})')
        return
    wanted = [s.strip() for s in re.split(r'[;,]', args.master_mod_list_sheets) if s.strip()]
    avail = {re.sub(r'[\s_]+', '', k).lower(): k for k in book}
    for want in wanted:
        real = avail.get(re.sub(r'[\s_]+', '', want).lower())
        if real is None:
            print(f'--> WARNING: sheet "{want}" not found in the master module list (sheets: {list(book)})')
            continue
        df = book[real]
        hdr = None
        for ridx in range(min(len(df), 40)):          # the title row is not always the first row
            keys = [_hdr_key(v) for v in df.iloc[ridx].tolist() if not pd.isna(v)]
            if 'module name' in keys and '1st hierarchy instance' in keys:
                hdr = ridx
                break
        if hdr is None:
            print(f'--> WARNING: sheet "{real}": no row with the columns "Module Name" and "1st Hierarchy instance"')
            continue
        titles = [('' if pd.isna(v) else str(v).strip()) for v in df.iloc[hdr].tolist()]
        keys = [_hdr_key(t) for t in titles]
        ci_name, ci_hier = keys.index('module name'), keys.index('1st hierarchy instance')
        ci_del = keys.index('x:deleted') if 'x:deleted' in keys else None
        tcol = _hdr_key(args.master_mod_list_team_column)          # function team: the exact title, else a title with "function" and "team"
        ci_team = keys.index(tcol) if tcol in keys else next((i for i, k in enumerate(keys) if 'function' in k and 'team' in k), None)
        if ci_team is None:
            print(f'--> WARNING: sheet "{real}": no function team column (looked for "{args.master_mod_list_team_column}"; '
                  f'set --master_mod_list_team_column to one of: {[t for t in titles if t]})')
        else:
            print(f'### Master module list, sheet {real}: function team column = "{titles[ci_team]}" ###')
        gcol = _hdr_key(args.master_mod_list_group_column)          # synthesis group: the exact title, else a title with "synthesis" and "group"
        ci_group = keys.index(gcol) if gcol in keys else next((i for i, k in enumerate(keys) if 'synthesis' in k and 'group' in k), None)
        apats = [_hdr_key(p) for p in re.split(r'[;,]', args.master_mod_list_alias_columns) if p.strip()]
        ci_alias = [i for i, k in enumerate(keys) if k and i != ci_name and 'hierarchy' not in k
                    and not (args.master_mod_list_alias_exclude and re.search(
                        r'(?<![a-z0-9])(' + '|'.join(re.escape(w.strip().lower()) for w in args.master_mod_list_alias_exclude.split(',') if w.strip()) + r')(?![a-z0-9])',
                        k.split('(')[0]))      # optional: columns to leave out (e.g. "pic,leader"); the part in brackets is a comment
                    and any(re.search(r'(?<![a-z0-9])' + re.escape(p) + r'(?![a-z0-9])', k) for p in apats)]
        if ci_alias:
            print(f'### Master module list, sheet {real}: alias name columns (subject matching) = {[titles[i] for i in ci_alias]} ###')
        n_ok = n_del = n_nohier = 0
        for ridx in range(hdr + 1, len(df)):
            vals = ['' if pd.isna(v) else str(v).strip() for v in df.iloc[ridx].tolist()]
            name, hier = vals[ci_name].lower(), vals[ci_hier]
            if not name:
                continue
            if ci_del is not None and vals[ci_del].lower() == 'x':
                n_del += 1
                continue
            for ci in ci_alias:                      # other names of this IP: one name can be used by several IPs
                for tok in re.split(r'[;,\s]+', vals[ci].lower()):
                    tok = re.sub(r'\.s?v$', '', tok.strip())
                    if len(tok) >= 3 and tok not in SUBJECT_STOP:
                        mod_alias.setdefault(tok, set()).add(name)
            if name not in mod_info:                 # the first sheet wins when a module is in both; every module is kept (My_Task page)
                mod_info[name] = {t: v for t, v in zip(titles, vals) if t and v}
                if ci_team is not None and vals[ci_team] and vals[ci_team] != '-':
                    mod_team[name] = [t.strip() for t in re.split(r'[;,\n]+', vals[ci_team]) if t.strip()]
                if ci_group is not None and vals[ci_group] and vals[ci_group] != '-':
                    mod_group[name] = vals[ci_group]
            if not hier or hier == '-':
                n_nohier += 1
                continue
            if name not in mod_hier:
                mod_hier[name] = hier.upper()
            n_ok += 1
        print(f'### Master module list, sheet {real}: {n_ok} modules ({n_del} deleted rows skipped, {n_nohier} without hierarchy) ###')
    # modules without a "1st Hierarchy instance": use their Synthesis group. The group is mapped to the hierarchy that the other
    # modules of the same group have (most frequent one); a group with no known hierarchy is used as the hierarchy name itself.
    by_group = {}
    for n, h in mod_hier.items():
        if n in mod_group:
            by_group.setdefault(mod_group[n].lower(), []).append(h)
    for g, hs in by_group.items():          # synthesis group -> its 1st hierarchy (used for the hierarchy custom field of the tickets too)
        group_hier[g] = max(sorted(set(hs)), key=hs.count)
    n_grp = 0
    for n in sorted(mod_info):
        if n not in mod_hier and n in mod_group:
            g = mod_group[n]
            mod_hier[n] = group_hier.get(g.lower()) or g.upper()
            mod_hier_src[n] = 'synthesis group'
            n_grp += 1
    print(f'### Master module list: {len(group_hier)} synthesis groups mapped to a 1st hierarchy (e.g. {list(group_hier.items())[:3]}) ###')
    print(f'### Master module list: {len(mod_hier)} modules with a hierarchy (e.g. {list(mod_hier.items())[:3]}), '
          f'{n_grp} of them taken from the synthesis group; {len(mod_team)} with a function team ###')

MASTER_IP_FILE = 'master_ip_list.json'      # read by the dashboard server for the My_Task page

def write_master_ip_json(url):
    """Save the IP info of the master module list (name, hierarchy, function team and every other column of its row) so the
    My_Task page of the dashboard server can offer the IPs without reading the master list itself."""
    names = sorted(set(mod_hier) | set(mod_info))
    if not names:
        return
    mods = [{'name': n, 'hier': mod_hier.get(n, ''), 'group': mod_group.get(n, ''), 'teams': mod_team.get(n, []),
             'info': mod_info.get(n, {})} for n in names]
    try:
        with open(MASTER_IP_FILE + '.tmp', 'w') as fh:           # temp file + replace: the server never reads a half written file
            json.dump({'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'source': url, 'modules': mods}, fh)
        os.replace(MASTER_IP_FILE + '.tmp', MASTER_IP_FILE)
        print(f'### {len(mods)} IPs written to {MASTER_IP_FILE} (My_Task page) ###')
    except Exception as e:
        print(f'--> WARNING: cannot write {MASTER_IP_FILE} ({e})')

def load_master_mod_list(url):
    """Fill mod_hier from the master module list. Excel file (.xlsx / .xlsm): sheets ModuleList + CommonList.
    Older text format: header row starts with !NAME, hierarchy is the HIER_INS column."""
    if re.search(r'\.(xlsx|xlsm)$', url.strip().split('?')[0], re.I):
        return load_master_mod_list_excel(url)
    text = svn_read(url)
    if not text:
        print('--> WARNING: master module list not loaded: IP release tickets will be classified as UNKNOWN')
        return
    cols = None
    hi = None
    for line in text.splitlines():
        if line.lstrip('﻿ \t').upper().startswith('!NAME'):
            cols = [c.strip().upper() for c in (line.split('\t') if '\t' in line else line.split())]
            hi = cols.index('HIER_INS') if 'HIER_INS' in cols else None
            continue
        if cols is None or hi is None or not line.strip() or line.lstrip().startswith(('#', '!')):
            continue
        cells = line.split('\t') if '\t' in line else line.split()
        if len(cells) <= hi:
            continue
        name, hier = cells[0].strip().lower(), cells[hi].strip()
        if name and hier and hier != '-':
            mod_hier[name] = hier.upper()
    print(f'### Master module list: {len(mod_hier)} modules with a hierarchy (e.g. {list(mod_hier.items())[:3]}) ###')
    if cols is None:
        print('--> WARNING: no header row starting with !NAME found in the master module list')
    elif hi is None:
        print('--> WARNING: no HIER_INS column found in the master module list')

def subject_index():
    """name (lower case) -> sorted module NAMEs that own it: the module name itself plus the instance / Redmine Gen / UT / CT names."""
    if 'idx' not in subject_idx_cache:
        idx = {}
        for n in set(mod_hier) | set(mod_info):
            idx.setdefault(n, set()).add(n)
        for a, ns in mod_alias.items():
            idx.setdefault(a, set()).update(ns)
        subject_idx_cache['idx'] = {k: sorted(n for n in v if n in mod_hier) for k, v in idx.items() if any(n in mod_hier for n in v)}
        subject_idx_cache['rx'] = []
        for p in args.subject_ip_regex:
            try:
                subject_idx_cache['rx'].append(re.compile(p, re.I))
            except re.error as e:
                print(f'--> WARNING: --subject_ip_regex "{p}" ignored ({e})')
    return subject_idx_cache['idx']

def subject_ip_names(subject):
    """Module NAMEs found in a ticket subject (last-choice classification). Candidates: the first group of every --subject_ip_regex,
    then every word of the subject. Of a word like vcon_BOM_DF1 the longest _-separated part known to the master list wins
    (vcon_bom_df1, vcon_bom / bom_df1, then vcon / bom / df1); single parts must have 3+ characters and not be a generic word.
    A name owned by several IPs gives all of them."""
    idx = subject_index()
    full = str(subject or '').lower()
    if not idx or not full:
        return []
    return _subject_names(full, idx)           # every word of the subject, [bracket] tags included (as before)

def _subject_names(text, idx):
    ignore = {w.strip().lower() for w in re.split(r'[;,\s]+', args.subject_ignore or '') if w.strip()}
    cands = []
    for rx in subject_idx_cache['rx']:
        for m in rx.finditer(text):
            if m.groups() and m.group(1):
                cands.append(m.group(1))
    cands += re.findall(r'[a-z0-9_]+', text)
    out = []
    for tok in cands:
        segs = [s for s in tok.split('_') if s]
        for ln in range(len(segs), 0, -1):          # longest piece first
            hit = False
            for st in range(len(segs) - ln + 1):
                piece = '_'.join(segs[st:st + ln])
                if piece in idx and piece not in ignore and (ln > 1 or (len(piece) >= 3 and piece not in SUBJECT_STOP)):
                    hit = True
                    for n in idx[piece]:
                        if n not in out:
                            out.append(n)
            if hit:
                break
    return out

def narrow_by_subject_hier(names, subject):
    """(names, hiers, note). An IP name of a subject can belong to several hierarchies (a common IP such as FBA). When the same subject also names
    one of those hierarchies (e.g. [FBA] ... [WAVE6]), only that hierarchy (and the IPs in it) is kept; the note says why. Otherwise unchanged, note ''."""
    hiers = sorted({mod_hier[n] for n in names})
    if len(hiers) < 2:
        return names, hiers, ''
    text = str(subject or '').lower()
    ignore = {w.strip().lower() for w in re.split(r'[;,\s]+', args.subject_ignore or '') if w.strip()}
    named = [h for h in hiers if h.lower() not in SUBJECT_STOP and h.lower() not in ignore
             and re.search(r'(?<![a-z0-9])' + re.escape(h.lower()) + r'(?![a-z0-9])', text)]
    if not named:
        return names, hiers, ''
    keep = [n for n in names if mod_hier[n] in named]
    note = (f'Subject names the hierarchy {", ".join(named)}: narrowed from {len(hiers)} hierarchies '
            f'({", ".join(hiers[:6])}{" ..." if len(hiers) > 6 else ""}) of the IP name(s) found in the subject ({", ".join(names[:4])}{" ..." if len(names) > 4 else ""})')
    return keep, named, note

def apply_subject_hier(info, subject, label, tid):
    """LAST choice: a ticket still UNKNOWN after the custom field / BOM / text search gets its hierarchies (and function teams)
    from the IP / instance names found in its subject. When the subject also names one of the hierarchies of a multi-hierarchy IP, only
    that hierarchy is used (info['note'] explains). Changes info in place."""
    if (info.get('hiers') or [info.get('hierarchy')]) != ['UNKNOWN'] or not mod_hier:
        return info
    names = subject_ip_names(subject)
    if not names:
        return info
    names, hiers, note = narrow_by_subject_hier(names, subject)
    rest = (info.get('tf') or [])[len(_mod_tf([])):]
    info['hiers'] = hiers
    info['hierarchy'] = ', '.join(hiers)
    info['tf'] = _mod_tf(names) + rest
    if note:
        info['note'] = note
    print(f'--> {label} #{tid}: classified from the subject "{str(subject)[:60]}": {hiers} <- {names[:6]}' + (f' ({note})' if note else ''))
    return info

def bom_ip_names(text):
    """All <name> of *MASTER_RTL*/.../<name>.v|.sv paths in a BOM file (commented lines ignored), in order, unique."""
    names = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith('#') or 'MASTER_RTL' not in s:
            continue
        for m in BOM_BASENAME_RE.finditer(s):
            n = m.group(1).lower()
            if n not in names:
                names.append(n)
    return names

_NL = ''          # stands for a line break inside a table cell once _join_rows has put the row on one line

def _join_rows(desc):
    """A Textile table cell may run over several lines (|BOM File Name |a.csh / b.csh / c.csh| written on 3 lines): the row starts with '|' and ends on the line that ends with '|'.
    The lines of such a row are put on ONE line (the line breaks inside the cell kept as _NL, turned back by _tx_cell / parse_desc_table), so that every reader that works line by line sees the whole row."""
    out, cur = [], None

    def close():                                     # a row that never got its closing '|' (the next row or a blank line came first) is closed here
        nonlocal cur
        out.append(cur if cur.rstrip().endswith('|') and len(cur.strip()) > 1 else cur.rstrip() + '|')
        cur = None
    lines = str(desc or '').replace('\r', '').split('\n')
    for i, ln in enumerate(lines):
        s = ln.strip()
        if cur is not None:
            if s.startswith('|') or not s:           # a new row, or a blank line (= end of the table): the open row is over
                close()
            else:
                cur += _NL + s
                if s.endswith('|'):
                    close()
                elif cur.count(_NL) > 30:            # a broken row must not swallow the rest of the description
                    out.extend(cur.split(_NL))
                    cur = None
                continue
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ''
        if s.startswith('|') and not (s.endswith('|') and len(s) > 1):
            cur = s                                  # a row that goes on in the next line(s)
        elif len(s) > 2 and s.startswith('|') and s.endswith('|') and '|' not in s[1:-1] and nxt and not nxt.startswith('|'):
            cur = s                                  # '|BOM File Path |' alone on its line, the value (links ...) on the lines below, closed by the '|' that ends the last one
        else:
            out.append(ln)
    if cur is not None:
        close()
    return '\n'.join(out)

def _merge_ip_cols(desc):
    """A release ticket whose key / value table has one COLUMN per IP (|IP Name|abppv|abapv|, |BOM File Name|a.csh|b.csh|, |IP RTL updates|NO|YES| ...) is rewritten as the
    2 cell key / value table that all readers know: the IP columns are merged into one cell (equal cells once; Yes/No cells: YES when one of them is YES; the others joined
    with ', ', so 'several files in one cell' applies). The facts of the IPs are therefore shared, only the BOM files stay separate."""
    text = _join_rows(desc)
    if not re.search(r'bom|csh|ip name', text.lower()):
        return text
    out, tbl = [], []

    def flush():
        if not tbl:
            return
        first = [c for c in tbl[0].strip().strip('|').split('|')]
        keys = [_tx_cell(r.strip().strip('|').split('|')[0])[0].lower() for r in tbl]
        hdr_like = any(re.search(r'bom file|ip name|hierarchy|revision|version|\brev\b|\bver\b|path|link|url|location|\bbom\b', _tx_cell(c)[0].lower()) for c in first[1:])      # header words in the other cells = a one-row-per-file table: not this layout
        if len(first) >= 3 and any(k.startswith('ip name') or re.search(r'\bbom\b|\bcsh\b', k) for k in keys) and not hdr_like:
            for row in tbl:
                cells = row.strip().strip('|').split('|')
                if len(cells) < 3:
                    out.append(row)
                    continue
                vals = [c.strip() for c in cells[1:]]
                tc = [_tx_cell(c) for c in vals]
                if all(x == tc[0] for x in tc):
                    m = vals[0]
                elif all(re.match(r'(?i)^(yes|no|none|n/a)$', x[0]) for x in tc):
                    m = 'YES' if any(x[0].lower() == 'yes' for x in tc) else vals[0]
                else:
                    m = ', '.join(v for v in vals if v)
                out.append('|' + cells[0].strip() + '|' + m + '|')
        else:
            out.extend(tbl)
        tbl.clear()
    for ln in text.replace('\r', '').split('\n'):
        s = ln.strip()
        if s.startswith('|') and s.endswith('|') and len(s) > 2:
            tbl.append(ln)
        else:
            flush()
            out.append(ln)
    flush()
    return '\n'.join(out)

def parse_desc_table(desc):
    """The '|key | value |' table of an IP release description -> [[key, value], ...] (order kept).
    - a row is key + value (exactly 2 cells); a value may continue on the following lines until a line ends with '|'
    - tables are separated by blank / text lines; only the table that has a BOM row ('BOM File Version', 'BOM File Path'...)
      is used. Other tables, e.g. the 'Design updates summary' (|1|issue|text|revisions|), are ignored.
      A ticket without any BOM row falls back to all its key/value tables."""
    desc = _merge_ip_cols(desc)
    blocks, block = [], []
    cur, cur_lines = None, 0

    def end_block():
        nonlocal block
        if block:
            blocks.append(block)
        block = []

    def add_row(row):
        row = row.replace(_NL, '\n').strip()
        if row.startswith('||'):                  # Jira wiki header cells: ||key|value|  ->  |key|value|
            row = row.replace('||', '|')
        row = re.sub(r'\[([^\]|]*)\|([^\]]+)\]', r'\2', row)       # Jira link [label|url]: its '|' is not a cell separator
        cells = [c.strip() for c in row[1:-1].split('|')]
        if len(cells) != 2:                      # not a key / value row (e.g. a 4 column summary row)
            return
        key = re.sub(r'^[_<>=^~]*\.\s*', '', re.sub(r'\s+', ' ', cells[0])).strip(' *:')
        if not key or set(key) <= set('-: ') or key.isdigit():
            return
        block.append([key, re.sub(r'[ \t]*\n[ \t]*', '\n', cells[1]).strip()])

    for line in (desc or '').splitlines():
        s = line.strip()
        if cur is not None:                      # inside a row whose value continues on the next line(s)
            cur += '\n' + s
            cur_lines += 1
            if s.endswith('|'):
                add_row(cur)
                cur = None
            elif cur_lines > 15:                 # a broken row must not swallow the rest of the description
                cur = None
            continue
        if s.startswith('|') and len(s) > 1:
            if s.endswith('|') and len(s) > 2:
                add_row(s)
            else:
                cur, cur_lines = s, 0
        else:
            end_block()                          # blank line / text line: the table is over
    end_block()
    chosen = [b for b in blocks if any('bom' in k.lower() for k, _ in b)] or blocks
    fields, seen = [], {}
    for b in chosen:
        for key, val in b:
            n = seen.get(key.lower(), 0) + 1
            seen[key.lower()] = n
            fields.append([key if n == 1 else f'{key} ({n})', val])
    return fields

ip_rel_extra = {}       # IP release ticket id -> {'summary', 'other'}: free text of the description (outside the |key|value| table), for the "What changed" panel

def release_extra(desc):
    """'Design updates summary' and '[Other Update]' texts of an IP release description (short, textile links reduced to their label)."""
    desc = _merge_ip_cols(desc)
    def clean(block):
        out = []
        for ln in block.splitlines():
            ln = ln.strip()
            if ln.startswith('|'):
                ln = ' - '.join(c.strip() for c in ln.strip('|').split('|') if c.strip())
            ln = re.sub(r'"([^"]+)":https?://\S+', r'\1', ln)
            if ln:
                out.append(ln)
        return '\n'.join(out).strip()
    def real(t):
        return bool(t) and t.strip(' .-*').lower() not in ('', 'none', 'n/a', 'na', 'no')
    res = {}
    d = str(desc or '').replace('\r', '')
    m = re.search(r'design\s+updates?\s+summary[\s*:_]*(.*?)(?:\n[ \t]*\n|\n[ \t]*\*?\[|\Z)', d, re.I | re.S)
    if m and real(clean(m.group(1))):
        res['summary'] = clean(m.group(1))[:900]
    m = re.search(r'\[\s*other\s+updates?\s*\][\s*]*\n(.*?)(?:\n[ \t]*\n|\Z)', d, re.I | re.S)
    if m and real(clean(m.group(1))):
        res['other'] = clean(m.group(1))[:600]
    kv2, flags2 = {}, []             # |key|value| rows of ANY table of the description (the main table only holds the table that has the BOM rows)
    for line in d.splitlines():
        s = line.strip()
        if not (s.startswith('|') and s.endswith('|') and len(s) > 2):
            continue
        cells = [re.sub(r'^[_<>=^~]*\.\s*', '', c.strip()) for c in s.strip('|').split('|')]
        if len(cells) != 2:
            continue
        k = re.sub(r'\s+', ' ', cells[0]).strip(' *:')
        mv = re.match(r'(?i)\s*(yes|no|none|n/a)\b', cells[1])
        if k.lower() in ('design bugs fixed', 'design bugs open', 'ut verification summary'):
            kv2[k.lower()] = cells[1].replace(_NL, ' ').strip()
        elif mv and re.search(r'(?i)(updates?|addition/deletion)$', k):
            flags2.append([re.sub(r'(?i)\s+updates?$', '', k), mv.group(1).upper()])
    if kv2:
        res['kv'] = kv2
    if flags2:
        res['flags'] = flags2
    files = bom_files(d)
    if files:
        res['files'] = files
    return res

ip_ignored = {}          # IP release sheet -> ids of the tickets left out because the description has no BOM file name / version / path

def ip_release_has_bom_info(desc):
    """True when the description of an IP release ticket gives the BOM file NAME, its VERSION (revision) and its PATH (SVN link): in a one-row-per-file table (header 'BOM file' / 'BOM file revision|version' /
    'BOM file path'), in the old key / value rows ('BOM File Name', 'BOM File version', 'BOM file path'), or in the multi-IP release table; the keywords are matched loosely (see bom_file_table / bom_file_kv).
    At least one file must be complete. An unreadable description keeps the ticket."""
    desc = _merge_ip_cols(desc)
    try:
        for _n, (rev, url) in bom_files(desc).items():
            if rev is not None and url:
                return True
        for r in ip_release_table(desc):
            if r.get('file') and r.get('rev') is not None and r.get('url'):
                return True
    except Exception:
        return True
    return False

def ip_ticket_has_bom_info(issue):
    try:
        desc = str(issue.description or '')
    except Exception:
        desc = ''
    if not desc:
        try:
            desc = str(redmine.issue.get(issue.id).description or '')
        except Exception:
            return True                       # cannot read the description: keep the ticket
    return ip_release_has_bom_info(desc)

IP_REL_KEYWORDS = re.compile(r'bom|.csh|ip name|ip release|release number|ip top rtl', re.I)

def ip_ticket_has_keywords(issue):
    """True when the description of the ticket looks like an IP release (BOM, .csh, IP Name, IP release, release number, IP TOP RTL). Such a ticket whose BOM table cannot be read is NOT dropped: it is listed with the
    hierarchy UNKNOWN so that somebody checks it. An empty description (nothing to check) or a text without these words is still left out."""
    try:
        desc = str(issue.description or '')
        if not desc:
            desc = str(redmine.issue.get(issue.id).description or '')
    except Exception:
        return True
    return bool(IP_REL_KEYWORDS.search(desc))

def bom_file_kv(desc):
    """Old format of a release ticket: key / value rows '|BOM File Name|x.csh|', '|BOM File version|r925|', '|BOM file path|<svn link>|' -> {file name (lower): (revision | None, svn url)}.
    Several files in one cell: names are taken in order, revisions / links are matched by order (one revision for all when there is only one)."""
    desc = _merge_ip_cols(desc)
    kv = {}
    for line in str(desc or '').replace('\r', '').splitlines():
        s = line.strip()
        if not (s.startswith('|') and s.endswith('|') and len(s) > 2):
            continue
        cells = s.strip('|').split('|')
        if len(cells) != 2:
            continue
        k = re.sub(r'\s+', ' ', _tx_cell(cells[0])[0]).strip(' :').lower()
        if re.search(r'\bbom\b|\bcsh\b', k) and not re.search(r'dft|designer|top rtl', k) and k not in kv:      # any key about the BOM ('BOM File Name', 'IP BOM revision', 'BOM link' ...)
            kv[k] = _tx_cell(cells[1])
    pk = lambda k: bool(re.search(r'path|url|link|location', k))
    rk = lambda k: bool(re.search(r'version|revision|\brev\b|\bver\b', k))
    nm = next((v for k, v in kv.items() if re.search(r'name', k) and not pk(k) and not rk(k)), None) or next((v for k, v in kv.items() if not pk(k) and not rk(k)), None)
    pv = next((v for k, v in kv.items() if pk(k)), ('', []))
    names = [t.strip('+*,;').lower() for t in re.split(r'[\s,;]+', nm[0]) if _BOMF_RX.fullmatch(t.strip('+*,;'))] if nm else []
    if not names:                                           # no name row: the file names are in the links of the path row
        names = [u.split('?')[0].rstrip('/').rsplit('/', 1)[-1].lower() for u in pv[1] if _BOMF_RX.search(u.split('?')[0])]
    if not names:
        return {}
    names = list(dict.fromkeys(names))                      # a file listed twice is one file
    rv = next((v for k, v in kv.items() if rk(k)), ('', []))
    revs = [int(x) for x in re.findall(r'\br?(\d+)\b', rv[0])]
    pair = lambda txt: {m.group(1).lower(): int(m.group(2)) for m in re.finditer(r'([\w.\-+]+\.(?:csh|bom))\s*[(\[]\s*r?(\d+)\s*[)\]]', txt, re.I)}
    prs = {**(pair(nm[0]) if nm else {}), **pair(rv[0])}    # the revision written next to the file name, 'a.csh (r41764)': the version cell wins over the name cell
    urls = list(pv[1]) or list(rv[1])
    out = {}
    for i, n in enumerate(names):
        r_ = prs.get(n)
        if r_ is None:
            r_ = revs[i] if len(revs) == len(names) else (revs[0] if revs and len(set(revs)) == 1 else None)       # by position, or one revision for all
        u_ = next((u for u in urls if u.rstrip('/').lower().endswith(n)), '') or (urls[i] if len(urls) == len(names) else '')
        out[n] = (r_, u_)
    return out

_BOMF_RX = re.compile(r'[\w.\-+]+\.(?:csh|bom)\b', re.I)

def bom_file_table(desc):
    """BOM files listed in ANY table of the description, one row per file -> {file name (lower): (revision | None, svn url)}. Columns are found by their header words, in any
    order and with any wording: the file column ('BOM file', 'IP BOM', 'File name' ...), a revision column ('revision', 'version', 'rev'), a path column ('path', 'url', 'link',
    'location'); a DFT column is never taken. A table without such a header is read by its VALUES: a row with one file name (.csh / .bom) and a revision (r123, 123, or a link
    ?p=123). The file name may also come from the link of the path cell; the revision from ?p=N / @N of a link."""
    out, blocks, blk = {}, [], []
    for line in _join_rows(desc).split('\n'):
        s = line.strip()
        if s.startswith('|') and s.endswith('|') and len(s) > 2:
            blk.append(s)
        else:
            if blk:
                blocks.append(blk)
            blk = []
    if blk:
        blocks.append(blk)
    isp = lambda h: bool(re.search(r'path|url|link|location|address|svn', h))
    isr = lambda h: bool(re.search(r'revision|version|\brev\b|\bver\b', h))
    nodft = lambda h: not re.search(r'dft|designer|top rtl', h)
    pick = lambda hdr, pred: next((i for i, h in enumerate(hdr) if pred(h) and 'bom' in h and nodft(h)), None) or next((i for i, h in enumerate(hdr) if pred(h) and nodft(h)), None)
    for b in blocks:
        rows = [[_tx_cell(c) for c in r.strip('|').split('|')] for r in b]
        hdr = [re.sub(r'^[_<>=^~]*\.\s*', '', t).lower() for t, _ in rows[0]]
        pi, ri = pick(hdr, isp), pick(hdr, isr)
        fi = next((i for i, h in enumerate(hdr) if re.search(r'bom|csh|file|name', h) and not isp(h) and not isr(h) and not re.search(r'ip name|dft|designer|top rtl|module', h)), None)
        has_hdr = fi is not None and (ri is not None or pi is not None) and not any(_BOMF_RX.search(h) for h in hdr)
        for r in (rows[1:] if has_hdr else rows):
            urls = [u for _t, us in r for u in us]
            if has_hdr:
                m = _BOMF_RX.search(r[fi][0]) if fi < len(r) else None
                name = m.group(0).lower() if m else next((u.split('?')[0].rstrip('/').rsplit('/', 1)[-1].lower() for u in urls if _BOMF_RX.search(u.split('?')[0])), '')
                if not name:
                    continue
                cell_r = r[ri] if ri is not None and ri < len(r) else ('', [])
                cell_p = r[pi] if pi is not None and pi < len(r) else ('', [])
                mr = re.search(r'\br?(\d+)\b', cell_r[0])
                url = (cell_p[1][0] if cell_p[1] else (cell_p[0] if cell_p[0].startswith('http') else '')) or next((u.split('?')[0] for u in urls if _BOMF_RX.search(u.split('?')[0])), '')
            else:
                hits = [i for i, (t, _u) in enumerate(r) if _BOMF_RX.fullmatch(t.split()[0] if t.split() else '')]
                if len(hits) != 1:
                    continue                                      # none, or several files in one row (a key / value row: read by bom_file_kv)
                name = r[hits[0]][0].split()[0].lower()
                mr = next((re.search(r'(\d+)', t) for i, (t, _u) in enumerate(r) if i != hits[0] and re.fullmatch(r'-?r?\d+', t.replace(' ', ''))), None)
                url = next((u.split('?')[0] for u in urls if _BOMF_RX.search(u.split('?')[0])), '')
                if not mr:
                    continue
            if not mr:
                mr = next((re.search(r'[?&]p=(\d+)', u) or re.search(r'@(\d+)$', u) for u in urls if re.search(r'[?&]p=(\d+)|@(\d+)$', u)), None)
            out[name] = (int(mr.group(1)) if mr else None, url)
    return out

def bom_files(desc):
    """All BOM files of a description {name: (revision, url)}: the table readers first, the key / value rows fill in what is missing (a table entry without revision or link is completed)."""
    kv, tb = bom_file_kv(desc), bom_file_table(desc)
    out = dict(kv)
    for n, (r, u) in tb.items():
        o = out.get(n)
        out[n] = (r if r is not None else (o[0] if o else None), u or (o[1] if o else ''))
    return out

def _tx_cell(c):
    """A cell of a Textile table as plain text + the web links inside it. Textile marks are removed (cell attributes `_.` `~.` `{background:..}.`, spans `%{color:..} x%`,
    bold, code, underline, `"label":url` links), so a ticket written by hand with or without styles reads the same."""
    raw = str(c).replace(_NL, '\n').strip()
    urls = [u.rstrip('+.,;)') for u in re.findall(r'https?://[^\s|<>"\']+', raw)]
    t = re.sub(r'^[_<>=^~]*(?:\{[^}]*\}|\([^)]*\)|\[[^\]]*\])*\.\s+', '', raw)
    t = re.sub(r'%\{[^}]*\}(.*?)%', r'\1', t, flags=re.S)
    t = re.sub(r'"([^"]+)":https?://\S+', r'\1', t)
    t = re.sub(r'\+\{[^}]*\}', '', t)
    t = re.sub(r'(?<!\w)\*([^*\n]+)\*(?!\w)', r'\1', t)
    t = re.sub(r'@([^@\n]+)@', r'\1', t)
    return re.sub(r'\s+', ' ', t).strip(' +'), urls

def ip_release_table(desc):
    """The multi-IP release table of a new style IP release ticket: one row per BOM file, header cells (any order) Hierarchy | IP Name | IP Release No. | BOM file | BOM file path |
    IP TOP RTL name | BOM file revision | DFT spec file | Updates | Design bugs fixed | Design bugs open | UT verification | Designer. -> [{'hier', 'ip', 'rel', 'file', 'url', 'top', 'rev',
    'updates' [the YES items], 'fixed', 'open', 'ut', 'designer'}]; [] when the description has no such table (the old key / value format)."""
    blocks, block = [], []
    for ln in _join_rows(desc).split('\n'):                    # rows that run over several lines are one line now
        s = ln.strip()
        if s.startswith('|') and len(s) > 2:
            block.append(s)
        elif block:
            blocks.append(block)
            block = []
    if block:
        blocks.append(block)
    out = []
    for blk in blocks:
        hdr = [_tx_cell(c)[0].lower() for c in blk[0].strip().strip('|').split('|')]

        def col(pred):
            return next((i for i, h in enumerate(hdr) if pred(h)), None)
        ci = {'hier': col(lambda h: h == 'hierarchy'), 'ip': col(lambda h: h.startswith('ip name')), 'rel': col(lambda h: 'release' in h and 'bom' not in h),
              'file': col(lambda h: h.startswith('bom file') and not re.search(r'path|revision|version', h)), 'path': col(lambda h: h.startswith('bom file') and 'path' in h),
              'top': col(lambda h: 'top rtl' in h), 'rev': col(lambda h: h.startswith('bom') and bool(re.search(r'revision|version|\brev\b', h))),
              'upd': col(lambda h: h.startswith('update')), 'fixed': col(lambda h: 'fixed' in h), 'open': col(lambda h: 'bugs open' in h or h.endswith(' open')),
              'ut': col(lambda h: h.startswith('ut')), 'des': col(lambda h: 'designer' in h)}
        if ci['hier'] is None or ci['ip'] is None or ci['file'] is None:
            continue
        for row in blk[1:]:
            cells = [_tx_cell(c) for c in row.strip().strip('|').split('|')]

            def get(k):
                i = ci.get(k)
                return cells[i] if i is not None and i < len(cells) else ('', [])
            ft, fu = get('file')
            pt, pu = get('path')
            url = pu[0] if pu else (pt if pt.startswith('http') else (fu[0] if fu else ''))
            fname = (ft.split() or [''])[0].lower() or (url.split('?')[0].rstrip('/').rsplit('/', 1)[-1].lower() if url else '')
            if not fname or get('hier')[0] in ('', '-'):
                continue
            rt, ru = get('rev')
            mr = re.search(r'\br?(\d+)\b', rt) or next((re.search(r'[?&]p=(\d+)', u) for u in ru if re.search(r'[?&]p=(\d+)', u)), None)
            ups = [x.strip() for x in re.split(r'[;,/]+', get('upd')[0]) if x.strip() and x.strip().lower() not in ('none', '-', 'no', 'n/a')]
            out.append({'hier': get('hier')[0], 'ip': get('ip')[0], 'rel': get('rel')[0], 'file': fname, 'url': url, 'top': get('top')[0],
                        'rev': int(mr.group(1)) if mr else None, 'updates': ups, 'fixed': get('fixed')[0], 'open': get('open')[0], 'ut': get('ut')[0], 'designer': get('des')[0]})
    return out

_CHK_WARN = [False]

def hier_nkey(s):
    """Key to compare a hierarchy with a checklist item head: '05_GPC', 'GPC', '5 gpc' and 'gpc' are the same."""
    s = re.sub(r'^\d{1,2}[_\-\s]+', '', str(s).strip().upper())
    return re.sub(r'[^A-Z0-9]', '', s)

def chk_done(chk):
    """{hier_key: ticked} of the checklist items '<hierarchy>: text' (the text before the first colon; a number prefix like 05_ is ignored)."""
    out = {}
    kn = known_hiers()
    for s, d in chk:
        head = str(s).split(':', 1)[0]
        ks = {hier_nkey(head)}
        if ':' not in str(s) and head.split():                # no colon: the whole text, or its first word ('05_GPC lead ticked')
            ks.add(hier_nkey(head.split()[0]))
        nm = hier_of_item(s, kn)                              # the same extraction as the classification: '[GPC] ...', 'GPC - ...', 'GPC lead ...'
        if nm:
            ks.add(hier_nkey(nm))
        for k in ks:
            out[k] = out.get(k, False) or bool(d)
    return out

SOCTAG_RE = re.compile(r'SOCRTL_\d+\.\d+\.\d+', re.I)          # the SOCTAG of a release ticket = the SOC RTL version, e.g. SOCRTL_0.1.0

def soctag_of(raw):
    """(tag, ok) of the field value: the first SOCRTL_x.y.z in it (upper case prefix); a value of another format is kept as it is with ok=False; ('', True) when empty."""
    raw = re.sub(r'\s+', ' ', str(raw or '')).strip()
    if not raw or raw == '-':
        return '', True
    m = SOCTAG_RE.search(raw)
    return (('SOCRTL_' + m.group(0)[7:]), True) if m else (raw[:60], False)

HIER_LEADS_FILE = 'hier_leaders.txt'        # "<hierarchy> | <e-mail> [/ <e-mail>]" (same file as the dashboard server uses); the FIRST e-mail is the 1st hier lead
_hier_leads_cache = {}

def _hier_norm(h):
    return re.sub(r'[^A-Z0-9]', '', re.sub(r'^\d+[_\-\s]*', '', str(h).strip()).upper())

def hier_lead_info(h):
    """(name, e-mail) of the 1st lead of a hierarchy from hier_leaders.txt (data folder = current folder, then next to this script); ('', '') when unknown.
    The name is made from the e-mail: gaurav.pratap-singh.wj@... -> Gaurav Pratap-Singh."""
    if not _hier_leads_cache:
        _hier_leads_cache['_'] = {}
        for d in (os.getcwd(), os.path.dirname(os.path.abspath(__file__))):
            p = os.path.join(d, HIER_LEADS_FILE)
            if os.path.isfile(p):
                try:
                    with open(p, 'r', encoding='utf-8', errors='replace') as fh:
                        for ln in fh:
                            ln = ln.split('#', 1)[0].strip()
                            if '|' not in ln:
                                continue
                            a_, b_ = ln.split('|', 1)
                            mails = [x.strip().lower() for x in re.split(r'[/,;\s]+', b_) if '@' in x]
                            if _hier_norm(a_):
                                _hier_leads_cache.setdefault('n', {})[_hier_norm(a_)] = re.sub(r'^[0-9]{1,2}[_ -]+', '', a_.strip()).upper()
                            if mails and _hier_norm(a_):
                                _hier_leads_cache['_'].setdefault(_hier_norm(a_), mails[0])
                except OSError:
                    pass
                break
    mail = _hier_leads_cache['_'].get(_hier_norm(h), '')
    if not mail:
        return '', ''
    parts = mail.split('@')[0].split('.')
    if len(parts) > 2 and len(parts[-1]) <= 3:
        parts = parts[:-1]
    return ' '.join('-'.join(w.capitalize() for w in p.split('-')) for p in parts), mail

def known_hiers():
    """{hier_key: canonical name} of every hierarchy we know: the master module list and hier_leaders.txt (13_PER_STORAGE has no lead e-mail but is a hierarchy)."""
    out = {hier_nkey(v): v for v in set(mod_hier.values())}
    hier_lead_info('')                      # loads hier_leaders.txt once
    for _k, n in _hier_leads_cache.get('n', {}).items():
        out.setdefault(hier_nkey(n), n)
    return out

def hier_of_item(s, known):
    """The hierarchy a checklist item names: '05_GPC: lead ...', 'GPC lead ...', '[GPC] ...', 'GPC - ...' -> its canonical name (master list / hier_leaders.txt); an unknown name before a colon
    that looks like a hierarchy (no spaces) is taken as it is (number prefix removed, upper case); None when the item names no hierarchy."""
    s = str(s).strip()
    head = s.split(':', 1)[0].strip()
    t = re.sub(r'^[0-9]{1,2}[_ -]+', '', s.strip(' [('))
    first = ''.join(' ' if c in ':,;/()[]-' else c for c in t).split()
    for c in [head] + ([first[0]] if first else []):
        k = hier_nkey(c)
        if k and k in known:
            return known[k]
    if ':' in s and ' ' not in head and 0 < len(head) <= 24 and hier_nkey(head):
        return re.sub(r'^[0-9]{1,2}[_ -]+', '', head).upper()
    return None

def ip_checklist(tid):
    """The Redmine checklist of a ticket (RedmineUP Checklists plugin): [(item text, ticked)]; [] when the ticket has none or the plugin does not answer."""
    out = []
    try:
        iss = redmine.issue.get(int(tid), include='checklists')
        for c in (getattr(iss, 'checklists', None) or []):
            try:
                subj = c.get('subject') if isinstance(c, dict) else getattr(c, 'subject', '')
                done = c.get('is_done') if isinstance(c, dict) else getattr(c, 'is_done', False)
            except Exception:
                continue
            out.append((str(subj or ''), str(done).strip().lower() in ('true', '1', 'yes')))
        if not out:             # the ticket answer has no checklist list: ask the REST list of the plugin itself (GET /issues/<id>/checklists.json)
            try:
                j = redmine.engine.request('get', f'{base_redmine_url}/issues/{int(tid)}/checklists.json')
                lst = j.get('checklists', []) if isinstance(j, dict) else (j or [])
                for c in sorted(lst, key=lambda c: (c.get('position') or 0, c.get('id') or 0)):
                    out.append((str(c.get('subject') or ''), str(c.get('is_done')).strip().lower() in ('true', '1', 'yes')))
            except Exception:
                pass
    except Exception as e:
        if not _CHK_WARN[0]:
            _CHK_WARN[0] = True
            print(f'--> WARNING: cannot read the checklist of IP release ticket #{tid} ({e}); tickets of the multi-IP format fall back to their status (Closed / Approved&Closed) for the release check')
    return out

# Redmine repository viewer link: <host>/projects/<project>/repository[/<repo id>]/(entry|changes|raw|annotate)/<path>
REPO_UI_RE = re.compile(r'^(https?://[^/]+)/projects/([^/]+)/repository(?:/[^/]+)?/(?:revisions/\d+/)?(?:entry|changes|raw|annotate)/(.+)$')

def _normalize_bom_url(raw, fname=''):
    """Turn what the ticket contains into the SVN file URL <host>/svn/<project>/<path>/<file>:
       - an SVN URL is kept
       - a Redmine repository viewer link (/projects/x/repository/entry|changes/...) is converted to the SVN URL
       - a plain repository path ('shura / common / ... / IP_BOM') gets <redmine url>/svn/ in front
       - a directory (no file name at the end) gets the 'BOM File Name' of the ticket appended"""
    v = (raw or '').strip()
    m = re.search(r'https?://[^\s|<>"\']+', v)
    url = m.group(0) if m else re.sub(r'\s*/\s*', '/', v).strip('/ "\'')
    url = url.split('?')[0].split('#')[0]
    m = REPO_UI_RE.match(url)
    if m:
        url = f'{m.group(1)}/svn/{m.group(2)}/{m.group(3)}'
    elif url and not re.match(r'https?://', url) and not os.path.exists(url):
        url = f'{base_redmine_url}/svn/{url}'
    last = url.rstrip('/').rsplit('/', 1)[-1] if url else ''
    if url and '.' not in last and fname:
        url = url.rstrip('/') + '/' + fname
    return url

def _bom_url_of(fields, desc=''):
    """SVN URL of the BOM file of an IP release ticket ('' when the ticket gives none)."""
    fname = ''
    raw = ''
    for k, v in fields:
        kk = re.sub(r'\s+', ' ', k).lower()
        if kk == 'bom file name':
            fname = (re.sub(r'\(.*?\)', '', v).split() or [''])[0]       # 'vcon.csh (r41451)' -> 'vcon.csh'
        elif not raw and 'bom' in kk and 'path' in kk:
            raw = v
    if not raw:       # no such row: take any .csh URL found in the description
        m = re.search(r'https?://[^\s|<>"\']+\.csh\b', desc or '')
        raw = m.group(0) if m else ''
    return _normalize_bom_url(raw, fname) if raw else ''

def prefetch_boms(issues):
    """Read the BOM files of many IP release tickets in parallel (they are cached for get_issue_ip_info)."""
    urls = []
    for iss in issues:
        try:
            d = str(iss.description or '')
            tf_ = parse_desc_table(d)
            us = _all_bom_urls(tf_, d, _bom_url_of(tf_, d))
        except Exception:
            continue
        for u in us:
            if u not in svn_cache and u not in urls:
                urls.append(u)
    if len(urls) > 1 and fetch_workers > 1:
        with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
            list(ex.map(svn_read, urls))

def _add_release_fields(info, issue, ex0):
    """Columns of the IP release page: 'BOM Revision' (multi-IP table: the revision of each BOM file) and 'SOCTAG' (the SOC RTL version, SOCRTL_x.y.z; from the Redmine custom field),
    placed right after the IP release number."""
    tf = list(info.get('tf') or [])
    keys = {re.sub(r'\s+', ' ', str(k)).strip().lower() for k, _v in tf}
    new = []
    rows = (ex0 or {}).get('rows') or []
    if rows and 'bom revision' not in keys:
        revs = []
        for r in rows:
            if r.get('rev') is not None and 'r%s' % r['rev'] not in revs:
                revs.append('r%s' % r['rev'])
        new.append(['BOM Revision', ', '.join(revs) or '-'])
    if not any(('soctag' in k or 'trace tag' in k) for k in keys):
        raw = ''
        for c in (getattr(issue, 'custom_fields', None) or []):
            try:
                if re.search(r'(?i)(trace|soc)\s*_?tag', str(c.name)):
                    raw = format_cf_value(c.value)
                    if str(raw).strip():
                        break
            except Exception:
                pass
        new.append(['SOCTAG', soctag_of(raw)[0] or '-'])
    if not new:
        return
    at = next((i + 1 for i, (k, _v) in enumerate(tf) if re.search(r'(?i)release\s*(no|number|version)', str(k))), len(tf))
    info['tf'] = tf[:at] + new + tf[at:]

def _apply_checklist(info, chk, tid):
    """The checklist of an IP release ticket names the hierarchies impacted by the release (one item per hierarchy: '05_GPC', '05_GPC: lead ...'). Every hierarchy of it that the
    classification does not have yet (the master module list may not define all the hierarchies of an IP) is ADDED to info['hiers'] / info['hierarchy'], with a warning in info['note'];
    the field 'Hierarchy check (lead grabbed)' is added to the table fields. Works for every format of the ticket; safe to call twice."""
    if not chk or not isinstance(info, dict):
        return info
    known = known_hiers()
    cur = [h for h in (info.get('hiers') or [x.strip() for x in str(info.get('hierarchy') or '').split(',')]) if h and h != 'UNKNOWN']
    have = {hier_nkey(h) for h in cur}
    extra = []
    for s_, _d in chk:
        name = hier_of_item(s_, known)
        if name and hier_nkey(name) not in have:
            have.add(hier_nkey(name))
            extra.append(name)
    if extra:
        hs = sorted(set(cur) | set(extra))
        info['hiers'], info['hierarchy'] = hs, ', '.join(hs)
        msg = ('Also classified to %s: the release checklist names %s as impacted, but the BOM files of this ticket do not give %s in the master module list. '
               'Please check the hierarchies of these IPs in the master list.') % (', '.join(extra), 'it' if len(extra) == 1 else 'them', 'it' if len(extra) == 1 else 'them')
        info['note'] = ((info.get('note') + ' ') if info.get('note') and info['note'] != msg else '') + msg
        print(f'--> IP release #{tid}: hierarchies added from the checklist: {extra}')
    tf = list(info.get('tf') or [])
    if not any(str(k).startswith('Hierarchy check') for k, _v in tf):
        done = chk_done(chk)
        allh = sorted({hier_of_item(s_, known) for s_, _d in chk} - {None})
        if allh:
            tf.append(['Hierarchy check (lead grabbed)', ', '.join(f'{h}: ' + ('ticked' if done.get(hier_nkey(h)) else 'not yet') for h in allh)])
            info['tf'] = tf
    return info

def _chkh_get(t, h):
    """For a release ticket entry (key 'chkh': hierarchies named by its checklist -> item ticked): None when the checklist does not name hierarchy h, else True / False = the lead of h
    has ticked the item (the IP revision of the ticket is accepted by h)."""
    k = hier_nkey(h)
    for n, d in (t.get('chkh') or {}).items():
        if hier_nkey(n) == k:
            return bool(d)
    return None

_chk_pairs_cache = {}

def chk_pairs():
    """{hier_nkey: {IP (BOM file name without .csh, lower case)}}: the IPs of the IP release tickets (not rejected) whose checklist names the hierarchy as impacted. These (IP, hierarchy)
    pairs are accepted in a hier BOM even when the master module list does not put the IP in that hierarchy."""
    if 'v' in _chk_pairs_cache:
        return _chk_pairs_cache['v']
    out, kn = {}, known_hiers()
    for s_ in ip_sheets:
        for tid, r in sheet_rows.get(s_, {}).items():
            ex = ip_rel_extra.get(str(tid)) or {}
            chk = ex.get('checklist') or []
            if not chk or row_rejected(r):
                continue
            hs = {hier_nkey(n) for n in (hier_of_item(c_, kn) for c_, _d in chk) if n}
            stems = {re.sub(r'\.csh$', '', str(tr['file']).lower()) for tr in (ex.get('rows') or [])}
            stems |= {re.sub(r'\.csh$', '', str(fn).lower()) for fn in (ex.get('files') or {})}
            for h in hs:
                out.setdefault(h, set()).update(stems)
    if out:                         # not kept while empty: the BOM check runs BEFORE the release tickets are read, an empty answer must not stay for the later calls
        _chk_pairs_cache['v'] = out
    return out

def _recheck_chk_pairs():
    """The BOM check of the hierarchy BOMs (bom_sum_run) runs before the IP release tickets are read, so it did not know which IPs a release checklist allows in which hierarchy.
    Called when the tickets are known: an entry of a hier BOM that is not an IP of the hierarchy but is named by a release checklist (ticked or not) is no longer an 'extra entry';
    it is listed as information (d['hxl']) and the problem text, the extra list and the status of the hierarchy are corrected."""
    _chk_pairs_cache.clear()
    pairs = chk_pairs()
    if not pairs:
        return
    for d in BOM_DATA:
        for r in d['hrows']:
            h = r[0]
            allowed = pairs.get(hier_nkey(h), set())
            if not allowed:
                continue
            ents = d['hents'].get(h, {})
            ms = {x['m'] for x in d['ipdet'] if x['hier'] == h}
            cand = [n for n, e in ents.items() if n not in ms and e['type'] != 'SOC_BOM']
            new_extra = [n for n in cand if n.lower() not in allowed]
            d['hxl'][h] = [n for n in cand if n.lower() in allowed]
            hp = [p for p in d['hprobs'].get(h, []) if p[0] != 'Extra entries']
            if new_extra:
                hp.append(('Extra entries', f'{len(new_extra)} entries are not IPs of this hierarchy: ' + ', '.join(new_extra[:8])))
            d['hprobs'][h] = hp
            r[9] = ', '.join(new_extra[:8]) + (' ...' if len(new_extra) > 8 else '')
            if not new_extra and r[10] == 'EXTRA / WRONG entries' and not any(p[0] in ('Wrong hierarchy', 'Wrong BOM type', 'No BOM type', 'Wrong format') for p in hp):
                r[10] = 'OK'

def get_issue_ip_info(issue, use_subject=True):
    """Hierarchies (from the BOM file + master module list) and the description table of an IP release ticket."""
    try:
        desc = str(issue.description or '')
    except Exception:
        desc = ''
    if not desc:      # list results may omit the description: ask for the full ticket
        try:
            desc = str(redmine.issue.get(issue.id).description or '')
        except Exception:
            desc = ''
    try:
        ex0 = release_extra(desc)
        trows = ip_release_table(desc)                          # new style: one table, one row per BOM file (+ the checklist of the hierarchy leads)
        if trows:
            ex0['rows'] = trows
            pass
        ex0['checklist'] = ip_checklist(issue.id)               # every format: the checklist names the impacted hierarchies
        ip_rel_extra[str(issue.id)] = ex0
    except Exception as e:
        print(f'--> WARNING: IP release ticket #{issue.id}: cannot read the release table ({e})')
    info = ip_info_from_desc(desc, 'IP release', issue.id)
    try:
        _add_release_fields(info, issue, ip_rel_extra.get(str(issue.id)))
    except Exception as e:
        print(f'--> WARNING: IP release ticket #{issue.id}: cannot add the BOM revision / SOCTAG columns ({e})')
    if not use_subject or info.get('table'):             # the multi-IP table names the hierarchies itself: the subject (it lists IP names) must not narrow them
        return info
    return apply_subject_hier(info, getattr(issue, 'subject', ''), 'IP release', issue.id)      # last choice: the subject


def _all_bom_urls(tf, desc, first=''):
    """SVN URLs of ALL the BOM files of a ticket: the first one found (`first`), the per-file table (BOM file | revision | path) and every link of the 'BOM File Path' row."""
    urls = [first] if first else []
    for fname, (_r, fu) in bom_files(desc).items():
        if fu:
            urls.append(_normalize_bom_url(fu, fname))
    for k, v in tf:
        kk = re.sub(r'\s+', ' ', k).lower()
        if 'bom' in kk and 'path' in kk:
            urls += [_normalize_bom_url(u.rstrip('+.,;)')) for u in re.findall(r'https?://[^\s|<>"\']+', v)]
    seen = []
    for u in urls:
        if u and u not in seen:
            seen.append(u)
    return seen[:60]

def _info_from_release_table(trows, tf, tid, label):
    """Hierarchies and table fields of a ticket of the multi-IP format: the BOM file names are modules of the master list (hierarchy from there; the Hierarchy column when the
    list does not know the module); the field 'Hierarchy check' shows which hierarchy leads have ticked their checklist item."""
    names, cols_h, ips, rels, des = [], [], [], [], []
    for r in trows:
        stem = re.sub(r'\.csh$', '', r['file'].lower())
        if stem in mod_hier and stem not in names:
            names.append(stem)
        for lst, v in ((cols_h, r['hier'].strip().upper()), (ips, r['ip']), (rels, r['rel']), (des, r['designer'])):
            if v and v not in lst:
                lst.append(v)
    hiers = sorted({mod_hier[n] for n in names}) or sorted(cols_h) or ['UNKNOWN']
    chk = ip_rel_extra.get(str(tid), {}).get('checklist') or []
    done = chk_done(chk)
    # The checklist names the hierarchies impacted by the release (one item per hierarchy lead). A hierarchy of the checklist that the BOM files do not give (the master module
    # list may not define all the hierarchies of an IP) is added to the classification of the ticket, with a warning shown on the hierarchy cell.
    extra_h, note = [], ''
    if chk:
        known = known_hiers()                                       # master module list + hier_leaders.txt
        have = {hier_nkey(h) for h in hiers if h != 'UNKNOWN'}
        for s_, _d in chk:
            name = hier_of_item(s_, known)                          # '05_GPC: ...', 'GPC lead ...', '[GPC] ...', 'GPC - ...' -> GPC
            if not name or hier_nkey(name) in have:
                continue
            have.add(hier_nkey(name))
            extra_h.append(name)
        if extra_h:
            hiers = sorted(({h for h in hiers if h != 'UNKNOWN'}) | set(extra_h))
            note = ('Also classified to %s: the release checklist names %s as impacted, but the BOM files of this ticket do not give %s in the master module list. '
                    'Please check the hierarchies of these IPs in the master list.') % (', '.join(extra_h), 'it' if len(extra_h) == 1 else 'them', 'it' if len(extra_h) == 1 else 'them')
    fields = [['IP Name(s)', ', '.join(ips) or '-'], ['IP Release No.', ', '.join(rels) or '-'], ['Designer', ', '.join(des) or '-']]
    if chk:
        fields.append(['Hierarchy check (lead grabbed)', ', '.join(f'{h}: ' + ('ticked' if done.get(hier_nkey(h)) else 'not yet') for h in sorted(set(cols_h) | set(hiers)))])
    print(f'--> {label} #{tid}: multi-IP release table, {len(trows)} BOM files -> {hiers}' + (f' (added from the checklist: {extra_h})' if extra_h else '') + (f' | checklist {sum(1 for _s, d in chk if d)}/{len(chk)} ticked' if chk else ' | no checklist'))
    return {'hierarchy': ', '.join(hiers), 'hiers': hiers, 'tf': _mod_tf(names) + fields, 'table': True, 'note': note}

def ip_info_from_desc(desc, label, tid):
    """Hierarchies from a ticket description (Redmine or Jira): its table -> BOM file path -> BOM names -> master module list."""
    tf = parse_desc_table(desc)
    trows = ip_release_table(desc)
    if trows:                                                   # the multi-IP format: the table says everything
        return _info_from_release_table(trows, tf, tid, label)
    url = _bom_url_of(tf, desc)
    names = []
    cands = []
    text = svn_read(url)
    if text is None and url and re.match(r'https?://', url) and args.bom_search_depth > 0:      # the path is wrong: look for the file by its name
        fname = ''
        for k, v in tf:
            if re.sub(r'\s+', ' ', k).lower() == 'bom file name':
                fname = (re.sub(r'\(.*?\)', '', v).split() or [''])[0]
        found = svn_find_file(url, fname or url.rstrip('/').rsplit('/', 1)[-1])
        if found:
            print(f'--> {label} #{tid}: BOM path {url} is not readable; the file name was found at {found}')
            url = found
            text = svn_read(found)
    # EVERY BOM file of the ticket is read (a ticket may list many .csh, e.g. one per sub-module), the modules of all of them are collected
    texts = {}
    for u in _all_bom_urls(tf, desc, url):
        tx = text if u == url else svn_read(u)
        if tx:
            texts[u] = tx
    if text and url not in texts:
        texts[url] = text
    for u, tx in texts.items():
        cs = bom_ip_names(tx)
        cands += cs
        nm = [n for n in cs if n in mod_hier]
        if not nm:   # lenient retry: any .v/.sv file name of the BOM (not only *MASTER_RTL* lines)
            allnames = [m.group(1).lower() for m in BOM_BASENAME_RE.finditer(
                '\n'.join(l for l in tx.splitlines() if not l.strip().startswith('#')))]
            nm = [n for n in dict.fromkeys(allnames) if n in mod_hier]
        names += [n for n in nm if n not in names]
    if len(texts) > 1:
        print(f'--> {label} #{tid}: {len(texts)} BOM files read: {len(names)} modules found')
    if not names:    # fallback: the 'IP TOP RTL name' row of the ticket (names run together, e.g. a.vb.v)
        for k, v in tf:
            if re.sub(r'\s+', ' ', k).lower() == 'ip top rtl name':
                for n in re.findall(r'([A-Za-z0-9_]+)\.s?v', v):
                    if n.lower() in mod_hier and n.lower() not in names:
                        names.append(n.lower())
    via = ''
    if not names and mod_hier:
        # fallback A: the BOM file name is the top module name (u7808hshipmtop0.csh); exact, else equal when '0' and '_' are ignored
        # (the master list may write u7808hshipm0top0): accepted only when that identifies the module(s) without doubt
        fns = []                                     # ALL the BOM file names of the ticket (the name row, and the file table)
        for k, v in tf:
            if re.sub(r'\s+', ' ', k).lower() == 'bom file name':
                fns += re.sub(r'\(.*?\)', ' ', v).split()
        fns += list(bom_files(desc))
        if not fns and url:
            fns = [url.rstrip('/').rsplit('/', 1)[-1]]
        z = lambda s: re.sub(r'[0_]', '', s.lower())
        for fn in dict.fromkeys(re.sub(r'\.[A-Za-z0-9]+$', '', f).lower() for f in fns if f):
            if fn in mod_hier:
                if fn not in names:
                    names.append(fn)
                via = 'BOM file name'
            else:
                hit = [n for n in mod_hier if z(n) == z(fn)]
                if hit and len(hit) <= 3:
                    names += [n for n in sorted(hit) if n not in names]
                    via = via or 'BOM file name (ignoring 0 and _)'
    if not names and mod_info:
        # fallback B: "IP release of <X> for ..." in the description: modules whose Module Category / Module function names <X> (e.g. "Security (RSIP-M)")
        m = re.search(r'IP\s+release\s+of\s+([A-Za-z0-9][A-Za-z0-9_\-/.]*)', desc or '', re.I)
        phrase = m.group(1).lower() if m else ''
        if len(phrase) >= 3 and phrase not in SUBJECT_STOP:
            rx = re.compile(r'(?<![a-z0-9])' + re.escape(phrase) + r'(?![a-z0-9])')
            hit = [n for n, info in mod_info.items() if n in mod_hier and any(
                rx.search(str(v).lower()) for k, v in info.items() if str(k).lower().startswith(('module category', 'module function')))]
            if hit:
                names, via = sorted(hit), f'"IP release of {m.group(1)}" in Module Category/Module function'
    if not names and mod_hier:
        # fallback C (very last choice): any .csh file named ANYWHERE in the description (a table that could not be read, free text, a link), by its name as in fallback A; then the
        # linked .csh files are read from SVN like a BOM path. The result is only used when nothing above found a module.
        z = lambda s: re.sub(r'[0_]', '', s.lower())
        ctext = re.sub(r'\([^)]*\)', ' ', str(desc or ''))
        for fn in dict.fromkeys(m.group(0)[:-4].lower() for m in re.finditer(r'[\w.\-+]*\w\.csh\b', ctext, re.I)):
            hit = [fn] if fn in mod_hier else [n for n in mod_hier if z(n) == z(fn)]
            if hit and len(hit) <= 3:
                names += [n for n in sorted(hit) if n not in names]
                via = '.csh file name found in the description'
        if not names:
            for u in dict.fromkeys(_normalize_bom_url(x.rstrip('+.,;)')) for x in re.findall(r'https?://[^\s|<>"\']+\.csh\b', str(desc or ''), re.I)):
                tx = svn_read(u)
                if tx:
                    names += [n for n in bom_ip_names(tx) if n in mod_hier and n not in names]
                    via = '.csh file linked in the description'
    hiers = sorted({mod_hier[n] for n in names}) or ['UNKNOWN']
    # one diagnostic line per ticket, so an UNKNOWN hierarchy can be explained from the log
    if not tf:
        why = 'no |key|value| table found in the description'
    elif not url:
        why = 'no "BOM File Path" row in the description table'
    elif text is None:
        why = 'BOM file could not be read (see warning above)'
    elif not mod_hier:
        why = 'master module list is empty'
    elif not names:
        why = f'none of the BOM names is in the master list (BOM names: {cands[:5]})'
    else:
        why = 'ok'
    if via and names:
        why = f'BOM content gave no module; found through the {via}'
    print(f'--> {label} #{tid}: {hiers} <- {names} | BOM {url or "-"} | {why}')
    return {'hierarchy': ', '.join(hiers), 'hiers': hiers, 'tf': _mod_tf(names) + tf, 'note': (f'UNKNOWN because: {why}' if hiers == ['UNKNOWN'] else '')}      # the reason is shown with the ticket

# ---- Review marks: New / Updated / Reviewed (kept in review_state.json, written by redmine_dashboard_server.py) ----
REVIEW_FILE = 'review_state.json'     # {user: {ticket id: {"upd": "<updated_on seen when reviewed>", "at": "<when>"}}}
review_snapshot = {}                  # ticket id (str) -> updated_on reviewed by the user running the script

def upd_str(issue):
    """'updated_on' of a ticket as a sortable string; the same value is stored when a ticket is marked as reviewed."""
    try:
        v = issue.updated_on
        return v.strftime('%Y-%m-%dT%H:%M:%SZ') if hasattr(v, 'strftime') else str(v)
    except Exception:
        return ''

review_notes = {}                     # ticket id (str) -> {'note': review note, 'at': when reviewed}

def load_review_state(user):
    try:
        with open(REVIEW_FILE, 'r') as fh:
            data = json.load(fh)
        mine = data.get(user) or {}
        review_notes.clear()
        review_notes.update({str(t): {'note': (v or {}).get('note', ''), 'at': (v or {}).get('at', '')} for t, v in mine.items()})
        return {str(t): (v or {}).get('upd', '') for t, v in mine.items()}
    except Exception:
        return {}

MANUAL_FILE = 'manual_classification.json'     # {"tickets": {ticket id: {"hiers": [...], "by": user, "at": when}}}, written by the helper server
manual_class = {}                               # ticket id (str) -> hierarchies chosen by hand in the dashboard (they win over the automatic ones)

def load_manual_class():
    try:
        with open(MANUAL_FILE, 'r') as fh:
            data = json.load(fh)
        return {str(t): [h for h in (v or {}).get('hiers', []) if h]
                for t, v in (data.get('tickets') or {}).items() if (v or {}).get('hiers')}
    except Exception:
        return {}

def review_status(tid, upd):
    """New = never reviewed; Updated = changed in Redmine since it was reviewed; Reviewed otherwise."""
    seen = review_snapshot.get(str(tid))
    if seen is None:
        return 'New'
    return 'Reviewed' if seen == upd else 'Updated'

def _rid(issue, attr):
    """id of a related resource (status/priority/assigned_to) or None."""
    try:
        return getattr(issue, attr).id
    except Exception:
        return None

ticket_registry = {}   # ticket id (str) -> current values the interactive pages need (no extra Redmine requests)
ticket_index = {}      # ticket id (str) -> {subject, status, closed, assignee, due, url, sheets, ...}: what the Teams notifications (--notify) are made from
CLOSED_NAMES_IDX = {'closed', 'aborted', 'stopped', 'approved&closed'}      # the same Redmine statuses the group tables count as closed (Jira: its "done" status category)

def theme_style():
    """The shared dashboard theme (templates/partials/theme.css) as a <style> block, for the pages that are not made with a Jinja template."""
    try:
        with open(os.path.join(CODE_DIR, 'templates', 'partials', 'theme.css'), encoding='utf-8') as fh:
            return '<style id="dash-theme">' + fh.read() + '</style>'
    except OSError:
        return ''

def with_theme(html):
    """html with the dashboard theme added at the end of its <head> (once), and the script that highlights the revision / version / SOCTAG columns before </body> (once)."""
    if 'id="dash-theme"' not in html:
        html = html.replace('</head>', theme_style() + '</head>', 1)
    if 'id="hl-cols"' not in html and '</body>' in html:
        try:
            with open(os.path.join(CODE_DIR, 'templates', 'partials', 'hl_cols.html'), encoding='utf-8') as fh:
                snip = fh.read()
        except OSError:
            snip = ''
        k = html.rfind('</body>')
        html = html[:k] + snip + html[k:]
    return html

def index_ticket(tid, **kw):
    """Remember one ticket for the notifications; a ticket found by several sheets keeps all their names."""
    e = ticket_index.setdefault(str(tid), {'id': str(tid), 'sheets': [], 'hier': []})
    sheet = kw.pop('sheet', '')
    if sheet and sheet not in e['sheets']:
        e['sheets'].append(sheet)
    e.update({k: v for k, v in kw.items() if v is not None})

def register_ticket(issue, subject):
    cf, cfn = {}, {}
    for c in (getattr(issue, 'custom_fields', None) or []):
        try:
            name = str(c.name).strip()
        except Exception:
            name = cf_id_to_name.get(c.id, f'CF {c.id}')
        try:
            val = format_cf_value(c.value)
        except Exception:
            val = ''
        cf[str(c.id)] = val
        cfn[str(c.id)] = name
    ticket_registry[str(issue.id)] = {
        'subject': subject, 'status_id': _rid(issue, 'status'), 'priority_id': _rid(issue, 'priority'),
        'assignee_id': _rid(issue, 'assigned_to'),
        'due': str(issue.due_date) if hasattr(issue, 'due_date') else '', 'cf': cf, 'cfn': cfn}

def get_issue_story(issue):
    """Description + journals (notes and field changes) of an issue fetched with include='journals'."""
    try:
        desc = str(issue.description or '')
    except Exception:
        desc = ''
    desc_html, notes_html = get_rendered_html(issue.id)
    journals = []
    try:
        for j in issue.journals:
            try:
                user = str(j.user.name)
            except Exception:
                user = '?'
            try:
                date_str = j.created_on.strftime('%Y-%m-%d %H:%M')
            except Exception:
                date_str = ''
            try:
                notes = str(j.notes or '')
            except Exception:
                notes = ''
            changes = []
            try:
                for d in (j.details or []):
                    if not isinstance(d, dict):
                        continue
                    name = str(d.get('name', ''))
                    if d.get('property') == 'cf' and name.isdigit():
                        name = cf_id_to_name.get(int(name), f'CF {name}')
                    changes.append({'name': name, 'old': str(d.get('old_value') or ''), 'new': str(d.get('new_value') or '')})
            except Exception:
                pass
            if notes or changes:
                journals.append({'user': user, 'date': date_str, 'notes': notes, 'changes': changes,
                                 'notes_html': notes_html.get(j.id)})
    except Exception:
        pass
    return {'desc': desc, 'desc_html': desc_html, 'journals': journals}

def _ip_for_stem(stem, ipd):
    """The IP (entry of ipd, keyed by lower case module name) of a BOM file name without .csh. Exact name first; else the module whose name the file name ends with
    (e.g. u7808hbuscommon.csh -> buscommon: a device prefix in front of the IP name), the longest one."""
    x = ipd.get(stem)
    if x is not None:
        return x
    best = None
    for m, v in ipd.items():
        if len(m) >= 4 and (stem.endswith(m) or stem.endswith('_' + m)) and (best is None or len(m) > len(best)):
            best = m
    return ipd.get(best) if best else None

def _rev_in_hier(tid):
    """IP release tickets: the revision of the ticket's IP BOM(s) as LISTED in the hier BOM = accepted into the hierarchy. One IP: 'r1079'; several IPs: one line 'ip: r1079' each.
    'r1050 (older than the ticket r1079: not accepted yet)', 'not in hier BOM', 'HEAD'. '' when the BOM data is not available (no BOM page) or the ticket has no BOM file."""
    ex = ip_rel_extra.get(str(tid)) or {}
    items = [(re.sub(r'\.csh$', '', str(tr['file']).lower()), tr.get('rev')) for tr in (ex.get('rows') or [])]
    items += [(re.sub(r'\.csh$', '', str(fn).lower()), fr) for fn, (fr, _fu) in (ex.get('files') or {}).items()]
    if not items or not BOM_DATA:
        return ''
    ipd = {}
    for d in BOM_DATA:
        for x in d['ipdet']:
            ipd.setdefault(str(x['m']).lower(), x)
    pairs, seen = [], set()
    for stem, trev in items:
        x = _ip_for_stem(stem, ipd)
        if x is None or stem in seen:
            continue
        seen.add(stem)
        if not x.get('listed'):
            txt = 'not in hier BOM'
        elif x.get('rev_in') is None:
            txt = 'HEAD'
        elif trev is None or x['rev_in'] >= trev:
            txt = 'r%s' % x['rev_in']
        else:
            txt = 'r%s (older than the ticket r%s: not accepted yet)' % (x['rev_in'], trev)
        pairs.append((stem, txt))
    if not pairs:
        return ''
    return pairs[0][1] if len(pairs) == 1 else '\n'.join('%s: %s' % p for p in pairs)

HL_COL_RE = re.compile(r'soctag|trace\s*tag|revision|version|\brev\b|release\s*(no|number)', re.I)      # columns that stand out on the ticket pages: everything about a revision / version / SOCTAG

def _hb_data(r):
    """IP release ticket row -> the data of the button 'Add to hier BOM': {'st': status, 'soc': SOCTAG, 'items': [{ip, hier, rev (BOM revision of the ticket), typ, hurl (hier BOM in SVN), cur
    (revision listed in the hier BOM), listed, off (accepted: the checklist item of its hierarchy is ticked, else the ticket is Closed / Approved&Closed)}]}; None when the BOM data is missing."""
    tid = str(r['id'])
    ex = ip_rel_extra.get(tid) or {}
    items = [(re.sub(r'\.csh$', '', str(tr['file']).lower()), tr.get('rev')) for tr in (ex.get('rows') or [])]
    items += [(re.sub(r'\.csh$', '', str(fn).lower()), fr) for fn, (fr, _fu) in (ex.get('files') or {}).items()]
    if not items or not BOM_DATA:
        return None
    ipd, ipdd = {}, {}
    for d in BOM_DATA:
        for x in d['ipdet']:
            ipd.setdefault(str(x['m']).lower(), x)
            ipdd.setdefault(str(x['m']).lower(), d)
    chk = ex.get('checklist') or []
    done = chk_done(chk) if chk else None
    kn = known_hiers()
    chkh = {}           # hierarchies named by the checklist -> item ticked
    for c_, d_ in chk:
        nm_ = hier_of_item(c_, kn)
        if nm_:
            chkh[nm_] = chkh.get(nm_, False) or bool(d_)
    st_ok = ''.join(str(r.get('status', '')).split()).lower() in OFFICIAL_STATUS
    soc = next((str(v) for k, v in (r.get('tf') or []) if str(k).lower() in ('soctag', 'trace tag')), '')
    out, seen = [], set()
    for stem, trev in items:
        x = _ip_for_stem(stem, ipd)
        if x is None:
            continue
        stem = str(x['m']).lower()                 # the module name: used below to find its BOM data
        if stem in seen:
            continue
        seen.add(stem)
        off = (bool(done.get(hier_nkey(x['hier']), False)) if done is not None else st_ok) and not row_rejected(r)
        out.append({'ip': x['m'], 'hier': x['hier'], 'hk': hier_nkey(x['hier']), 'rev': trev, 'typ': 'IP_BOM' if x.get('isip') else 'SOC_IP_BOM', 'hurl': x.get('hurl') or '',
                    'cur': x.get('rev_in'), 'listed': bool(x.get('listed')), 'off': off})
        for hn, hdone in chkh.items():        # the other hierarchies named by the checklist: the IP also goes into their hier BOM (accepted = their own item ticked)
            if hier_nkey(hn) == hier_nkey(x['hier']):
                continue
            dd = ipdd.get(stem) or {}
            hurl = (dd.get('hurls') or {}).get(hn) or ''
            if not hurl:
                continue
            ent = {str(k).lower(): v for k, v in ((dd.get('hents') or {}).get(hn) or {}).items()}.get(stem)
            out.append({'ip': x['m'], 'hier': hn, 'hk': hier_nkey(hn), 'rev': trev, 'typ': 'IP_BOM' if x.get('isip') else 'SOC_IP_BOM', 'hurl': hurl,
                        'cur': ent['rev'] if ent else None, 'listed': ent is not None, 'off': bool(hdone) and not row_rejected(r), 'xl': True})
    ck = [[str(c_), hier_nkey(hier_of_item(c_, kn))] for c_, _d in chk if hier_of_item(c_, kn)]        # checklist item text -> hierarchy: the panel re-reads the ticks live
    return {'st': str(r.get('status', '')), 'soc': '' if soc == '-' else soc, 'items': out, 'ck': ck} if out else None

def build_bug_table(table_str, light=False):
    """
    Turn the accumulated bug-row markers into (thead_html, tbody_html, col_meta_json).
    Columns = core columns + every custom field present on at least one ticket of the page.
    light=True (--sheet_w_classification sheets): the core columns + the IP / function team fields only, no custom field columns (and no Columns button on the page).
    """
    rows = []
    for m in re.finditer(re.escape(BUG_ROW_START) + r'(.*?)' + re.escape(BUG_ROW_END), table_str):
        try:
            rows.append(json.loads(m.group(1)))
        except ValueError:
            pass
    # IP release pages: column "Revision in hier BOM" = the revision of the ticket's IP BOM listed in the hier BOM (accepted), right after "BOM Revision"
    rih = {str(r['id']): _rev_in_hier(r['id']) for r in rows if str(r['id']) in ip_rel_extra}
    if any(rih.values()):
        for r in rows:
            if str(r['id']) in rih:
                tf_ = [kv_ for kv_ in (r.get('tf') or []) if kv_[0] != 'Revision in hier BOM']
                at_ = next((i + 1 for i, kv_ in enumerate(tf_) if kv_[0] == 'BOM Revision'), len(tf_))
                r['tf'] = tf_[:at_] + [['Revision in hier BOM', rih[str(r['id'])] or '-']] + tf_[at_:]
    fields = {}
    for r in rows:
        for cid, name, _ in r['cf']:
            fields[cid] = name
    if not rows:  # keep an empty page well-formed
        for cid in BUG_DEFAULT_FIELD_IDS:
            fields[cid] = cf_id_to_name.get(cid, f'CF {cid}')
    default_ids = [c for c in BUG_DEFAULT_FIELD_IDS if c in fields]
    hier_ids = [c for c in BUG_HIER_FIELD_IDS if c in fields and c not in default_ids]
    other_ids = sorted((c for c in fields if c not in default_ids and c not in hier_ids),
                       key=lambda c: fields[c].lower())
    cf_cols = [] if light else default_ids + hier_ids + other_ids

    def is_visible(cid):
        return ('all' in bug_field_tokens
                or ('default' in bug_field_tokens and cid in BUG_DEFAULT_FIELD_IDS)
                or str(cid) in bug_field_tokens
                or fields[cid].lower() in bug_field_tokens)

    # description-table fields (IP release tickets): shown right after the core columns, in the order of the ticket table
    tf_keys = []
    for r in rows:
        for k, _ in r.get('tf', []):
            if k not in tf_keys:
                tf_keys.append(k)
    # IP release pages: after the function name come IP name, designer, designer e-mail, IP release (version), BOM version, revision in hier BOM, SOCTAG; the last four stand out
    preds = [lambda s: s.startswith('ip name'),
             lambda s: 'designer' in s and 'mail' not in s,
             lambda s: 'designer' in s and 'mail' in s,
             lambda s: bool(re.search(r'ip release (no|number|version)', s)),
             lambda s: bool(re.search(r'^bom (file )?(version|revision)', s)),
             lambda s: s == 'revision in hier bom',
             lambda s: 'soctag' in s or 'trace tag' in s]
    ordered = [k for k in tf_keys if k in ('IP Modules', 'Function Team')]
    stand = set()
    for pi, pr in enumerate(preds):
        for k in tf_keys:
            if k not in ordered and pr(k.lower()):
                ordered.append(k)
                if pi >= 3:
                    stand.add(k)
    stand |= {k for k in tf_keys if HL_COL_RE.search(k)}            # any other revision / version / SOCTAG field of the ticket stands out too
    tf_keys = ordered + [k for k in tf_keys if k not in ordered]
    meta = [{'label': c, 'core': True, 'visible': True} for c in BUG_CORE_COLUMNS]
    meta += [{'label': k, 'core': False, 'visible': ('all' in bug_field_tokens or k.lower() not in IP_HIDDEN_FIELDS), 'cid': None, 'hl': k in stand}
             for k in tf_keys]
    meta += [{'label': fields[c], 'core': False, 'visible': is_visible(c), 'cid': c, 'hl': bool(HL_COL_RE.search(fields[c]))} for c in cf_cols]

    def hlc(m):
        return ' class="hl-col"' if m.get('hl') else ''
    thead = '<thead><tr>' + ''.join(f'<th{hlc(m)}>{html_escape(m["label"])}</th>' for m in meta) + '</tr></thead>\n'
    thead += '<thead><tr>' + ''.join(
        f'<th{hlc(m)}><select id="colFilter{i}" onchange="applyDropdownFilters()"><option value="">All</option></select></th>'
        for i, m in enumerate(meta)) + '</tr></thead>'

    def esc(v):
        return html_escape(str(v)).replace('\n', '<br>')

    def clip_cell(v):
        """Long values (IP Modules of a ticket with dozens of IPs, long custom fields) scroll inside a box of limited height. YES / NO get a colour (amber = YES, green = NO, as the flags in the panels)."""
        s = str(v)
        yn = s.strip().lower()
        if yn in ('yes', 'no'):
            return f'<span class="yn yn-{yn}">{yn.upper()}</span>'
        if len(s) < 90:
            return esc(s)
        return f'<div class="cl">{esc(s)}</div>'          # class instead of an inline style + a title that repeated the text: much smaller pages

    def status_badge(st):
        """Coloured status: New, In Progress, Closed, Approved&Closed ... ; Aborted / Stopped = rejected (the 1st hier lead refused the release)."""
        slug = re.sub(r'[^a-z0-9]+', '-', str(st).lower()).strip('-')
        if slug in ('aborted', 'stopped', 'rejected', 'cancelled', 'canceled'):
            return f'<span class="stb st-rejected" title="aborted / stopped = rejected">{esc(st)}</span>'
        return f'<span class="stb st-{slug}">{esc(st)}</span>'

    body = ''
    story = {}   # ticket id -> description/journals, read by the click-to-open detail panel
    for r in rows:
        vals = {cid: v for cid, _, v in r['cf']}
        base = dict(ticket_registry.get(str(r['id'])) or {'status_id': None, 'priority_id': None, 'assignee_id': None,
                                                          'due': '', 'cf': {str(cid): v for cid, _, v in r['cf']},
                                                          'cfn': {str(cid): n for cid, n, _ in r['cf']}})
        base['subject'] = r['subject']
        if 'journals' in r:      # embedded with --embed_details yes; otherwise loaded on click by the helper server
            base.update({'desc': r.get('desc', ''), 'desc_html': r.get('desc_html'), 'journals': r['journals'], 'loaded': True})
        story[str(r['id'])] = base
        manual_cls = ' hier-manual' if r.get('manual') else ''      # hierarchy chosen by hand
        prop = r.get('proposed')       # UNKNOWN ticket with a suggested hierarchy: the label is drawn by CSS (the cell text stays UNKNOWN for filters)
        prop_cls = ' hier-prop' if prop else ''
        prop_attr = (f' data-prop="{esc(", ".join(prop["hiers"]))}" title="{esc("Proposed from the " + prop["why"])}"') if prop else ''
        if r.get('note') and not prop:          # classified from the subject with a note (e.g. narrowed by a hierarchy named in the subject)
            prop_cls += ' hier-note'
            prop_attr = f' title="{esc(r["note"])}"'
        link = r.get('url') or f"{base_redmine_url}/issues/{r['id']}"     # Jira rows carry their own URL
        preview = (r.get('desc') or '').strip()
        preview = (preview[:300] + '...') if len(preview) > 300 else preview
        tip = html_escape('Click row for description & journals' + (f'\n\n{preview}' if preview else ''))
        hb_ = _hb_data(r) if str(r['id']) in ip_rel_extra else None            # IP release tickets: the data of the button "Add to hier BOM"
        hb_attr = (' data-hb="%s"' % html_escape(json.dumps(hb_, separators=(',', ':')), quote=True)) if hb_ else ''
        body += f'''
    <tr data-tid="{r['id']}"{hb_attr}>
        <td>{esc(r['project'])}</td>
        <td><input type="checkbox" class="rowsel" data-tid="{r['id']}"><a href="{link}" target="_blank">{r['id']}</a></td>
        <td>{esc(r['tracker'])}</td>
        <td title="{tip}">{esc(r['subject'])}</td>
        <td class="rv-cell" data-tid="{r['id']}" data-upd="{esc(r.get('upd', ''))}"></td>
        <td class="{r['status_class']}">{status_badge(r['status'])}</td>
        <td class="hier-cell{manual_cls}{prop_cls}" data-tid="{r['id']}"{prop_attr}>{esc(r['hierarchy'])}</td>
        <td><div class="progress-bar-container"><div class="progress-bar {r['progress_class']}" style="width: {r['done']}%;">{r['done']}%</div></div></td>
        <td>{esc(r['priority'])}</td>
        <td>{esc(r['assignee'])}</td>
        <td>{esc(r['start'])}</td>
        <td>{r['due_html']}</td>'''
        tfv = dict(r.get('tf', []))
        for k in tf_keys:
            body += f'<td class="wc{" hl-col" if k in stand else ""}">{clip_cell(tfv.get(k) or "-")}</td>'
        for cid in cf_cols:
            body += f'<td class="wc{" hl-col" if HL_COL_RE.search(fields[cid]) else ""}">{clip_cell(vals.get(cid) or "-")}</td>'
        body += '\n    </tr>\n'
    return (thead, body, json.dumps(meta).replace('</', '<\\/'),
            json.dumps(story).replace('</', '<\\/'))

def render_detail(sheet, detail_data):
    """Render a detail page: bug-analysis template for --bug_sum sheets, normal template otherwise.
    Both embed the ticket data needed by the interactive panel (see templates/partials/ticket_panel.html)."""
    data = dict(detail_data)
    data.setdefault('base_redmine_url', base_redmine_url)
    data['jira_url'] = jira_url              # the side panel links Jira tickets to Jira, Redmine tickets to Redmine
    # type of the My_Task entry made from a Redmine ticket of this page: Bug for --bug_sum sheets, else Redmine (Jira tickets: SCR)
    data['task_type'] = 'Bug' if (sheet in (bug_only_sheets or []) and sheet not in ip_sheets and sheet not in jira_hier_sheets and sheet not in bom_sheets) else 'Redmine'

    def snap(html):      # review marks of the tickets on this page (used when the page is not served by the helper server)
        ids = set(re.findall(r'data-tid="([^"]+)"', html))
        return json.dumps({i: review_snapshot[i] for i in ids if i in review_snapshot}).replace('</', '<\\/')

    # hierarchies that exist (or were created by hand): offered when a ticket is classified manually in the dashboard
    known = {h for d in bug_hier_dict.values() for h in d} | {h for v in manual_class.values() for h in v}
    known.discard('UNKNOWN')
    data['hier_list'] = json.dumps(sorted(known)).replace('</', '<\\/')

    def snap_info(html):   # review notes (and review time) of the same tickets, shown on hover / click
        ids = set(re.findall(r'data-tid="([^"]+)"', html))
        return json.dumps({i: review_notes[i] for i in ids if i in review_notes}).replace('</', '<\\/')

    if bug_detail_template is not None and sheet in bug_sheets:
        light = sheet in class_sheets and sheet not in bug_only_sheets and sheet not in ip_sheets and sheet not in jira_hier_sheets and sheet not in bom_sheets      # --sheet_w_classification: plain table
        thead, tbody, col_meta, story = build_bug_table(data['table'], light=light)
        data['light'] = light
        data.update({'table': tbody, 'thead': thead, 'col_meta': col_meta, 'story': story, 'review_snap': snap(tbody),
                     'review_info': snap_info(tbody),
                     'report_name': 'IP Release Report' if sheet in ip_sheets else
                                    ('Jira Report' if sheet in jira_hier_sheets else
                                     'BOM Report' if sheet in bom_sheets else
                                     'Classified Report' if (sheet in class_sheets and sheet not in bug_only_sheets) else 'Bug Analysis Report')})
        return bug_detail_template.render(data)
    ids = set(re.findall(r'data-tid="([^"]+)"', data['table']))
    data['story'] = json.dumps({i: ticket_registry[i] for i in ids if i in ticket_registry}).replace('</', '<\\/')
    data['review_snap'] = snap(data['table'])
    data['review_info'] = snap_info(data['table'])
    return detail_template.render(data)

def build_flat_view(sheet, safe_sheet):
    """Flat (one row per ticket, no hierarchy grouping) pages + the view toggle / ticket list shown in Summary.html.
    Views: By hierarchy (built elsewhere), By function team, By assignee, Flat list. When the Configuration sheet has a Name column (sub-groups), EVERY view lists its rows
    under the sub-group headers (the Name) and has its own pages per sub-group, like the hierarchy view; without Names the views are those of the whole sheet."""
    rows_by_id = sheet_rows.get(sheet, {})
    uniq = sheet_unique.get(sheet, {})
    names_of = sheet_ticket_names.get(sheet, {})
    all_name = f'{safe_sheet}_ALL'
    if any(nm for ns in names_of.values() for nm in ns):          # scopes = [(sub-group Name or None, [ticket ids])]
        subs = list(sheet_name_order.get(sheet, []))
        if any('' in ns for ns in names_of.values()):
            subs.append('')                                           # tickets of rows without a Name come last, as "Other"
        scopes = [(sn, sorted(t for t in rows_by_id if sn in names_of.get(t, ()))) for sn in subs]
        scopes = [(sn, ids) for sn, ids in scopes if ids]
    else:
        scopes = [(None, sorted(rows_by_id))]
    SOC_TH = ('<th title="IP release tickets without a SOCTAG (rejected ones not counted)">No SOCTAG</th><th title="SOCTAG filled in but not SOCRTL_x.y.z: please fix">Bad SOCTAG</th>' if sheet in ip_sheets else '')
    ssuf = lambda sn: '' if sn is None else '__' + (re.sub(r'[^a-zA-Z0-9]+', '_', sn).strip('_') or 'Other')

    def sub_row(sn, n, extra='', ids=None):
        """Grey header of a sub-group (Name): ticket count and, for the tickets in `ids`, how many were REJECTED (aborted / stopped)."""
        nr = sum(1 for t in (ids or []) if row_rejected(rows_by_id[t]))
        rej = f' <span class="subgroup-count" style="background:#fee2e2;color:#991b1b" title="aborted / stopped: the release or work was refused">{nr} rejected</span>' if nr else ''
        return '' if sn is None else (f'<tr class="subgroup-row"><th colspan="{10 if sheet in ip_sheets else 8}">{html_escape(sn or "Other")} <span class="subgroup-count">{n} ticket{"" if n == 1 else "s"}</span>{rej}{extra}</th></tr>\n')

    def write_pages(name, title, tids):
        """The five pages (all / open / closed / overdue / rejected) of a set of tickets; returns (open, closed, overdue, new-to-review, updated-since-review, rejected)."""
        pages = {'': '', '_open': '', '_close': '', '_overduedate': '', '_rejected': ''}
        if sheet in ip_sheets:
            pages.update({'_nosoctag': '', '_badsoctag': ''})
        n_open = n_close = n_over = rv_new = rv_upd = n_rej = n_ns = n_bs = 0
        for tid in tids:
            r = rows_by_id[tid]
            marker = BUG_ROW_START + json.dumps(r) + BUG_ROW_END
            closed, overdue = uniq.get(tid, (False, False))
            pages[''] += marker
            if row_rejected(r):
                n_rej += 1
                pages['_rejected'] += marker
            if sheet in ip_sheets and row_nosoc(r):
                n_ns += 1
                pages['_nosoctag'] += marker
            if sheet in ip_sheets and row_badsoc(r):
                n_bs += 1
                pages['_badsoctag'] += marker
            if closed:
                n_close += 1
                pages['_close'] += marker
            else:
                n_open += 1
                pages['_open'] += marker
                if overdue:
                    n_over += 1
                    pages['_overduedate'] += marker
            st = review_status(tid, r.get('upd', ''))
            rv_new += (st == 'New')
            rv_upd += (st == 'Updated')
        for suffix, tbl in pages.items():
            with open(f'{name}{suffix}_subticket_summary.html', 'w') as file:
                file.write(render_detail(sheet, {'issue_id': name, 'issue_subject': title, 'table': tbl}))
        return n_open, n_close, n_over, rv_new, rv_upd, n_rej, n_ns, n_bs

    def soc_tds(name, n_ns, n_bs):
        """IP release sheets: the cells 'No SOCTAG' (amber) and 'Bad SOCTAG' (red) of a row, each linking to its page."""
        return ''.join(
            (f'<td style="text-align:center"><a class="badge-pill-counter badge-rejected" style="{st}" href="{outdir}/{name}{sfx}_subticket_summary.html">{n_}</a></td>' if n_
             else '<td style="text-align:center"><span class="badge-pill-counter badge-zero">0</span></td>')
            for n_, sfx, st in ((n_ns, '_nosoctag', 'background:#fef3c7;color:#92400e'), (n_bs, '_badsoctag', 'background:#fee2e2;color:#991b1b;border:1px solid #ef4444')))

    def view_row(name, label, n, n_open, n_close, n_over, rv_new, rv_upd, n_rej=0, n_ns=0, n_bs=0):
        pct = round(100.0 * n_close / n) if n else 0
        rv_html = ''.join(filter(None, [
            f'<span class="rv-badge rv-new">{rv_new} new</span> ' if rv_new else '',
            f'<span class="rv-badge rv-upd">{rv_upd} updated</span>' if rv_upd else ''])) or '<span class="rv-badge rv-ok">all reviewed</span>'
        return (f'<tr><td><a href="{outdir}/{name}_subticket_summary.html" class="ticket-link"><strong>{html_escape(label)}</strong></a></td>'
                f'<td><div class="bug-pbar"><div class="bug-pbar-fill" style="width:{pct}%;"></div><span>{pct}% closed</span></div></td>'
                f'<td><a href="{outdir}/{name}_subticket_summary.html">{n}</a></td>'
                f'<td class="status-open"><a href="{outdir}/{name}_open_subticket_summary.html">{n_open}</a></td>'
                f'<td class="status-closed"><a href="{outdir}/{name}_close_subticket_summary.html">{n_close}</a></td>'
                f'<td class="status-overduedate"><a href="{outdir}/{name}_overduedate_subticket_summary.html">{n_over}</a></td>'
                + (f'<td style="text-align:center"><a class="badge-pill-counter badge-rejected" href="{outdir}/{name}_rejected_subticket_summary.html">{n_rej}</a></td>' if n_rej else '<td style="text-align:center"><span class="badge-pill-counter badge-zero">0</span></td>') +
                (soc_tds(name, n_ns, n_bs) if sheet in ip_sheets else '') +
                f'<td>{rv_html}</td></tr>\n')

    # Flat list: the whole sheet as one page set (always), + one page set per sub-group
    write_pages(all_name, f'{sheet} - all tickets (flat view)', sorted(rows_by_id))
    list_rows = ''
    for sn, ids in scopes:
        extra = ''
        if sn is not None:
            write_pages(all_name + ssuf(sn), f'{sheet} - {sn or "Other"} - all tickets (flat view)', ids)
            extra = f' <a href="{outdir}/{all_name}{ssuf(sn)}_subticket_summary.html">open the flat table of this group</a>'
        list_rows += sub_row(sn, len(ids), extra, ids)
        for tid in ids:
            r = rows_by_id[tid]
            closed, overdue = uniq.get(tid, (False, False))
            cls = 'fl-closed' if closed else ('fl-overdue' if overdue else 'fl-open')
            due = r.get('due_iso') or 'No Due Date'
            rv_st = review_status(tid, r.get('upd', ''))
            list_rows += (f'<tr><td><a href="{r.get("url") or base_redmine_url + "/issues/" + str(tid)}" target="_blank">{tid}</a></td>'
                          f'<td>{html_escape(str(r["subject"]))}</td><td>{html_escape(str(r["hierarchy"]))}</td>'
                          f'<td class="{cls}">{html_escape(str(r["status"]))}' + (' <span class="rv-badge" style="background:#fee2e2;color:#991b1b">rejected</span>' if row_rejected(r) else '') + f'</td><td>{html_escape(str(r["assignee"]))}</td>'
                          f'<td>{html_escape(str(due))}</td>'
                          f'<td><span class="rv-badge rv-{rv_st.lower()[:3]}">{rv_st}</span></td></tr>\n')
    # Function team view (needs the Excel master module list with a team column): same pages / counts as the hierarchy view, per sub-group
    team_btn = ''
    team_html = ''
    if mod_team and rows_by_id:
        all_teams = set()
        team_rows = ''
        for sn, ids in scopes:
            groups = {}
            for tid in ids:
                for tm in row_teams(rows_by_id[tid]):
                    groups.setdefault(tm, []).append(tid)
            all_teams |= set(groups)
            team_rows += sub_row(sn, len(ids), ids=ids)
            for tm in sorted(groups, key=lambda t: (t == 'UNKNOWN', -len(groups[t]), t)):
                tids = groups[tm]
                tname = f'{safe_sheet}_TEAM_' + (re.sub(r'[^a-zA-Z0-9]+', '_', tm).strip('_') or 'Unknown') + ssuf(sn)
                cnt = write_pages(tname, f'{sheet} - ' + (f'{sn or "Other"} - ' if sn is not None else '') + f'Function team: {tm}', tids)
                team_rows += view_row(tname, tm, len(tids), *cnt)
        print(f'HTML tables written for {len(all_teams)} function teams of {sheet}')
        team_btn = f'<button type="button" class="vt-btn" onclick="bugView(this,\'team\')">By function team ({len(all_teams)})</button>'
        team_html = ('<div class="team-view" style="display:none"><div class="flat-wrap"><table class="flatTable teamTable"><thead><tr>'
                     '<th>Function team</th><th>Progress</th><th>Total</th><th>Open</th><th>Close</th><th>OverDueDate</th><th title="aborted or stopped">Rejected</th>' + SOC_TH + '<th>To review</th>'
                     '</tr></thead><tbody>' + team_rows + '</tbody></table></div></div>')
    # Assignee view: same table and pages, one row per assignee, per sub-group
    asg_btn = ''
    asg_html = ''
    if rows_by_id:
        all_asg = set()
        asg_rows = ''
        for sn, ids in scopes:
            agroups = {}
            for tid in ids:
                agroups.setdefault(str(rows_by_id[tid].get('assignee') or 'Unassigned'), []).append(tid)
            all_asg |= set(agroups)
            asg_rows += sub_row(sn, len(ids), ids=ids)
            for n_a, who in enumerate(sorted(agroups, key=lambda t: (t in ('Unassigned', '-'), -len(agroups[t]), t)), start=1):
                tids = agroups[who]
                tname = f'{safe_sheet}_ASG{n_a}_' + (re.sub(r'[^a-zA-Z0-9]+', '_', who).strip('_')[:40] or 'Unassigned') + ssuf(sn)
                cnt = write_pages(tname, f'{sheet} - ' + (f'{sn or "Other"} - ' if sn is not None else '') + f'Assignee: {who}', tids)
                asg_rows += view_row(tname, who, len(tids), *cnt)
        print(f'HTML tables written for {len(all_asg)} assignees of {sheet}')
        asg_btn = f'<button type="button" class="vt-btn" onclick="bugView(this,\'assignee\')">By assignee ({len(all_asg)})</button>'
        asg_html = ('<div class="asg-view" style="display:none"><div class="flat-wrap"><table class="flatTable asgTable"><thead><tr>'
                    '<th>Assignee</th><th>Progress</th><th>Total</th><th>Open</th><th>Close</th><th>OverDueDate</th><th title="aborted or stopped">Rejected</th>' + SOC_TH + '<th>To review</th>'
                    '</tr></thead><tbody>' + asg_rows + '</tbody></table></div></div>')
    js = ("<script>function bugView(btn,v){var box=btn.closest('.collapse');"
          "box.querySelector('.table-responsive').style.display=(v==='hier')?'':'none';"
          "box.querySelector('.flat-view').style.display=(v==='flat')?'':'none';"
          "var t=box.querySelector('.team-view');if(t){t.style.display=(v==='team')?'':'none';}"
          "var a=box.querySelector('.asg-view');if(a){a.style.display=(v==='assignee')?'':'none';}"
          "btn.parentNode.querySelectorAll('.vt-btn').forEach(function(b){b.classList.toggle('active',b===btn);});}</script>")
    return ('<div class="view-toggle"><span>View:</span>'
            '<button type="button" class="vt-btn active" onclick="bugView(this,\'hier\')">By hierarchy</button>'
            + team_btn + asg_btn +
            f'<button type="button" class="vt-btn" onclick="bugView(this,\'flat\')">Flat list ({len(rows_by_id)})</button>'
            f'<a href="{outdir}/{all_name}_subticket_summary.html">Open flat table (filter / edit / export)</a></div>'
            '<div class="flat-view" style="display:none"><div class="flat-wrap"><table class="flatTable"><thead><tr>'
            '<th>ID</th><th>Subject</th><th>Hierarchy</th><th>Status</th><th>Assignee</th><th>Due Date</th><th>Review</th></tr></thead><tbody>'
            + list_rows + '</tbody></table></div></div>' + team_html + asg_html + js)

# Summarize a ticket and formating
def summarize_ticket(issue_id,mode):
    global markdown_table
    global html_content
    global html_content_open
    global html_content_close
    global html_content_overduedate
    global issue_sum_dict
    global issue_related_id_dict
    global bug_hier_dict
    # bug sheets also need the journals (shown in the click-to-open detail panel)
    if embed_details:       # journals are needed for the embedded details (all sheets)
        subissue = get_issue(issue_id, 'journals')
    else:
        subissue = get_issue(issue_id)
    subproject   = subissue.project.name if hasattr(subissue,'project') else 'N/A'
    subid        = subissue.id
    subtracker   = subissue.tracker.name if hasattr(subissue, 'tracker') else 'N/A'
    subsubject   = subissue.subject if hasattr(subissue, 'subject') else 'No Subject'
    substatus    = subissue.status.name if hasattr(subissue, 'status') else 'No Status'
    subdone      = subissue.done_ratio if hasattr(subissue, 'done_ratio') else 0
    subpriority  = subissue.priority.name if hasattr(subissue, 'priority') else 'No Priority'
    subassignee  = subissue.assigned_to.name if hasattr(subissue, 'assigned_to') else 'Unassigned'
    substartdate = format_date(subissue.start_date) if hasattr(subissue, 'start_date') else 'No Start Date'
    subduedate   = format_date(subissue.due_date) if hasattr(subissue, 'due_date') else 'No Due Date'

    # Update information to markdown table
    done_progress_bar = create_progress_bar(subdone)
    # Check due date
    # Check if the issue has start and due dates
    time_progress_bar = ''
    if substartdate != 'No Start Date' and subduedate != 'No Due Date':
        time_progress_bar = create_time_progress_bar(subissue.start_date,subissue.due_date,substatus)
    else:
        time_progress_bar = subduedate
    if mode == 'Summarize':
        markdown_table += f'| #{subid} | {subtracker} | {subsubject} | {substatus} | {done_progress_bar} | {subpriority} | {subassignee} | {substartdate} | {time_progress_bar} |\n'
    
    # Determine progress bar class based on % Done
    progress_class = ""
    if subdone < 30:
        progress_class = "progress-low"    # Red for low progress
    elif subdone < 70:
        progress_class = "progress-medium" # Yellow for medium progress
    else:
        progress_class = "progress-high"   # Green for high progress
    
    # Status formatting
    status_class = 'status-open' if substatus.lower() == 'open' else 'status-closed'
    
    subupd = upd_str(subissue)      # for the Review column (New / Updated / Reviewed)
    # Add subticket information as an HTML row with hyperlink on ticket ID and progress bar for % Done
    html_content_tmp = '''
    <tr data-tid="{subid}">
        <td>{subproject}</td>
        <td><input type="checkbox" class="rowsel" data-tid="{subid}"><a href="{base_redmine_url}/issues/{subid}" target="_blank">{subid}</a></td>
        <td>{subtracker}</td>
        <td>{subsubject}</td>
        <td class="rv-cell" data-tid="{subid}" data-upd="{subupd}"></td>
        <td class="{status_class}">{substatus}</td>
        <td>
            <div class="progress-bar-container">
                <div class="progress-bar {progress_class}" style="width: {subdone}%;">
                    {subdone}%
                </div>
            </div>
        </td>
        <td>{subpriority}</td>
        <td>{subassignee}</td>
        <td>{substartdate}</td>
        <td>{subduedate}</td>
    </tr>
    '''.format(
        base_redmine_url=base_redmine_url,
        subproject=subproject,
        subid=subid,
        subtracker=subtracker,
        subsubject=subsubject,
        status_class=status_class,
        substatus=substatus,
        progress_class=progress_class,
        subdone=subdone,
        subpriority=subpriority,
        subassignee=subassignee,
        substartdate=substartdate,
        subduedate=time_progress_bar,
        subupd=subupd
    )
    register_ticket(subissue, subsubject)     # current values for the interactive (editable) pages
    try:
        _due = str(subissue.due_date) if getattr(subissue, 'due_date', None) else ''
    except Exception:
        _due = ''
    index_ticket(subid, sheet=current_sheet, subject=subsubject, status=substatus, closed=substatus.lower() in CLOSED_NAMES_IDX, assignee=subassignee,
                 due=_due, project=subproject, url=f'{base_redmine_url}/issues/{subid}', priority=subpriority, tracker=subtracker,
                 created=(str(subissue.created_on)[:10] if hasattr(subissue, 'created_on') else ''),
                 closed_on=(str(subissue.closed_on)[:10] if hasattr(subissue, 'closed_on') and subissue.closed_on else ''))
    story_data = None
    if embed_details:       # --embed_details yes: description + journals of EVERY ticket (any sheet) go into the page
        story_data = get_issue_story(subissue)
        story_data['loaded'] = True
        ticket_registry[str(subissue.id)].update(story_data)
    # --- Bug / IP-release analysis: carry a structured row if this ticket belongs to a --bug_sum / --ip_release_sum sheet ---
    curr_sheet_for_bug = current_sheet
    is_bug_sheet = curr_sheet_for_bug in bug_sheets if bug_sheets else False
    _bom_unreadable = False
    if is_bug_sheet and curr_sheet_for_bug in ip_sheets and not ip_ticket_has_bom_info(subissue):
        # IP release sheets: a ticket without the BOM file name, version and path in its description is not a usable release ticket. When its description has the IP release keywords it is KEPT with the
        # hierarchy UNKNOWN (so that it is checked by hand); with no keyword at all it is left out of the IP release sum
        if ip_ticket_has_keywords(subissue):
            _bom_unreadable = True
            print(f'--> #{subid}: BOM File Name / version / path not readable in the description (table not recognised): kept in "{curr_sheet_for_bug}" with hierarchy UNKNOWN, please check it')
        else:
            print(f'--> #{subid}: left out of the IP release sum of "{curr_sheet_for_bug}" (no IP release keyword and no BOM info in the description)')
            ip_ignored.setdefault(curr_sheet_for_bug, []).append(str(subid))
            is_bug_sheet = False
    if is_bug_sheet:
        bug_info = get_issue_bug_info(subissue)
        # Classification order (strict, the first one that applies is the ONLY source):
        #   1. 'Hierarchy Name of ...' custom field (X5Lv2 / SHURA / X5Hv2, then 'Hierarchical name')  -> hierarchy from that field alone
        #   2. 'Module/IP name' custom field (names known to the master module list)            -> hierarchy + function team from those modules
        #   3. IP release sheets: BOM file + master list;   4. the subject (never when the ticket carries a hierarchy field, even empty)
        has_f1 = bug_info.get('raw_hierarchy') not in (None, '', '-')
        names2 = subject_ip_names(bug_info.get('module_ip')) if (bug_info.get('module_ip') and mod_hier) else []
        is_ip = curr_sheet_for_bug in ip_sheets
        ip_inf = get_issue_ip_info(subissue, use_subject=not (bug_info.get('has_hier_cf') or names2)) if is_ip else None
        if (not is_ip) and bug_info.get('has_hier_cf') and not has_f1:
            # BUG sheet, hierarchy field present but empty: the ticket stays UNKNOWN; the other rules only PROPOSE a hierarchy (shown in the table)
            pnames, psrc = (names2, 'Module/IP name') if names2 else (subject_ip_names(subsubject), 'subject')
            if pnames:
                pnote = ''
                if psrc == 'subject':
                    pnames, ph, pnote = narrow_by_subject_hier(pnames, subsubject)      # a hierarchy named in the subject narrows a multi-hierarchy IP
                else:
                    ph = sorted({mod_hier[n] for n in pnames})
                bug_info['proposed'] = {'hiers': ph, 'why': f'{psrc}: ' + ', '.join(pnames[:6]) + (f' ({pnote})' if pnote else '')}      # shown in the Hierarchy column, the ticket stays UNKNOWN
                bug_info['tf'] = _mod_tf(pnames)       # the function team is not a hierarchy: it follows the module names found
                print(f'--> #{subid}: hierarchy field is empty -> UNKNOWN, proposed {ph} from the {psrc} <- {pnames[:6]}')
        elif has_f1 or names2:
            # the hierarchy is decided by the field / Module-IP name; the FUNCTION TEAM comes from the best module names available:
            # Module/IP name field, else the BOM (IP release sheets), else the subject
            tn = names2
            if ip_inf is not None:
                nmod = len(_mod_tf([]))
                head, rest = ip_inf['tf'][:nmod], ip_inf['tf'][nmod:]
                if not tn and head and str(head[0][1]).strip() in ('-', ''):       # the BOM gave no module
                    tn = subject_ip_names(subsubject)
                bug_info['tf'] = (_mod_tf(tn) if tn else head) + rest
            else:
                tn = tn or subject_ip_names(subsubject)
                if tn:
                    bug_info['tf'] = _mod_tf(tn)
            if has_f1:
                print(f'--> #{subid}: hierarchy {bug_info["hierarchy"]} taken from the hierarchy custom field only')
            else:
                hs = sorted({mod_hier[n] for n in names2})
                bug_info['hiers'] = hs
                bug_info['hierarchy'] = ', '.join(hs)
                print(f'--> #{subid}: classified from the Module/IP name field "{str(bug_info["module_ip"])[:60]}": {hs} <- {names2[:6]}')
        elif ip_inf is not None:
            bug_info.update(ip_inf)      # BOM + master module list, description table (+ subject unless the ticket has the hierarchy field)
        elif not bug_info.get('has_hier_cf'):
            apply_subject_hier(bug_info, subsubject, 'Bug', subid)       # last choice = the subject
        if is_ip:       # IP release sheets: the hierarchies named by the release checklist are added to the classification (with a warning), whatever decided the first ones
            _apply_checklist(bug_info, (ip_rel_extra.get(str(subid)) or {}).get('checklist'), subid)
        if _bom_unreadable:          # the BOM table could not be read: UNKNOWN, what the other rules found is only proposed
            _oh = [h for h in (bug_info.get('hiers') or [bug_info.get('hierarchy')]) if h and h != 'UNKNOWN']
            if _oh:
                bug_info['proposed'] = {'hiers': _oh, 'why': 'BOM table not readable; found from the subject / module names'}
            bug_info['hiers'] = ['UNKNOWN']
            bug_info['hierarchy'] = 'UNKNOWN'
            _fl = (ip_rel_extra.get(str(subid)) or {}).get('files') or {}
            bug_info['note'] = ('BOM File Name / version / path could not be read from the description table (found %d file name(s), %d with a revision, %d with a link): check the ticket by hand'
                                   % (len(_fl), sum(1 for r_, u_ in _fl.values() if r_ is not None), sum(1 for r_, u_ in _fl.values() if u_)))
        hiers = bug_info.get('hiers') or [bug_info['hierarchy']]
        manual = manual_class.get(str(subid))          # a classification chosen by hand in the dashboard wins
        if manual:
            hiers = list(manual)
            bug_info['hierarchy'] = ', '.join(hiers)
        bug_row = {
            'project': subproject, 'id': subid, 'tracker': subtracker, 'subject': subsubject,
            'status': substatus, 'status_class': status_class, 'hierarchy': bug_info['hierarchy'],
            'proposed': None if manual else bug_info.get('proposed'),
            'note': '' if manual else (bug_info.get('note') or ''),
            'done': subdone, 'progress_class': progress_class, 'priority': subpriority,
            'assignee': subassignee, 'start': substartdate, 'due_html': time_progress_bar,
            'cf': bug_info['cf'], 'tf': bug_info.get('tf', []), 'upd': subupd, 'hiers': hiers, 'manual': bool(manual),
            'status_id': _rid(subissue, 'status'), 'priority_id': _rid(subissue, 'priority'),
            'assignee_id': _rid(subissue, 'assigned_to'),
            'due_iso': str(subissue.due_date) if hasattr(subissue, 'due_date') else '',
        }
        if story_data:          # --embed_details yes
            bug_row.update(story_data)   # adds 'desc', 'desc_html' and 'journals'
        html_content_tmp = BUG_ROW_START + json.dumps(bug_row) + BUG_ROW_END
        is_closed = substatus in ['Closed','Aborted','Stopped','Approved&Closed']
        is_overdue = (not is_closed) and subduedate != 'No Due Date' and subissue.due_date < date.today()
        sheet_unique.setdefault(curr_sheet_for_bug, {})[subid] = (is_closed, is_overdue)
        sheet_rows.setdefault(curr_sheet_for_bug, {})[subid] = bug_row
        note_ticket_name(curr_sheet_for_bug, subid)          # Name sub-group of the Configuration row
        # --- Accumulate hierarchy statistics (a ticket is listed under each of its hierarchies, once per hierarchy) ---
        for hier_key in hiers:
            if curr_sheet_for_bug not in bug_hier_dict:
                bug_hier_dict[curr_sheet_for_bug] = {}
            if hier_key not in bug_hier_dict[curr_sheet_for_bug]:
                bug_hier_dict[curr_sheet_for_bug][hier_key] = {'Total': 0, 'Open': 0, 'Close': 0, 'OverDueDate': 0, 'html': '', 'html_open': '', 'html_close': '', 'html_overduedate': ''}
            if (curr_sheet_for_bug, hier_key, subid) not in bug_hier_seen:
                bug_hier_seen.add((curr_sheet_for_bug, hier_key, subid))
                hd = bug_hier_dict[curr_sheet_for_bug][hier_key]
                hd['Total'] += 1
                hd['html'] += html_content_tmp
                if is_closed:
                    hd['Close'] += 1
                    hd['html_close'] += html_content_tmp
                else:
                    hd['Open'] += 1
                    hd['html_open'] += html_content_tmp
                    if is_overdue:
                        hd['OverDueDate'] += 1
                        hd['html_overduedate'] += html_content_tmp

    if mode == 'Summarize':
        # Update the summary for each parent ticket
        issue_sum_dict[ISSUE_ID]['ID'] = f'<a href="{base_redmine_url}/issues/{ISSUE_ID}" target="_blank">{ISSUE_ID}</a>'
        issue_sum_dict[ISSUE_ID]['Subject'] = f'<a href="{outdir}/{ISSUE_ID}_subticket_summary.html" class="ticket-link">{parent_issue.subject if hasattr(parent_issue, "subject") else "No Subject"}</a>'
        issue_sum_dict[ISSUE_ID]['Assignee'] = parent_issue.assigned_to.name if hasattr(parent_issue, 'assigned_to') else 'Unassigned'
        html_content += html_content_tmp
        if substatus in ['Closed','Aborted','Stopped','Approved&Closed']:
            issue_sum_dict[ISSUE_ID]['Close'] += 1
            html_content_close += html_content_tmp
        else:
            issue_sum_dict[ISSUE_ID]['Open'] += 1
            html_content_open += html_content_tmp
            if subduedate != 'No Due Date':
                if subissue.due_date < date.today():
                    issue_sum_dict[ISSUE_ID]['OverDueDate'] += 1
                    html_content_overduedate += html_content_tmp
    if mode == 'MonitorIssue':
        # Update the summary for each parent ticket
        issue_sum_dict[NONE_ISSUE_NAME]['ID'] = f'<a href="{base_redmine_url}/issues/{NONE_ISSUE_NAME}" target="_blank">{NONE_ISSUE_NAME}</a>'
        issue_sum_dict[NONE_ISSUE_NAME]['Subject'] = f'<a href="{outdir}/{NONE_ISSUE_NAME}_subticket_summary.html" class="ticket-link">{subissue.subject if hasattr(subissue, "subject") else "No Subject"}</a>'
        issue_sum_dict[NONE_ISSUE_NAME]['Assignee'] = subissue.assigned_to.name if hasattr(subissue, 'assigned_to') else 'Unassigned'
        html_content[NONE_ISSUE_NAME] += html_content_tmp
        if substatus in ['Closed','Aborted','Stopped','Approved&Closed']:
            issue_sum_dict[NONE_ISSUE_NAME]['Close'] += 1
            html_content_close[NONE_ISSUE_NAME] += html_content_tmp
        else:
            issue_sum_dict[NONE_ISSUE_NAME]['Open'] += 1
            html_content_open[NONE_ISSUE_NAME] += html_content_tmp
            if subduedate != 'No Due Date':
                if subissue.due_date < date.today():
                    issue_sum_dict[NONE_ISSUE_NAME]['OverDueDate'] += 1
                    html_content_overduedate[NONE_ISSUE_NAME] += html_content_tmp
    if mode == 'MonitorNoneIssue':
        # Update the summary for each parent ticket
        issue_sum_dict[NONE_ISSUE_NAME]['Subject'] = f'<a href="{outdir}/{NONE_ISSUE_NAME}_subticket_summary.html" class="ticket-link">{NONE_ISSUE_NAME}</a>'
        html_content[NONE_ISSUE_NAME] += html_content_tmp
        if substatus in ['Closed','Aborted','Stopped','Approved&Closed']:
            issue_sum_dict[NONE_ISSUE_NAME]['Close'] += 1
            html_content_close[NONE_ISSUE_NAME] += html_content_tmp
        else:
            issue_sum_dict[NONE_ISSUE_NAME]['Open'] += 1
            html_content_open[NONE_ISSUE_NAME] += html_content_tmp
            if subduedate != 'No Due Date':
                if subissue.due_date < date.today():
                    issue_sum_dict[NONE_ISSUE_NAME]['OverDueDate'] += 1
                    html_content_overduedate[NONE_ISSUE_NAME] += html_content_tmp
    # Done updating summary
    print(f'--> Summarizing {issue_id}')
# get tickets information and write back to excel
def get_ticket_to_excel(issue_id, row, col):
    subissue     = get_issue(issue_id)
    subproject   = subissue.project.name if hasattr(subissue,'project') else ''
    subid        = subissue.id
    subtracker   = subissue.tracker.name if hasattr(subissue, 'tracker') else ''
    subsubject   = subissue.subject if hasattr(subissue, 'subject') else ''
    substatus    = subissue.status.name if hasattr(subissue, 'status') else ''
    subpriority  = subissue.priority.name if hasattr(subissue, 'priority') else ''
    subassignee  = subissue.assigned_to.name if hasattr(subissue, 'assigned_to') else ''
    substartdate = format_date(subissue.start_date) if hasattr(subissue, 'start_date') else ''
    subduedate   = format_date(subissue.due_date) if hasattr(subissue, 'due_date') else ''
    ### Write to excel ###
    ws.cell(row,col+1).value = subproject
    ws.cell(row,col+2).value = subid
    ws.cell(row,col+3).value = subissue.parent.id if hasattr(subissue,'parent') else ''
    ws.cell(row,col+4).value = subtracker
    ws.cell(row,col+5).value = subsubject
    ws.cell(row,col+6).value = subissue.description if hasattr(subissue,'description') else ''
    ws.cell(row,col+8).value = substatus
    ws.cell(row,col+10).value = subassignee
    ws.cell(row,col+11).value = '; '.join([watcher.name for watcher in subissue.watchers]) if hasattr(subissue, 'watchers') else ''

    ws.cell(row,col+12).value = subpriority
    ws.cell(row,col+13).value = substartdate
    ws.cell(row,col+14).value = subduedate

    # Done updating summary
    print(f'--> Getting {issue_id} and writing to excel')

# Format the hyperlink in redmine description and write it to excel
def redmine2excel_hyperlink_conversion(redmine_link):
    if pt:=re.search(r'\"([^\"]*)\"\:(.*)',redmine_link):
        link_text = pt.group(1).strip()
        link_value = pt.group(2).strip()
    else:
        link_text = redmine_link
        link_value = None
    return link_text, link_value
def get_df_col_index(df,pattern):
    cols = [df.columns.get_loc(col) for col in df.columns if re.search(rf'{pattern}',col)]
    # print(f'-->{pattern}:{cols}')
    if cols:
        return int(cols[0])
    else:
        return -1
# Helper function to extract multiline fields with support for comma/semicolon-separated values
def extract_multiline_field(description, field_name, regex_pattern=None):
    """
    Extracts a field from description, handles both newline and comma/semicolon separation.
    
    Supports formats like:
    [field_name]:item1
    [field_name]:item2
    
    Or: [field_name]:item1,item2;item3
    
    Returns items joined by newlines.
    """
    if not description or description == '':
        return ''
    
    if regex_pattern is None:
        regex_pattern = rf'\[{field_name}\]\s*\:*\s*([^\n\r]+)'
    
    matches = re.findall(regex_pattern, description, re.MULTILINE)
    
    if not matches:
        return ''
    
    items = []
    for match in matches:
        if re.search(r'\s*\[.*\]\s*\:', match):
            continue
        
        sub_items = re.split(r'[,;]', match)
        for item in sub_items:
            item = item.strip()
            if item:
                items.append(item)
    
    return "\n".join(items)

def _tag_value_rx(tag):
    """Regex of the value of [tag]: ON ITS LINE only: it stops at the end of the line or at the next [other_tag]: of the same line (an empty value never takes
    the next line, e.g. [CT_status]: followed by [VER_PIC]: ...)."""
    return r'\[%s\][ \t]*:*[ \t]*((?:(?!\[[A-Za-z0-9_]+\][ \t]*:)[^\n\r])*)' % re.escape(tag)


def _set_tag_value(desc, tag, value):
    """desc with the value of the first [tag]: replaced by value (the whole old value of that line, never the next line). A [tag]: that an older version of the
    script glued to the end of the line (e.g. '[CT_status]: DoneDoneDone[VER_PIC]: x') is put back on its own line, so the description is repaired too."""
    rx = re.compile(_tag_value_rx(tag))
    def rep(m):
        glued = m.end() < len(desc) and desc[m.end()] == '['        # the value ended at the next [tag]: of the same line
        return '[%s]: %s%s' % (tag, value, '\n' if glued else '')
    return rx.sub(rep, desc, count=1)


# get tickets information and write back to excel for Project specifically
def get_ticket_to_excelPrj(issue_id, row, col):
    global srow, scol, status_file_is_updated
    subissue     = get_issue(issue_id)
    subproject   = subissue.project.name if hasattr(subissue,'project') else ''
    subid        = subissue.id
    subtracker   = subissue.tracker.name if hasattr(subissue, 'tracker') else ''
    subsubject   = subissue.subject if hasattr(subissue, 'subject') else ''
    substatus    = subissue.status.name if hasattr(subissue, 'status') else ''
    subdone      = subissue.done_ratio if hasattr(subissue, 'done_ratio') else 0
    subpriority  = subissue.priority.name if hasattr(subissue, 'priority') else ''
    subassignee  = subissue.assigned_to.name if hasattr(subissue, 'assigned_to') else ''
    substartdate = format_date(subissue.start_date) if hasattr(subissue, 'start_date') else ''
    subduedate   = format_date(subissue.due_date) if hasattr(subissue, 'due_date') else ''
    subdescription = subissue.description if hasattr(subissue,'description') else ''
    subwatcher = '; '.join([watcher.name for watcher in subissue.watchers]) if hasattr(subissue, 'watchers') else ''
    subparentid = subissue.parent.id if hasattr(subissue,'parent') else ''
    milestone = ''
    instance = ''
    input_spec_status = ''
    ticket_type = ''
    impl_spec_location = ''
    rtl_release_info = ''
    change_point = ''
    impact_hier = ''
    design_status = ''
    ctsim_target = ''
    UT_vms = ''
    UT_item_name = ''
    UT_number_of_item = ''
    UT_status = ''
    CT_vms = ''
    CT_item_name = ''
    CT_number_of_item = ''
    CT_status = ''
    rtl_pic = ''
    ver_pic = ''
    map2ts_number = ''
    dummy_ticket = 0

    if pt:=re.search(r'(.*\[02_01_Doc\]_TS)\s*\>\>\s*(DF\d+\.*\d*[^\]]*|DN\d+\.*\d*.*|CF\d*\.*\d*|CN\d*\.*\d*)\s*\>\>\s*([a-zA-Z0-9_,\ ]+)\s*\>\>\s*(.*)',subsubject):
        milestone = pt.group(2).strip()
        instance = pt.group(3).strip()
        ticket_type = 'Change point'
        change_point = subsubject
    elif pt:=re.search(r'(.*\[02_04_Checking\]_BUG)\s*.*\[(DF\d+\.*\d*[^\]]*|DN\d+\.*\d*.*|CF\d*\.*\d*|CN\d*\.*\d*)\]\s*\[([a-zA-Z0-9_,\ ]+)\]\s*.*',subsubject):
        milestone = pt.group(2).strip()
        instance = pt.group(3).strip()
        ticket_type = 'Bug fix'
        change_point = subsubject
    # Mapping instance/Module to make it consistent
    if instance:
        if instance.upper() == 'RGX':
            instance = 'GPU'
        if re.search(r'(.*CSD.*|.*DBE.*|.*RETENTREG.*)',instance.upper()):
            instance = '[DBG]'+instance
        if re.search(r'(.*SHIPM.*|.*CRAC.*|.*LIFEC.*|.*SECROM.*)',instance.upper()):
            instance = '[SEC]'+instance
        instance = instance.upper()
    input_spec_status = extract_multiline_field(subdescription, 'Input_spec_status')
    impl_spec_location = extract_multiline_field(subdescription, 'Impl_spec')
    rtl_release_info = extract_multiline_field(subdescription, 'RTL_release_info')
    ctsim_target = extract_multiline_field(subdescription, 'CTsim_target')
    impact_hier = extract_multiline_field(subdescription, 'Impact_hier')
    rtl_pic = extract_multiline_field(subdescription, 'RTL_PIC')
    UT_vms = extract_multiline_field(subdescription, 'UT_vms', r'\[UT_vms\]\s*\:*\s*(http.*|\/.*)')
    UT_item_name = extract_multiline_field(subdescription, 'UT_item_name')
    UT_number_of_item = extract_multiline_field(subdescription, 'UT_number_of_item')
    ver_pic = extract_multiline_field(subdescription, 'VER_PIC')
    map2ts_number = extract_multiline_field(subdescription, 'Map2TS_number')
    UT_status = extract_multiline_field(subdescription, 'UT_status', _tag_value_rx('UT_status'))
    if UT_item_name and UT_vms:
        UT_status_tmp = get_vms_status(UT_vms,UT_item_name)
        if UT_status_tmp and UT_status_tmp != UT_status:
            subdescription = _set_tag_value(subdescription, 'UT_status', UT_status_tmp)
            UT_status = UT_status_tmp
    CT_item_name = extract_multiline_field(subdescription, 'CT_item_name')
    CT_number_of_item = extract_multiline_field(subdescription, 'CT_number_of_item')
    CT_vms = extract_multiline_field(subdescription, 'CT_vms', r'\[CT_vms\]\s*\:*\s*(http.*|\/.*)$')
    CT_status = extract_multiline_field(subdescription, 'CT_status', _tag_value_rx('CT_status'))
    if CT_item_name and CT_vms:
        CT_status_tmp = get_vms_status(CT_vms,CT_item_name)
        if CT_status_tmp and CT_status_tmp != CT_status:
            subdescription = _set_tag_value(subdescription, 'CT_status', CT_status_tmp)
            CT_status = CT_status_tmp
    # Update ticket description:
    if subissue.description != subdescription:
        subissue.description = subdescription
        subissue.save()
        print(f'--> Updated {subissue.id}')     

    if not len(re.findall(r'\[Input_spec_status\]',subdescription, re.MULTILINE)):
        design_status = 'Dummy'
        ticket_type = ''
        design_done_ratio = create_excel_progress_bar(subdone)
    elif substatus in ['Closed','Approved&Closed']:  
        design_status = 'Done'
        design_done_ratio = create_excel_progress_bar(subdone)
    elif substatus in ['Stopped','Aborted']:  
        design_status = substatus
        ticket_type = ''
        design_done_ratio = create_excel_progress_bar(subdone)
    else:
        design_status = 'NY'
        design_done_ratio = create_excel_progress_bar(subdone)
    #Find row index where "Redmine Ticket" is "230782"
    row_index = status_df.index[status_df["Redmine Ticket"].astype(str).str.strip() == str(issue_id)].tolist()
    # print(f'--> {status_df["Redmine Ticket"].str.strip()}:{issue_id}: {row_index}')
    if row_index:
        row = row_index[-1] + 2
        srow = srow
    else:
        row = srow
        srow += 1
    ### Write to excel ###
    status_ticket_dict = {
        "Milestone":milestone,
        "Module.*Category":instance,
        "Input Spec Status":input_spec_status,
        "Redmine Ticket":issue_id,
        "Bug fix.*change point":ticket_type,
        "DesignItem.*ChangePoint":change_point,
        "Implement spec location":impl_spec_location,
        "Impact hier":impact_hier,
        "Design Status":design_status,
        "RTL release":rtl_release_info,
        "Target CT sim":ctsim_target,
        "RTL PIC":rtl_pic,
        "UT item name":UT_item_name,
        "UT Status":UT_status,
        "CT item name":CT_item_name,
        "CT Status":CT_status,
        "Map to TS number":map2ts_number,
    }
    for item,value in status_ticket_dict.items():
        col = get_df_col_index(status_df,item)
        if col >= 0:
            col += 1 
            if (not row_index) or (value != status_df.iloc[row-2,col-1]):
                wsstatus.cell(row,col).value = value 
                wsstatus.cell(row,col).font = Font(color=red)
                status_file_is_updated = 1
            else:
                wsstatus.cell(row,col).font = Font(color=black)
            if item == "Design Status":
                wsstatus.cell(row,col).fill = design_done_ratio
            if item == "Redmine Ticket":
                wsstatus.cell(row,col).value = int(value)
                wsstatus.cell(row,col).hyperlink = f'http://masl002.eda.renesas.com/issues/{value}'
                wsstatus.cell(row,col).style = 'Hyperlink'
           
            if item == "UT item name":
                col += 1
                if (not row_index) or (UT_number_of_item != status_df.iloc[row-2,col-1]):
                    wsstatus.cell(row,col).value = UT_number_of_item 
                    wsstatus.cell(row,col).font = Font(color=red)
                    status_file_is_updated = 1
                else:
                    wsstatus.cell(row,col).font = Font(color=black)
            if item == "UT Status":
                col += 1
                if (not row_index) or (ver_pic != status_df.iloc[row-2,col-1]):
                    wsstatus.cell(row,col).value = ver_pic
                    wsstatus.cell(row,col).font = Font(color=red)
                    status_file_is_updated = 1
                else:
                    wsstatus.cell(row,col).font = Font(color=black)

            if item == "CT item name":
                col += 1
                if (not row_index) or (CT_number_of_item != status_df.iloc[row-2,col-1]):
                    wsstatus.cell(row,col).value = CT_number_of_item 
                    wsstatus.cell(row,col).font = Font(color=red)
                    status_file_is_updated = 1
                else:
                    wsstatus.cell(row,col).font = Font(color=black)
            if item == "CT Status":
                col += 1
                if (not row_index) or (ver_pic != status_df.iloc[row-2,col-1]):
                    wsstatus.cell(row,col).value = ver_pic
                    wsstatus.cell(row,col).font = Font(color=red)
                    status_file_is_updated = 1
                else:
                    wsstatus.cell(row,col).font = Font(color=black)
        else:
            pass

    # Done updating summary
    print(f'--> Getting {issue_id} and writing to excel')

# post a comment on redmine
def post_comment_with_metadata(issue_id, comment, status=None, assigned_to=None):
    issue_cache.clear()   # data is about to change
    try:
        # Get the issue
        issue = redmine.issue.get(issue_id)
        
        # Post the comment
        issue.notes = comment
        
        # Optionally update the issue status
        if status:
            issue.status_id = status  # Use Redmine status ID
        
        # Optionally update the assignee
        if assigned_to:
            issue.assigned_to_id = assigned_to  # Use Redmine user ID
        
        # Save the changes
        issue.save()
        
        print(f"--> Successfully posted comment and updated issue #{issue_id}")
    except Exception as e:
        print(f"--> Failed to post comment or update issue #{issue_id}: {e}")
# Filter tickets based on criteria
# Function to further filter issues based on ticket subject pattern (regex)
def matches_subject_pattern(issue, pattern):
    pattern_found = 0
    for pattern in str(pattern).split(';'):
        pattern = pattern.strip()
        if pattern and pattern not in ['nan','NaN','NaT']:
            pattern = re.compile(rf'{pattern}',re.IGNORECASE)
            if pattern.search(str(issue.subject)):
                pattern_found += 1
        else:
            return True
    if not pattern_found:
        return False
    return True
# Function to further filter issues based on ticket assignee (regex)
def matches_assignee_pattern(issue, pattern):
    pattern_found = 0
    for pattern in str(pattern).split(';'):
        pattern = pattern.strip()
        if pattern and pattern not in ['nan','NaN','NaT']:
            pattern = re.compile(rf'{pattern}',re.IGNORECASE)
            if pattern.search(str(issue.assigned_to.name if hasattr(issue, 'assigned_to') else 'Unassigned')):
                pattern_found += 1
        else:
            return True
    if not pattern_found:
        return False
    return True
# Function to handle NaN, split by ';', exclude [Exclude] keyword
def extract_values(column_value, conversion_dict=None):
    if column_value in ['nan','NaN','NaT']:
        return None
    if '[Exclude]' not in column_value:
        values = [x.strip() for x in str(column_value).split(';')]
        exclude_list = list()
        if conversion_dict:
            return [conversion_dict.get(value, None) for value in values if value]  # Convert using dict if provided
    else:
        exclude_list = re.sub('\[Exclude\]','',str(column_value))
        exclude_list = [x.strip() for x in str(exclude_list).split(';')]
        values = list()
        if conversion_dict:
            return [conversion_dict.get(key, None) for key in conversion_dict.keys() if key not in exclude_list]  # Convert using dict if provided
    return values if values else None  # Return None if list is empty

# Function to fetch issues for multiple values of a filter (like project_id, tracker_id, etc.)
def fetch_issues(filter_params):
    all_issues = []
    issue_ids = set()  # Track unique issue IDs
    ### Project ###
    if filter_params.get('project_id'):
        for project_id in filter_params['project_id']:
            tmp_params = filter_params.copy()
            tmp_params['project_id'] = project_id
            tmp_params['priority_id'] = None
            tmp_params['tracker_id'] = None
            tmp_params['status_id'] = '*'
            ### Assignee ###
            if filter_params['assigned_to_id']:
                if isinstance(filter_params['assigned_to_id'], list):
                    tmp_params['assigned_to_id'] = []
                    for filter_assignee in filter_params['assigned_to_id']:
                        for k, v in redmine_users_dict.items():
                            if re.search(filter_assignee, k):
                                tmp_params['assigned_to_id'].append(v)
                                tmp_issues = redmine.issue.filter(**tmp_params)
                                for issue in tmp_issues:
                                    if issue.id not in issue_ids:
                                        all_issues.append(issue)
                                        issue_ids.add(issue.id)
                                break
                else:
                    tmp_issues = redmine.issue.filter(**tmp_params)
                    for issue in tmp_issues:
                        if issue.id not in issue_ids:
                            all_issues.append(issue)
                            issue_ids.add(issue.id)
            else:
                del tmp_params['assigned_to_id']
                tmp_issues = redmine.issue.filter(**tmp_params)
                for issue in tmp_issues:
                    if issue.id not in issue_ids:
                        all_issues.append(issue)
                        issue_ids.add(issue.id)
    else:
        tmp_params = filter_params.copy()
        tmp_params['priority_id'] = None
        tmp_params['tracker_id'] = None
        tmp_params['status_id'] = '*'
        
        ### Assignee ###
        if filter_params['assigned_to_id']:
            if isinstance(filter_params['assigned_to_id'], list):
                tmp_params['assigned_to_id'] = []
                for filter_assignee in filter_params['assigned_to_id']:
                    for k, v in redmine_users_dict.items():
                        if re.search(filter_assignee, k):
                            tmp_params['assigned_to_id'].append(v)
                            tmp_issues = redmine.issue.filter(**tmp_params)
                            for issue in tmp_issues:
                                if issue.id not in issue_ids:
                                    all_issues.append(issue)
                                    issue_ids.add(issue.id)
                            break
            else:
                tmp_issues = redmine.issue.filter(**tmp_params)
                for issue in tmp_issues:
                    if issue.id not in issue_ids:
                        all_issues.append(issue)
                        issue_ids.add(issue.id)
        else:
            del tmp_params['assigned_to_id']
            tmp_issues = redmine.issue.filter(**tmp_params)
            for issue in tmp_issues:
                if issue.id not in issue_ids:
                    all_issues.append(issue)
                    issue_ids.add(issue.id)
    ### Priority ###
    if filter_params['priority_id'] is not None:
        all_issues = [issue for issue in all_issues if hasattr(issue, 'priority') and issue.priority.id in filter_params['priority_id']]
    
    ### Tracker ###
    if filter_params['tracker_id'] is not None:
        all_issues = [issue for issue in all_issues if hasattr(issue, 'tracker') and issue.tracker.id in filter_params['tracker_id']]
    
    ### Status : Note, status = None -> closed, aborted tickets will not count ###
    ###                       = * -> count all
    if filter_params['status_id']:
        if filter_params['status_id'] is not None:
            all_issues = [issue for issue in all_issues if hasattr(issue, 'status') and issue.status.id in filter_params['status_id']]
    
    ### Subject ###
    all_issues = [issue for issue in all_issues if matches_subject_pattern(issue, filter_params['subject_pattern'])]
    # the list API already returns complete issues: seed the cache so summarize_ticket does not request them again
    for _i in all_issues:
        issue_cache.setdefault((_i.id, None), _i)
    return all_issues

# Function to get VMS status of a CT/UT pattern
def get_vms_status(html_url,pattern):
    # Fetch the webpage content
    if html_url:
        print(html_url)
        response = requests.get(html_url,verify=False)
        soup = BeautifulSoup(response.text, "html.parser")

        # Find the first table
        table = soup.find("table")  # Adjust selector if needed
        if not table:
            return None

        # Extract table headers
        headers = [th.text.strip() for th in table.find_all("th")]

        # Extract table rows
        rows = []
        for tr in table.find_all("tr")[1:]:  # Skip header row
            cells = [td.text.strip() for td in tr.find_all("td")]
            rows.append(cells)
        # Convert to DataFrame
        vms_df = pd.DataFrame(rows, columns=headers)
        final_status = 0
        for pat in pattern.split('\n'):
            pat = pat.strip()
            if pat:
                matching_cols = [col for col in vms_df.columns if re.match(r"Test\s*Name", col)]
                if matching_cols:
                   status = vms_df.loc[vms_df[matching_cols[0]] == pat, "Status"].values
                   if status.size > 0:
                       if status[0] == 'passed':
                           final_status += 0
                       else:
                           final_status += 1
                       print(f'--> VMS status: [{status[0]}] - {pat}')
                   else:
                       final_status += 1
                else:
                   return None
            else:
                final_status += 1
        if final_status:
            return 'NY'
        else:
            return 'Done'
#-----------------------------------------------------------------------------------------------------#
# Define the base URL for your Redmine instance
current_time = datetime.now().strftime('%A, %Y-%m-%d %H:%M:%S')
args = parse_arguments()

### --data_dir: everything the script writes (Summary.html, output/, state + master data .json, fixed pages) goes to this folder ###
CODE_DIR = os.path.dirname(os.path.abspath(__file__))     # scripts, templates/, Configuration.xlsx, credentials stay here
ORIG_DIR = os.getcwd()
if args.data_dir:
    for _opt in ('excel_config', 'excel_output_status_file', 'jira_cred_file', 'ds3_cred_file', 'master_mod_list_url', 'clock_spec'):
        _val = getattr(args, _opt)
        if _val and not re.match(r'^[a-z]+://', _val) and os.path.exists(_val):
            setattr(args, _opt, os.path.abspath(_val))          # keep pointing at the file next to the script
    os.makedirs(args.data_dir, exist_ok=True)
    os.chdir(args.data_dir)
    if os.path.exists(os.path.join(CODE_DIR, 'Chip_Explorer.html')):      # the Chip Explorer is a self-contained page: copied as it is (no dashboard theme)
        shutil.copyfile(os.path.join(CODE_DIR, 'Chip_Explorer.html'), 'Chip_Explorer.html')
    for _page in ('My_Task.html', 'Release_Plan.html', 'Overview.html', 'My_Work.html'):     # fixed pages are served from the data folder
        _src = os.path.join(CODE_DIR, _page)
        if os.path.exists(_src):
            with open(_src, encoding='utf-8') as _fh:               # the fixed pages get the dashboard theme added (the files next to the script stay as they are)
                _txt = _fh.read()
            with open(_page, 'w', encoding='utf-8') as _fh:
                _fh.write(with_theme(_txt))
    print(f'### Data folder: {os.getcwd()} ###')
base_redmine_url = args.base_redmine_url
tickets = args.tickets
config_file = args.excel_config
config_sheet = args.sheet
status_file = args.excel_output_status_file
status_sheet = args.status_sheet
get_related_tickets_en = args.get_related_tickets
fetch_workers = max(1, args.workers)
embed_details = args.embed_details.lower() in ('yes', 'y', 'true', '1')
jira_url = args.jira_url.rstrip('/')
args.jira_token = args.jira_token or os.environ.get('JIRA_TOKEN', '')   # keep the token out of files: setenv JIRA_TOKEN ...

from jira_client import parse_jira_creds
try:
    jira_creds = parse_jira_creds(args.jira_cred, args.jira_cred_file)       # per-site logins: {site: {user, password} | {token}}
except Exception as e:
    print(f'--> ERROR: {e}')
    sys.exit(1)

def jira_login(site):
    """(JiraClient keyword arguments, how) to log in to this Jira site: its --jira_cred first, else the general options."""
    c = jira_creds.get(site.rstrip('/').lower())
    if c and c.get('token'):
        return {'token': c['token']}, 'token (--jira_cred)'
    if c:
        return {'user': c['user'], 'password': c['password']}, f'user {c["user"]} + password (--jira_cred)'
    if args.jira_token:
        return {'token': args.jira_token, 'user': args.jira_user}, 'token'
    u = args.jira_user or args.username
    return {'user': u, 'password': args.jira_password or args.password}, f'user {u} + password'

def jira_print_info():
    """--jira_info yes: write what this Jira login can use in a filter (fields, projects, issue types, statuses, priorities)
    to jira_info.txt, then stop (no Redmine work, nothing is changed anywhere)."""
    from jira_client import JiraClient
    c = JiraClient(jira_url, **jira_login(jira_url)[0])
    try:
        me = c.myself()
    except Exception as e:
        print(f'--> WARNING: Jira did not accept the login: {e}')
        sys.exit(1)
    lines = [f'Jira {jira_url}, logged in as {me.get("displayName") or me.get("name")}', '',
             'FIELDS: write the name in quotes in a JQL, e.g.  "Device Version" ~ "WS2"   (custom = added by your Jira admins)']
    try:
        for fld in sorted(c._req('GET', '/rest/api/2/field'), key=lambda x: (x.get('name') or '').lower()):
            lines.append('  %-40s | id %-18s | JQL name: %-30s | %s | %s' % (
                fld.get('name', ''), fld.get('id', ''), ', '.join(fld.get('clauseNames') or []),
                'custom' if fld.get('custom') else 'system', 'searchable' if fld.get('searchable') else 'not searchable'))
    except Exception as e:
        lines.append(f'  (could not read the fields: {e})')
    for title, path, fmt in (
            ('PROJECTS visible to this login (ProjectName column / project = KEY)', '/rest/api/2/project', lambda p: '%s - %s' % (p.get('key', ''), p.get('name', ''))),
            ('ISSUE TYPES (Tracker column)', '/rest/api/2/issuetype', lambda p: p.get('name', '')),
            ('STATUSES (Status column)', '/rest/api/2/status', lambda p: p.get('name', '')),
            ('PRIORITIES (Priority column)', '/rest/api/2/priority', lambda p: p.get('name', ''))):
        lines += ['', title + ':']
        try:
            lines += ['  ' + t for t in sorted({fmt(p) for p in c._req('GET', path)})]
        except Exception as e:
            lines.append(f'  (could not read: {e})')
    with open('jira_info.txt', 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print(f'### Jira info written to jira_info.txt ({len(lines)} lines) ###')
    sys.exit(0)

if args.jira_info.strip().lower() in ('yes', 'y', 'true', '1'):
    if not jira_url:
        print('--> --jira_info needs --jira_url')
        sys.exit(1)
    jira_print_info()
jira_sheets = [s.strip() for s in args.jira_sum.split(';') if s.strip()] if args.jira_sum else []
review_snapshot = load_review_state(args.username)   # reviews of the user running the script (static fallback when the page has no server)
print(f'### Review marks loaded for {args.username}: {len(review_snapshot)} tickets ###')
manual_class.update(load_manual_class())
print(f'### Manual classifications loaded: {len(manual_class)} tickets ###')
username = args.username
password = args.password
outdir = 'output'
### Formatting ###
link_color = '104CEC' # blue
header_color = '9A3CB4' #violet
table_header_bg = '00857D'
white = 'F8F9F9' #white
black = '000000'
red   = 'F33E2B'
green = '39C481'
orange = 'F1A304'
violet = '9A3CB4' #violet
light_green = 'C6EE6D'
score_max_color = '39C481'
score_med_color = 'C6EE6D'
score_min_color = 'F33E2B'
general_info_bg = '00857D'

### The new pages are built in a STAGING folder; the live folder (outdir) keeps serving the users and is replaced in one step at the end ###
STAGE = f'{outdir}.new.{os.getpid()}'                   # one staging folder per run: two runs at the same time do not delete each other's pages
for _old in glob.glob(outdir + '.new*'):               # left over by runs that stopped (only old ones: another run may still be building)
    try:
        if os.path.isdir(_old) and time.time() - os.path.getmtime(_old) > 6 * 3600:
            shutil.rmtree(_old, ignore_errors=True)
    except OSError:
        pass
os.makedirs(STAGE, exist_ok=True)
os.makedirs(outdir, exist_ok=True)                      # first run only: nothing to keep serving yet

def publish_output():
    """Replace the live output folder by the staging folder (two renames: the pages are missing for a few milliseconds at most),
    then delete the old pages. The users keep working with the old pages during the whole run."""
    # The live folder is NEVER renamed or removed (a rename shows "not found" on the web server / NFS clients):
    # every new page is moved over the old one with os.replace (atomic per file), so a page always exists.
    os.makedirs(outdir, exist_ok=True)
    new_rel = set()
    for root, _dirs, files in os.walk(STAGE):
        rel_dir = os.path.relpath(root, STAGE)
        dest_dir = outdir if rel_dir == '.' else os.path.join(outdir, rel_dir)
        os.makedirs(dest_dir, exist_ok=True)
        for fn in files:
            dst = os.path.join(dest_dir, fn)
            try:
                os.replace(os.path.join(root, fn), dst)
            except OSError:        # locked / other file system: copy to a temp name in the target folder, then replace
                tmp = dst + '.tmp%d' % os.getpid()
                shutil.copyfile(os.path.join(root, fn), tmp)
                os.replace(tmp, dst)
            new_rel.add(os.path.normpath(os.path.join(rel_dir, fn)))
    # pages of tickets/sheets that no longer exist: remove only when old (a partial run must not delete the other pages)
    cutoff = time.time() - 3 * 86400
    for root, _dirs, files in os.walk(outdir):
        for fn in files:
            p = os.path.join(root, fn)
            if os.path.normpath(os.path.relpath(p, outdir)) in new_rel:
                continue
            try:
                if os.path.getmtime(p) < cutoff:
                    os.remove(p)
            except OSError:
                pass
    shutil.rmtree(STAGE, ignore_errors=True)
    print(f'### {outdir}/ updated file by file (the folder was never removed) ###')

### Templates ###
# Specify the template directory
file_loader = FileSystemLoader(os.path.join(CODE_DIR, 'templates'))  # Replace with actual path
env = Environment(loader=file_loader)
# Load the template file
summary_template = env.get_template('summary_ticket_template.html')
detail_template = env.get_template('summary_detailed_template.html')

### Bug Analysis Setup ###
bug_sum = args.bug_sum
bug_only_sheets = [s.strip() for s in bug_sum.split(';') if s.strip()] if bug_sum else []
ip_sheets = [s.strip() for s in args.ip_release_sum.split(';') if s.strip()] if args.ip_release_sum else []
jira_sheets = [s.strip() for s in args.jira_sum.split(';') if s.strip()] if args.jira_sum else []
_jh = args.jira_hier.strip().lower()
# Jira sheets are classified by hierarchy like the IP release sheets (needs the master module list), or stay one entry per query row
jira_hier_sheets = list(jira_sheets) if (_jh == 'yes' or (_jh == 'auto' and args.master_mod_list_url)) else []
bom_sheets = [args.bom_sum.strip()] if args.bom_sum.strip() else []      # --bom_sum sheet: one Summary entry per project, linking to output/BOM_Summary.html
# the sheets that get the dynamic-column page + hierarchy summary share one internal list
class_sheets = [s.strip() for s in args.class_sum.split(';') if s.strip()] if args.class_sum else []      # --sheet_w_classification: classified like bug sheets, labelled "Classified Report"
bug_sheets = bug_only_sheets + [s for s in class_sheets + ip_sheets + jira_hier_sheets if s not in bug_only_sheets]
bug_hier_dict = {}  # {sheet_name: {hierarchy_name: {Total, Open, Close, OverDueDate, html, ...}}}
bug_hier_seen = set()  # (sheet, hierarchy, ticket id) -> avoid double counting tickets reached via several parents
bug_detail_template = None
current_sheet = ''     # sheet of the ticket(s) currently being summarized
redmine_custom_fields_dict = {}
if bug_sheets:
    bug_detail_template = env.get_template('summary_bug_detailed_template.html')
    # --bug_sum sheets are processed like normal sheets, so add them to the sheet list if missing
    sheet_list = [s.strip() for s in config_sheet.split(';') if s.strip()]
    sheet_list += [s for s in bug_sheets if s not in sheet_list and s not in jira_hier_sheets and s not in bom_sheets]   # Jira / BOM sheets are not Redmine sheets
    config_sheet = ';'.join(sheet_list)
    # Custom field mapping (name -> id), used as a fallback to resolve field names by id
    if os.path.exists('redmine_custom_fields_data.json'):
        with open('redmine_custom_fields_data.json', 'r') as json_file:
            redmine_custom_fields_dict = json.load(json_file)
    cf_id_to_name = {v: k.strip() for k, v in redmine_custom_fields_dict.items()}
    # Initially visible custom-field columns: 'default' | 'all' | comma list of field names/ids
    bug_field_tokens = {t.strip().lower() for t in args.bug_fields.split(',') if t.strip()} or {'default'}
    print(f'### Bug Analysis enabled for sheets: {bug_only_sheets}; classified sheets (--sheet_w_classification): {class_sheets}; IP release sheets: {ip_sheets}; Jira hierarchy sheets: {jira_hier_sheets} (fields: {sorted(bug_field_tokens)}) ###')

# master module list: hierarchy of the IP release / Jira tickets, and the IP info offered by the My_Task page of the dashboard
if args.master_mod_list_url:
    load_master_mod_list(args.master_mod_list_url)
    write_master_ip_json(args.master_mod_list_url)
elif ip_sheets or jira_hier_sheets:
    print('--> WARNING: --master_mod_list_url not given: IP release / Jira tickets will be classified as UNKNOWN')

if args.clock_spec:                                  # clock spec workbook for the Clock tab of the Chip Explorer (served as /api/chip/clock)
    _cs = args.clock_spec.strip()
    if re.match(r'https?://', _cs):
        _cs = _normalize_bom_url(_cs)
    _csd = read_bytes(_cs)
    if not _csd or _csd[:2] != b'PK':
        print(f'--> WARNING: --clock_spec {args.clock_spec} could not be read (or is not an xlsx / xlsm file): the Clock tab will not load by itself')
    else:
        try:
            with open('clock_spec.xlsm.tmp', 'wb') as _fh:
                _fh.write(_csd)
            os.replace('clock_spec.xlsm.tmp', 'clock_spec.xlsm')
            print(f'--> clock spec saved as clock_spec.xlsm ({len(_csd) // 1024} KB) for the Chip Explorer')
        except OSError as e:
            print(f'--> WARNING: cannot save clock_spec.xlsm ({e})')

# ---- --bom_sum: BOM chain IP BOM -> hierarchy BOM (soc) -> project BOM (soc) ----
svn_rev_cache = {}

def svn_info(url):
    """(state, last changed revision) of a file or folder in SVN, asked over http(s) with a WebDAV PROPFIND (no svn client needed):
    ('ok', rev) | ('missing', None) | ('error', None). Errors are not cached."""
    url = (url or '').strip()
    if url in svn_rev_cache:
        return svn_rev_cache[url]
    res = ('error', None)
    try:
        requests.packages.urllib3.disable_warnings()
        body = '<?xml version="1.0" encoding="utf-8"?><propfind xmlns="DAV:"><prop><version-name/></prop></propfind>'
        r = requests.request('PROPFIND', url, auth=(username, password), verify=False, timeout=60,
                             headers={'Depth': '0', 'Content-Type': 'text/xml'}, data=body)
        if r.status_code in (200, 207):
            m = re.search(r'version-name[^>]*>\s*(\d+)\s*<', r.text)
            res = ('ok', int(m.group(1))) if m else ('error', None)
        elif r.status_code == 404:
            res = ('missing', None)
    except Exception:
        pass
    if res[0] != 'error':
        svn_rev_cache[url] = res
    return res

BOM_PATH_MAP_FILE = 'bom_path_map.txt'
_path_map = []

def _load_path_map():
    """bom_path_map.txt (data folder, else next to the script): lines 'MASTER_CONF_RTL_IP = http://host/svn/shura_sec/trunk_IP/MASTER_CONF_RTL_IP' (# = comment).
    A BOM path that starts with the left side (a whole folder name or folder path) is read from the right side instead of <root>/<path>."""
    global _path_map
    _path_map = []
    for d in ('', os.path.dirname(os.path.abspath(__file__))):
        f = os.path.join(d, BOM_PATH_MAP_FILE)
        if os.path.isfile(f):
            try:
                with open(f, encoding='utf-8-sig') as fh:
                    for ln in fh:
                        ln = ln.split(' #')[0].strip()
                        if ln and not ln.startswith('#') and '=' in ln:
                            a, b = ln.split('=', 1)
                            a, b = a.strip().strip('/'), b.strip().rstrip('/')
                            if a and b:
                                _path_map.append((a.lower(), a, b, None))
                print(f'### {len(_path_map)} BOM path mappings read from {f} ###')
            except Exception as e:
                print(f'--> WARNING: cannot read {f}: {e}')
            break
    _path_map.sort(key=lambda t: -len(t[0]))              # the longest prefix wins

def _add_path_map(folders, base, scopes):
    """Mappings of one project (Configuration.xlsx 'SEC SVN'): each folder name -> <base>/<folder>, only for the BOM roots in scopes."""
    for fo in folders:
        for sc in scopes:
            ent = (fo.lower(), fo, base.rstrip('/') + '/' + fo, sc)
            if sc and ent not in _path_map:
                _path_map.append(ent)
    _path_map.sort(key=lambda t: -len(t[0]))

def bom_file_url(root, pth):    # mappings with a scope apply only to BOMs of that root
    """SVN URL of a file listed in a BOM: a bom_path_map.txt mapping when the path starts with a mapped folder, else <root>/<path>."""
    if re.match(r'^https?://', pth, re.I):                  # the BOM lists the full SVN address: used as it is
        return pth.rstrip('/')
    pl = pth.lower()
    for lo, a, b, sc in _path_map:
        if (sc is None or sc == root) and (pl == lo or pl.startswith(lo + '/')):
            return b + pth[len(a):]
    return root + '/' + pth

def svn_gone_info(url, rev):
    """A file listed with '-r <rev>' that is not in HEAD (svn mv / svn delete later): did it exist AT that revision, and where is it now?
    Asks the peg-revision URL <repo>/!svn/bc/<rev>/<path> (WebDAV, no svn client), then looks for the file NAME (svn_find_file).
    Returns {'at_rev': True | False | None (not known), 'now': new URL or ''}."""
    out = {'at_rev': None, 'now': ''}
    m = re.match(r'^(https?://[^/]+/svn/[^/]+)/(.+)$', (url or '').strip())
    if not m or not rev:
        return out
    try:
        r = requests.request('PROPFIND', f'{m.group(1)}/!svn/bc/{int(rev)}/{m.group(2)}', auth=(username, password), verify=False, timeout=60,
                             headers={'Depth': '0', 'Content-Type': 'text/xml'},
                             data='<?xml version="1.0" encoding="utf-8"?><propfind xmlns="DAV:"><prop><version-name/></prop></propfind>')
        out['at_rev'] = True if r.status_code in (200, 207) else False if r.status_code == 404 else None
    except Exception:
        pass
    try:
        now = svn_find_file(url, url.rstrip('/').rsplit('/', 1)[-1])
        out['now'] = now if now and now != url else ''
    except Exception:
        pass
    return out

def _rev_of(tok):
    """'123' / 'r123' / '-r123' -> 123; HEAD / empty -> None (None = the newest revision)."""
    t = re.sub(r'^-?r', '', str(tok or '').strip(), flags=re.I)
    return int(t) if t.isdigit() else None

def parse_ip_bom(text):
    """Entries of an IP BOM (.csh): [(path, revision | None=HEAD)]. Lines like 'VNET/MASTER_RTL_IP/x.v -r 40027'; '#...' lines are section titles.
    It is a csh file, so csh code is valid and is not a file entry: `set a = b` / `set a=b` / `setenv A b` define a variable that later lines may use
    ($a or ${a}); other csh commands (echo, if / else / endif, foreach / end, source, cd, unset ...) are ignored. A path with a variable that was
    never defined cannot be checked: it is left out (it is neither a file nor a failure)."""
    out = []
    env = {}
    for raw in (text or '').splitlines():
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        m = re.match(r'^(?:set|setenv)\s+([A-Za-z_]\w*)\s*(?:=\s*|\s+)?(.*)$', line)
        if m:                                                   # set a = b  /  set a=b  /  setenv A b
            env[m.group(1)] = m.group(2).strip().strip('()').strip().strip('"\'')
            continue
        if re.match(r'^(?:(?:unset|unsetenv|echo|source|if|else|endif|then|foreach|end|exit|cd|alias|onintr|goto|switch|case|endsw|breaksw)\b|@)', line):
            continue
        line = re.sub(r'\$\{?([A-Za-z_]\w*)\}?', lambda mm: env.get(mm.group(1), mm.group(0)), line)      # use the variables defined above
        m = re.match(r'^(\S+)(?:\s+-r\s*(\S+))?', line)
        if '$' in m.group(1):
            continue
        out.append((m.group(1).lstrip('/'), _rev_of(m.group(2))))
    return out

BOM_LIST_HEADER = '!Section1 List_of_BoMs'              # Top / subsys BoM (.bom): Section 1 = other BoMs: <name> <rev> <type>
BOM_DIRECT_HEADER = '!Section2 List_of_Direct_paths'    # Section 2 = files used directly: <path> -r <rev>
BOM_TYPES = ('SOC_BOM', 'IP_BOM', 'SOC_IP_BOM')         # SOC_BOM = .bom in trunk/VNET/SOC_BOM (top/subsys); IP_BOM = .csh in trunk_IP/VNET/IP_BOM (IP); SOC_IP_BOM = .csh in trunk/VNET/SOC_BOM (IP kept with the SoC BoMs)

def parse_list_bom(text, full=False):
    """Lines of a top / subsys BoM (.bom: hierarchy BOM, project BOM). Sections: '!Section1 List_of_BoMs' lines are '<name> <rev|HEAD> <SOC_BOM|IP_BOM|SOC_IP_BOM>',
    '!Section2 List_of_Direct_paths' lines are '<path> -r <rev>'. -> [{'name', 'rev' (None=HEAD), 'type', 'extra' (other text after the revision: the old format had the hierarchy here),
    'sec' (1, 2, or 0 = line above any section header)}]. Section 2 lines (files) are only returned with full=True; '!' header lines and '#' comments are never entries."""
    out, sec = [], 0
    for raw in (text or '').splitlines():
        line = raw.lstrip('﻿').split('#')[0].strip()
        if not line:
            continue
        if line.startswith('!'):
            m = re.match(r'!\s*section\s*(\d+)', line.lower())
            sec = int(m.group(1)) if m else -1
            continue
        t = line.split()
        i = 2 if (len(t) > 2 and t[1].lower() == '-r') else 1
        rest = t[i + 1:]
        typ = rest[0].upper() if rest and rest[0].upper() in BOM_TYPES else ''
        ent = {'name': t[0], 'rev': _rev_of(t[i]) if len(t) > i else None, 'type': typ, 'extra': ' '.join(rest[1:] if typ else rest), 'sec': max(sec, 0) if sec != -1 else 0}
        if sec == 2:
            if full:
                out.append(ent)
            continue
        out.append(ent)
    return out

def list_bom_problem(text):
    """'' when the layout of a top / subsys BoM is right, else what is wrong. Every line must be under a section header: the first line must be '!Section1 List_of_BoMs'
    (or '!Section2 List_of_Direct_paths'); only these two sections exist. Spaces / underscores and case in the title are ignored."""
    seen = False
    for raw in (text or '').splitlines():
        line = raw.lstrip('﻿').split('#')[0].strip()
        if not line:
            continue
        if not line.startswith('!'):
            if not seen:
                return 'a line is above any section header (first line must be "%s"): %s' % (BOM_LIST_HEADER, line[:40])
            continue
        seen = True
        m = re.match(r'!\s*section\s*(\d+)\s*(.*)$', line, re.I)
        title = re.sub(r'[\s_]', '', m.group(2)).lower() if m else ''
        if not m or (m.group(1), title) not in (('1', 'listofboms'), ('2', 'listofdirectpaths')):
            return 'unknown section header "%s" (use "%s" and "%s")' % (line[:40], BOM_LIST_HEADER, BOM_DIRECT_HEADER)
    return ''

def list_bom_header_ok(text):
    return not list_bom_problem(text)

def _mod_field(mod, word):
    """Value of the master list column of a module whose title contains `word` (e.g. 'receptionist', 'function leader'); '' when there is none."""
    for k, v in (mod_info.get(mod) or {}).items():
        if word in _hdr_key(k) and str(v).strip() not in ('', '-'):
            return str(v).strip()
    return ''

def _is_wrapper(mod):
    """Master list column 'Module Category' starting with 'wrapper' (Wrapper, Wrapper_xx ...): wrappers have no BOM and are left out of the BOM page."""
    for k, v in (mod_info.get(mod) or {}).items():
        if _hdr_key(k).startswith('module category') and _hdr_key(v).startswith('wrapper'):
            return True
    return False

def _module_trunk_is_ip(mod):
    """Master list column 'trunk or trunk_IP': trunk_IP -> the IP BOM lives in the IP SVN, else in the SOC SVN."""
    for k, v in (mod_info.get(mod) or {}).items():
        if _hdr_key(k).replace(' ', '') == 'trunkortrunk_ip':
            return 'ip' in _hdr_key(v)
    return False

def _bom_class(s):
    s = str(s)
    if s.startswith('OK') or s.startswith('RELEASED'):
        return 'ok'
    if s.startswith(('MISSING', 'NO ', 'OLDER', 'STALE', 'EXTRA', 'MISMATCH', 'WRONG', 'NOT ')) or s[:1].isdigit():
        return 'bad'
    return 'warn'

LIVE_FILE = 'live_overrides.json'      # data folder, written by the dashboard server after a commit: {"bom": {url: {rev, at, by, ips}}}; this run reads SVN afresh, so older entries are dropped

def _live_prune():
    try:
        with open(LIVE_FILE) as fh:
            lv = json.load(fh)
        cut = time.time() - 5            # entries made while this run is reading are kept
        lv['bom'] = {u: e for u, e in (lv.get('bom') or {}).items() if float(e.get('ts', 0)) > cut}
        lv['tickets'] = {u: e for u, e in (lv.get('tickets') or {}).items() if float(e.get('ts', 0)) > cut}
        with open(LIVE_FILE + '.tmp', 'w') as fh:
            json.dump(lv, fh)
        os.replace(LIVE_FILE + '.tmp', LIVE_FILE)
    except Exception:
        pass

def bom_sum_run(sheet):
    _load_path_map()
    if sheet == (bom_sheets[0] if bom_sheets else sheet):
        _live_prune()
    try:
        df = pd.read_excel(config_file, sheet_name=sheet.strip(), dtype=str)
    except Exception as e:
        print(f'--> ERROR: cannot read sheet "{sheet}" of {config_file}: {e}')
        return False
    keys = {_hdr_key(c): c for c in df.columns}

    def pick(row, *names):
        for n in names:
            c = keys.get(n)
            if c is not None and not pd.isna(row[c]) and str(row[c]).strip():
                return str(row[c]).strip()
        return ''
    def repo_root(folder):
        """Root that the file paths inside a BOM ('VNET/...') are relative to: the folder URL cut before '/VNET/', else after trunk_IP / trunk."""
        m = re.match(r'^(.*?)/VNET(?:/|$)', folder) or re.match(r'^(.*?/trunk(?:_IP)?)(?:/|$)', folder)
        return m.group(1) if m else folder
    projects = []
    for _, row in df.iterrows():
        ipf, socf = pick(row, 'ip svn').rstrip('/'), pick(row, 'soc svn').rstrip('/')
        if ipf or socf:
            projects.append({'name': pick(row, 'name', 'project') or socf.rsplit('/', 1)[-1], 'ip': ipf, 'soc': socf,
                             'ipr': (pick(row, 'ip svn root').rstrip('/') or repo_root(ipf)) if ipf else '',
                             'socr': (pick(row, 'soc svn root').rstrip('/') or repo_root(socf)) if socf else '',
                             'pbom': pick(row, 'project bom', 'project bom file'),
                             # DFT Ticket = the Redmine ticket of the DFT spec summary of THIS project (its IPs only); several rows may name the same ticket (one table with a Project column)
                             'dft_ticket': re.sub(r'^#', '', pick(row, 'dft ticket', 'dftspec ticket', 'dft spec ticket', 'dft_ticket', 'dftspec_ticket', 'dft summary ticket')),
                             # DFT Sum = yes / no / auto for THIS project (empty = --dft_sum): no = no DFT spec at all for it (page, Summary line, ticket)
                             'dft_sum': pick(row, 'dft sum', 'dft_sum', 'dftspec sum', 'dft spec sum').lower()})
            if projects[-1]['dft_ticket'] and not projects[-1]['dft_ticket'].isdigit():
                print(f'--> WARNING: --bom_sum sheet {sheet}: DFT Ticket "{projects[-1]["dft_ticket"]}" of {projects[-1]["name"]} is not a ticket number: ignored')
                projects[-1]['dft_ticket'] = ''
            # SEC SVN = repository folder of the secured IP files, e.g. http://host/svn/shura_sec/trunk_IP (or the folder itself, ending with its name);
            # SEC Folders = the folder names of the BOM paths kept there (comma separated, default MASTER_CONF_RTL_IP)
            sec = pick(row, 'sec svn', 'sec_svn').rstrip('/')
            if sec:
                fos = [x.strip().strip('/') for x in re.split(r'[,;]', pick(row, 'sec folders', 'sec_folders') or 'MASTER_CONF_RTL_IP') if x.strip()]
                last = sec.rsplit('/', 1)[-1].lower()
                if last in [x.lower() for x in fos]:
                    sec = sec.rsplit('/', 1)[0]
                    fos = [x for x in fos if x.lower() == last]
                _add_path_map(fos, sec, [r for r in (projects[-1]['ipr'], projects[-1]['socr']) if r])
                print(f'### BOM summary {projects[-1]["name"]}: SEC SVN {sec} for the folders {", ".join(fos)} ###')
    if not projects:
        print(f'--> ERROR: sheet "{sheet}" has no row with an "IP SVN" or "SOC SVN" value (columns found: {list(df.columns)})')
        return False
    if not mod_hier:
        print('--> ERROR: --bom_sum needs the master module list (--master_mod_list_url) to know which IPs belong to each hierarchy')
        return False
    bom_mods = [m for m in sorted(mod_hier) if not _is_wrapper(m)]
    nwrap = len(mod_hier) - len(bom_mods)
    if nwrap:
        print(f'### BOM summary: {nwrap} wrapper modules (Module Category = wrapper*) left out ###')
    quality = args.bom_quality.strip().lower() in ('yes', 'y', 'true', '1')
    loc_cache = {}

    def locate(base, fname):
        """URL of a BOM file: <folder>/<fname> (IP SVN / SOC SVN of Configuration.xlsx); when it is not there, the file NAME is searched (svn_find_file)."""
        key = (base, fname)
        if key not in loc_cache:
            guess = base + '/' + fname
            url = guess if svn_info(guess)[0] == 'ok' else svn_find_file(guess, fname)
            if url and url != guess:
                print(f'### BOM {fname}: not in {base}, found at {url} ###')
            loc_cache[key] = url
        return loc_cache[key]

    def pmap(fn, items):
        with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
            return list(ex.map(fn, items))

    def resolve(name):
        n = re.sub(r'\.(csh|bom)$', '', name.strip().lower())
        if n in mod_info or n in mod_hier:
            return n
        al = mod_alias.get(n)
        return next(iter(al)) if al and len(al) == 1 else n

    data = []
    for p in projects:
        print(f'### BOM summary {p["name"]}: IP SVN {p["ip"] or "-"} (root {p["ipr"] or "-"}) | SOC SVN {p["soc"] or "-"} (root {p["socr"] or "-"}) ###')
        hiers = {}
        for m in bom_mods:
            hiers.setdefault(mod_hier[m], []).append(m)

        def ip_job(m):
            isip = _module_trunk_is_ip(m)
            folder, root = (p['ip'], p['ipr']) if isip else (p['soc'], p['socr'])
            if not folder:
                return m, root, '', None, None
            url = locate(folder, m + '.csh')
            if not url:
                return m, root, '', None, None
            return m, root, url, svn_info(url)[1], svn_read(url)
        ipb = {}
        for m, root, url, rev, text in pmap(ip_job, bom_mods):
            ipb[m] = {'root': root, 'url': url, 'rev': rev, 'entries': parse_ip_bom(text) if text else [], 'found': bool(url and text is not None)}
        print(f'### BOM summary {p["name"]}: {sum(1 for v in ipb.values() if v["found"])} of {len(ipb)} IPs have an IP BOM ###')
        # quality of every IP BOM: each listed file must exist in SVN, and its listed revision must not be older than its last change
        files = {}
        if quality:
            urls = sorted({bom_file_url(v['root'], pth) for v in ipb.values() if v['found'] for pth, _ in v['entries']})
            print(f'### BOM summary {p["name"]}: checking {len(urls)} files listed in the IP BOMs ###')
            for u, res in zip(urls, pmap(svn_info, urls)):
                files[u] = res
        qrows, qsum = [], {}
        gone = {}
        common = {}
        for m, v in ipb.items():
            if not v['found']:
                continue
            n_ok = n_bad = 0
            for pth, lrev in v['entries']:
                u = bom_file_url(v['root'], pth)
                common.setdefault(u, {}).setdefault('HEAD' if lrev is None else str(lrev), []).append(m)
                if not quality:
                    continue
                st, srev = files.get(u, ('error', None))
                if st == 'missing':
                    stt = 'MISSING in SVN'
                    if lrev is not None:                                # listed with -r N: was it there at N and removed / moved later?
                        if u not in gone:
                            gone[u] = svn_gone_info(u, lrev)
                        g = gone[u]
                        if g['at_rev']:
                            stt = f'MISSING in SVN (exists at listed r{lrev}, removed or moved later' + (f'; now at {g["now"]}' if g['now'] else '') + ')'
                        elif g['now']:
                            stt = f'MISSING in SVN (not at listed r{lrev} either; same name found at {g["now"]})'
                elif st != 'ok':
                    stt = 'UNKNOWN (SVN not readable)'
                elif lrev is None:
                    stt = 'OK (HEAD)'
                elif lrev < srev:
                    stt = f'STALE (listed r{lrev} < SVN r{srev})'
                else:
                    stt = 'OK'
                if stt.startswith('OK'):
                    n_ok += 1
                else:
                    n_bad += 1
                    qrows.append([mod_hier.get(m, ''), m, pth, 'HEAD' if lrev is None else lrev, srev if srev is not None else '-', stt, u])
            qsum[m] = (len(v['entries']), n_bad)
        # the same file listed in several BOMs with different revisions
        mism, mism_mods = [], set()
        for u, revs in sorted(common.items()):
            if len(revs) > 1:
                mism_mods.update(x for ms_ in revs.values() for x in ms_)
                mism.append([u.split('/trunk', 1)[-1] if '/trunk' in u else u,
                             '; '.join(f'{r if r == "HEAD" else "r" + r}: {", ".join(sorted(set(ms))[:6])}{" ..." if len(set(ms)) > 6 else ""}' for r, ms in sorted(revs.items())),
                             'MISMATCH', u, sorted({x for ms_ in revs.values() for x in ms_})])
        # a FOLDER listed in one BOM and a file / sub-folder INSIDE it listed in another (or the same) BOM with another revision (e.g. MASTER_RTL_IP/INTAPABRG -r 123 and
        # MASTER_RTL_IP/INTAPABRG/file1 -r 125): the folder is checked out at one revision and the inner path at another, so the content is not consistent
        nc = {}
        for u, revs in common.items():
            for r_, ms_ in revs.items():
                nc.setdefault(u.rstrip('/'), {}).setdefault(r_, []).extend(ms_)
        nested = {}
        for u in nc:
            parts = u.split('/')
            for k in range(len(parts) - 1, 3, -1):                  # every ancestor path (keep scheme://host/<something>)
                anc = '/'.join(parts[:k])
                if anc in nc and any(ra != rd for ra in nc[anc] for rd in nc[u]):
                    nested.setdefault(anc, []).append(u)

        def rev_lab(revs):
            return '; '.join(f'{r if r == "HEAD" else "r" + r}: {", ".join(sorted(set(ms))[:6])}{" ..." if len(set(ms)) > 6 else ""}' for r, ms in sorted(revs.items()))
        for anc, ds in sorted(nested.items()):
            ds = sorted(ds)
            det = 'folder ' + rev_lab(nc[anc]) + ' | inside it: ' + ' | '.join(f'{u[len(anc) + 1:]} {rev_lab(nc[u])}' for u in ds[:5]) + (f' | ... +{len(ds) - 5} more' if len(ds) > 5 else '')
            mods = sorted({x for revs in [nc[anc]] + [nc[u] for u in ds] for ms_ in revs.values() for x in ms_})
            mism_mods.update(mods)
            mism.append([anc.split('/trunk', 1)[-1] if '/trunk' in anc else anc, det, 'MISMATCH (folder / path inside it)', anc, mods])
        # hierarchy BOMs
        hrows, irows, hres, ipdet, hents, hprobs, hdirect = [], [], {}, [], {}, {}, {}
        hxl = {}                         # hierarchy -> IPs listed in its hier BOM because a release checklist names the hierarchy (not in the master list)
        for h, ms in sorted(hiers.items()):
            fname = h.lower() + '.bom'
            url = locate(p['soc'], fname) if p['soc'] else ''
            text = svn_read(url) if url else None
            hrev = svn_info(url)[1] if url else None
            ents = {}
            for e in parse_list_bom(text):
                if not _is_wrapper(resolve(e['name'])):
                    ents.setdefault(resolve(e['name']), e)
            hres[h] = {'url': url, 'rev': hrev, 'found': text is not None}
            hents[h] = {n: {'rev': e['rev'], 'extra': e['extra'], 'type': e['type']} for n, e in ents.items()}
            hdirect[h] = [(e['name'], e['rev']) for e in parse_list_bom(text, full=True) if e['sec'] == 2]      # Section 2 (direct paths) of this hier BOM: kept as it is in the recommended BOM
            n_no_ip = n_missing = n_old = 0
            for m in ms:
                v = ipb.get(m, {})
                e = ents.get(m)
                if not v.get('found'):
                    ip_st, n_no_ip = 'NO IP BOM released', n_no_ip + 1
                else:
                    ip_st = 'RELEASED'
                if text is None:
                    in_st = 'NO HIER BOM'
                elif e is None:
                    in_st = 'MISSING in hier BOM'
                elif not v.get('found'):
                    in_st = 'OK (listed, but no IP BOM found)'
                elif e['rev'] is None:
                    in_st = 'OK (HEAD)'
                elif v.get('rev') is not None and e['rev'] < v['rev']:
                    in_st = f'OLDER (hier BOM r{e["rev"]} < IP BOM r{v["rev"]})'
                else:
                    in_st = 'OK'
                if in_st.startswith('MISSING'):
                    n_missing += 1
                elif in_st.startswith('OLDER'):
                    n_old += 1
                q = qsum.get(m)
                ipdet.append({'m': m, 'hier': h, 'isip': _module_trunk_is_ip(m), 'url': v.get('url') or '', 'rev': v.get('rev'), 'found': bool(v.get('found')), 'root': v.get('root') or '',
                              'dft': [(pth_, r_) for pth_, r_ in (v.get('entries') or []) if 'dftspec' in pth_.lower()],      # the DFT spec file(s) of the IP BOM: listed path + revision
                              'ip_st': ip_st, 'in_st': in_st, 'listed': e is not None, 'rev_in': e['rev'] if e else None, 'hurl': url, 'hrev': hrev,
                              'nfiles': q[0] if q else 0, 'nbad': q[1] if q else 0})
                irows.append([h, m, 'IP SVN' if _module_trunk_is_ip(m) else 'SOC SVN', ip_st, v.get('rev') if v.get('rev') is not None else '-',
                              ('r' + str(e['rev']) if e and e['rev'] is not None else ('HEAD' if e else '-')), in_st,
                              ('-' if q is None else (f'OK ({q[0]} files)' if not q[1] and quality else (f'{q[1]} of {q[0]} files with a problem' if quality else f'{q[0]} files (not checked)')))])
            allowed_h = chk_pairs().get(hier_nkey(h), set())       # IPs of release tickets whose checklist names this hierarchy: allowed in its hier BOM (the master list should get them: shown as information)
            hxl[h] = [n for n, e in ents.items() if n not in ms and n.lower() in allowed_h and e['type'] != 'SOC_BOM']
            extra = [n for n, e in ents.items() if n not in ms and n.lower() not in allowed_h and e['type'] != 'SOC_BOM']      # a SOC_BOM entry is another top/subsys BoM (.bom): allowed in a hier BOM
            wrong = [n for n, e in ents.items() if n in ms and e['extra'] and e['extra'].split()[0].lower() != h.lower()]
            fmt_msg = list_bom_problem(text) if text is not None else ''                                         # every line under "!Section1 List_of_BoMs" / "!Section2 List_of_Direct_paths"
            fmt_bad = bool(fmt_msg)
            badtype = [n for n, e in ents.items() if n in ms and e['type'] and e['type'] != ('IP_BOM' if _module_trunk_is_ip(n) else 'SOC_IP_BOM')]      # an IP (.csh): IP SVN = IP_BOM, SOC SVN = SOC_IP_BOM
            notype = [n for n, e in ents.items() if n in ms and not e['type']] if (text is not None and not fmt_bad) else []
            st = ('NO HIER BOM file found' if text is None else
                  ('OK' if not (n_missing or n_old or extra or wrong or fmt_bad or badtype or notype) else
                   'MISSING IPs' if n_missing else 'OLDER IP revisions' if n_old else 'EXTRA / WRONG entries'))
            hp = []                              # ALL the problems of this hierarchy BOM: (short tag, full text)
            if text is None:
                hp.append(('No hier BOM file', 'NO HIER BOM file found'))
            else:
                if n_missing:
                    hp.append(('Missing IPs', f'{n_missing} IPs of the hierarchy are not listed in the hier BOM'))
                if n_old:
                    hp.append(('Older IP revisions', f'{n_old} IPs are listed with a revision older than their IP BOM'))
                if extra:
                    hp.append(('Extra entries', f'{len(extra)} entries are not IPs of this hierarchy: ' + ', '.join(extra[:8])))
                if wrong:
                    hp.append(('Wrong hierarchy', f'{len(wrong)} entries name another hierarchy: ' + ', '.join(wrong[:8])))
                if fmt_bad:
                    hp.append(('Wrong format', f'Hier BOM layout: {fmt_msg}'))
                if badtype:
                    hp.append(('Wrong BOM type', f'{len(badtype)} IPs have the wrong 3rd column (an IP in the IP SVN is IP_BOM, an IP kept with the SoC BoMs is SOC_IP_BOM): ' + ', '.join(badtype[:8])))
                if notype:
                    hp.append(('No BOM type', f'{len(notype)} entries have no type (SOC_BOM / IP_BOM / SOC_IP_BOM) in the 3rd column: ' + ', '.join(notype[:8])))
            hprobs[h] = hp
            hrows.append([h, fname, url or '-', hrev if hrev is not None else '-', len(ms), len(ms) - n_no_ip, n_no_ip, n_missing, n_old,
                          ', '.join(extra[:8]) + (' ...' if len(extra) > 8 else ''), st, 'x'])
        # project BOM
        prows = []
        pname = p['pbom'] or (p['name'].lower() + '.bom')
        purl = locate(p['soc'], pname) if p['soc'] else ''
        ptext = svn_read(purl) if purl else None
        pents = {}
        for e in parse_list_bom(ptext):
            pents.setdefault(re.sub(r'\.bom$', '', e['name'].lower()), e)
        if ptext is None:
            prows.append(['-', pname, '-', '-', 'NO PROJECT BOM file found'])
        elif list_bom_problem(ptext):
            prows.append(['-', pname, '-', '-', f'WRONG FORMAT: {list_bom_problem(ptext)}'])
        for h, ms in sorted(hiers.items()):
            e, r = pents.get(h.lower()), hres.get(h, {})
            if ptext is None:
                continue
            if e is None:
                st = 'MISSING in project BOM'
            elif not r.get('found'):
                st = 'NO HIER BOM file found'
            elif e['rev'] is None:
                st = 'OK (HEAD)'
            elif r['rev'] is not None and e['rev'] < r['rev']:
                st = f'OLDER (project BOM r{e["rev"]} < hier BOM r{r["rev"]})'
            else:
                st = 'OK'
            prows.append([h, h.lower() + '.bom', 'r' + str(e['rev']) if e and e['rev'] is not None else ('HEAD' if e else '-'),
                          r.get('rev') if r.get('rev') is not None else '-', st])
        for n, e in pents.items():
            if n not in {h.lower() for h in hiers}:
                prows.append([n.upper(), n + '.bom', 'r' + str(e['rev']) if e['rev'] is not None else 'HEAD', '-', 'EXTRA (no IP of this hierarchy in the master list)'])
        for r in hrows:           # the last column of a hierarchy row: how the hierarchy is listed in the project BOM
            e = pents.get(r[0].lower())
            r[-1] = next((x[4] for x in prows if x[0] == r[0]), '-') if ptext is not None else '-'
        data.append({'p': p, 'purl': purl, 'prows': prows, 'hrows': hrows, 'irows': irows, 'qrows': qrows, 'mism': mism, 'quality': quality,
                     'ipdet': ipdet, 'pstat': {r[0]: r[4] for r in prows}, 'mism_mods': mism_mods, 'hprobs': hprobs,
                     'hents': hents, 'hdirect': hdirect, 'hxl': hxl, 'pents': {n: {'rev': e['rev'], 'name': e['name'], 'type': e['type']} for n, e in pents.items()}, 'pname': pname,
                     'prev': (svn_info(purl)[1] if purl else None),
                     'hurls': {h: r.get('url', '') for h, r in hres.items()}, 'hrevs': {h: r.get('rev') for h, r in hres.items()}})

    BOM_DATA.extend(data)
    return True

BOM_DATA = []            # result of bom_sum_run: one dict per project (the page and the Summary entries are made from it)
BOM_PAGE = 'BOM_Summary.html'      # written to output/, linked from the Summary

def bom_problems(d, x):
    """What is wrong with one IP of a project: [] = everything fine."""
    probs = []
    if not x['found']:
        probs.append('NO IP BOM released')
    if not x['in_st'].startswith('OK'):
        probs.append(x['in_st'])
    if x['nbad']:
        probs.append(f'{x["nbad"]} of {x["nfiles"]} BOM files with a problem')
    if x['m'] in d['mism_mods']:
        probs.append('MISMATCH: a file or folder shared with other BOMs (or a folder and a path inside it) is listed with different revisions')
    if x.get('relerr'):
        probs.append(x['relerr'])
    return probs

BOM_CATS = [('OK', '#10b981'), ('No IP BOM', '#f43f5e'), ('Not in hier BOM', '#f59e0b'), ('Older than IP BOM', '#fb923c'),
            ('File problems', '#7c3aed'), ('Revision mismatch', '#38bdf8'), ('No release ticket', '#ec4899')]       # status classes of the BOM charts (same palette as the Overview page)

# ---- IP BOM revision <-> IP release ticket ----
# An IP release ticket (--ip_release_sum sheets) lists in its description table: "BOM File Name" (one or several .csh), "BOM File version" (a repository revision such as
# r41759, shared by the files of the ticket) and "BOM File Path" (links). A ticket is OFFICIAL when its status is Closed or Approved&Closed. An IP BOM whose last-changed
# revision in SVN is higher than the newest official ticket that lists it has no release ticket for that revision: error.
OFFICIAL_STATUS = ('closed', 'approved&closed')
REJECTED_STATUS = ('aborted', 'stopped', 'rejected', 'cancelled', 'canceled')      # the 1st hier lead refused the release: never official, never "in progress"; recorded as a special case

def row_rejected(r):
    """A ticket row (sheet_rows) whose status is Aborted / Stopped / Rejected / Cancelled."""
    return ''.join(str(r.get('status', '')).split()).lower() in REJECTED_STATUS

def row_nosoc(r):
    """IP release ticket row WITHOUT a SOCTAG (field 'SOCTAG' / 'Trace tag' empty). Rejected tickets are never asked for one."""
    if row_rejected(r):
        return False
    return not any(str(k).strip().lower() in ('soctag', 'trace tag') and soctag_of(v)[0] for k, v in (r.get('tf') or []))

def row_badsoc(r):
    """IP release ticket row whose SOCTAG is filled in but NOT of the format SOCRTL_x.y.z. Rejected tickets are not asked to fix it."""
    if row_rejected(r):
        return False
    return any(str(k).strip().lower() in ('soctag', 'trace tag') and soctag_of(v)[0] and not soctag_of(v)[1] for k, v in (r.get('tf') or []))

def _rel_from_row(tid, r):
    """One IP release ticket (row of sheet_rows) -> {'id', 'files', 'paths', 'rev', 'official', ...}."""
    tf = r.get('tf', []) or []
    kv = {}
    for k, v in tf:
        kv.setdefault(re.sub(r'\s+', ' ', str(k)).strip().lower(), str(v))
    files, paths = set(), {}
    for tok in re.split(r'[\s,;]+', re.sub(r'\(.*?\)', ' ', kv.get('bom file name', ''))):
        tok = tok.strip('"\'|')
        if tok.lower().endswith('.csh'):
            files.add(tok.lower())
    pv = next((v for k, v in kv.items() if 'bom' in k and 'path' in k), '')
    for u in re.findall(r'https?://[^\s|<>"\']+', pv):
        b = u.split('?')[0].rstrip('/').rsplit('/', 1)[-1].lower()
        if b.endswith('.csh'):
            files.add(b)
            paths[b] = _normalize_bom_url(u, b)
    vv = next((v for k, v in kv.items() if 'bom' in k and re.search(r'version|revision|\brev\b|\bver\b', k)), '')      # "BOM File version" or "BOM file revision"
    revs = [int(n) for n in re.findall(r'/revisions/(\d+)', vv)] or [int(n) for n in re.findall(r'\br(\d+)\b', vv, re.I)] or [int(n) for n in re.findall(r'\b(\d{3,})\b', vv)]
    revurl = (re.findall(r'https?://[^\s|<>"\']+/revisions/\d+', vv) or [''])[0]
    flags = []
    for k, v in tf:
        kk = re.sub(r'\s+', ' ', str(k)).strip()
        mv = re.match(r'(?i)\s*(yes|no|none|n/a)\b', str(v))
        if mv and re.search(r'(?i)(updates?|addition/deletion)$', kk):
            flags.append([re.sub(r'(?i)\s+updates?$', '', kk), mv.group(1).upper()])
    ex = ip_rel_extra.get(str(tid), {})
    revs_by = {}                       # table with one row per file (file | revision | path): every file has its own revision
    for fn, (fr, fu) in (ex.get('files') or {}).items():
        files.add(fn)
        if fu:
            paths[fn] = _normalize_bom_url(fu, fn)
        if fr is not None:
            revs_by[fn] = fr
    # the multi-IP format: one row per BOM file; a file is released when the checklist item of its hierarchy is ticked (no checklist: the status of the ticket decides, as before)
    frows, fof = {}, {}
    chk = ex.get('checklist') or []
    done = chk_done(chk)
    for tr in (ex.get('rows') or []):
        b = tr['file'].lower()
        files.add(b)
        if tr['url']:
            paths[b] = _normalize_bom_url(tr['url'], b)
        if tr['rev'] is not None:
            revs_by[b] = tr['rev']
        if chk:
            fof[b] = bool(done.get(hier_nkey(tr['hier']), False))
        frows[b] = {'relnum': tr['rel'][:40], 'designer': tr['designer'][:60], 'flags': [[u, 'YES'] for u in tr['updates']], 'fixed': tr['fixed'][:300], 'open': tr['open'][:300],
                    'ut': tr['ut'][:300], 'hier': tr['hier']}
    revs = revs + list(revs_by.values())
    have = {f[0].lower() for f in flags}
    flags += [f for f in (ex.get('flags') or []) if f[0].lower() not in have]
    for k2, v2 in (ex.get('kv') or {}).items():
        kv.setdefault(k2, v2)
    # Trace tag = the SOC RTL version the IP was released against: a field of the description table ("Trace tag") or the Redmine custom field "Trace tag"
    trace = next((str(v).strip() for k, v in kv.items() if re.search(r'trace\s*_?tag|soc\s*_?tag', k) and str(v).strip() not in ('', '-')), '')
    if not trace:
        reg = ticket_registry.get(str(tid)) or {}
        trace = next((str(reg['cf'].get(i, '')).strip() for i, n in (reg.get('cfn') or {}).items() if re.search(r'(?i)(trace|soc)\s*_?tag', str(n)) and str(reg['cf'].get(i, '')).strip()), '')
    trace, tracebad = soctag_of(trace)[0], not soctag_of(trace)[1]
    chkh = {}           # the hierarchies named by the checklist (impacted by the release) -> has its lead ticked the item (accepted by that hierarchy)
    if chk:
        kn_ = known_hiers()
        for s_, d_ in chk:
            nm_ = hier_of_item(s_, kn_)
            if nm_:
                chkh[nm_] = chkh.get(nm_, False) or bool(d_)
    return {'tracebad': tracebad, 'chkh': chkh, 'id': str(tid), 'url': f'{base_redmine_url}/issues/{tid}', 'files': files, 'paths': paths, 'revs': revs_by, 'fof': fof, 'frows': frows, 'rev': max(revs) if revs else None, 'revurl': revurl, 'trace': trace,
            'status': str(r.get('status', '')), 'official': re.sub(r'\s+', '', str(r.get('status', ''))).lower() in OFFICIAL_STATUS,
            'rejected': re.sub(r'\s+', '', str(r.get('status', ''))).lower() in REJECTED_STATUS,
            'subject': str(r.get('subject', '')), 'relnum': kv.get('ip release number', '').strip()[:40], 'designer': kv.get('ip designer name', '').strip()[:60],
            'flags': flags, 'fixed': kv.get('design bugs fixed', '').strip()[:300], 'open': kv.get('design bugs open', '').strip()[:300],
            'ut': kv.get('ut verification summary', '').strip()[:300], 'summary': ex.get('summary', ''), 'other': ex.get('other', '')}

BOM_DIFF_FILE = 'bom_diff_cache.json'      # data folder: {"<IP BOM url>|<old rev>|<new rev>": comparison}; a pair of revisions never changes, so it is computed once
_diff_cache = {}
_diff_log_fail = [0, 0]                    # [log requests, failed]

def _diff_cache_load():
    global _diff_cache
    try:
        with open(BOM_DIFF_FILE) as fh:
            c = json.load(fh)
        _diff_cache = c if isinstance(c, dict) else {}
    except Exception:
        _diff_cache = {}

def _diff_cache_save():
    try:
        if len(_diff_cache) > 6000:                       # keep the file small: the oldest entries go first
            for k in list(_diff_cache)[:len(_diff_cache) - 6000]:
                del _diff_cache[k]
        with open(BOM_DIFF_FILE + '.tmp', 'w') as fh:
            json.dump(_diff_cache, fh, separators=(',', ':'))
        os.replace(BOM_DIFF_FILE + '.tmp', BOM_DIFF_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {BOM_DIFF_FILE} ({e}): the BOM comparisons are redone in the next run')

def svn_log(url, new, old, limit=3):
    """Commits that changed a file between revision `old` (excluded) and `new` (included), newest first, asked over http(s) with a WebDAV REPORT (log-report):
    [{'rev', 'author', 'date', 'msg'}]; [] when the server does not answer."""
    import html as _html
    _diff_log_fail[0] += 1
    body = ('<?xml version="1.0" encoding="utf-8"?><S:log-report xmlns:S="svn:"><S:start-revision>%d</S:start-revision><S:end-revision>%d</S:end-revision>'
            '<S:limit>%d</S:limit><S:revprop>svn:author</S:revprop><S:revprop>svn:date</S:revprop><S:revprop>svn:log</S:revprop><S:path></S:path></S:log-report>') % (new, old + 1, limit)
    try:
        requests.packages.urllib3.disable_warnings()
        r = requests.request('REPORT', url, auth=(username, password), verify=False, timeout=60, headers={'Content-Type': 'text/xml'}, data=body)
        if r.status_code not in (200, 207):
            _diff_log_fail[1] += 1
            return []
        out = []
        for it in re.findall(r'<S:log-item>(.*?)</S:log-item>', r.text, re.S):
            def g(pat):
                mm = re.search(pat, it, re.S)
                return mm.group(1) if mm else ''
            out.append({'rev': int(g(r'<D:version-name>(\d+)<') or 0), 'author': _html.unescape(g(r'<D:creator-displayname>(.*?)<')), 'date': g(r'<S:date>(.*?)<')[:10],
                        'msg': re.sub(r'\s+', ' ', _html.unescape(g(r'<D:comment>(.*?)</D:comment>'))).strip()[:140]})
        return out
    except Exception:
        _diff_log_fail[1] += 1
        return []

def bom_diff(url, root, r1, r2, with_log):
    """What changed in an IP BOM (.csh) between revision r1 (older) and r2 (newer): files ADDED / REMOVED / listed with another revision (CHANGED, optionally with the
    SVN commits of the file in between). The two versions of the BOM are read with ?p=<revision>. Cached per (url, r1, r2). Returns a dict, or {'err': text}."""
    key = f'{url}|{r1}|{r2}'
    c = _diff_cache.get(key)
    if c and (c.get('log') or not with_log):
        return c
    t1, t2 = svn_read(f'{url}?p={r1}'), svn_read(f'{url}?p={r2}')
    if t1 is None or t2 is None:
        return {'err': 'the IP BOM could not be read at r%s' % (r1 if t1 is None else r2)}
    def entries(t):
        e = {}
        for pth, rv in parse_ip_bom(t):
            e.setdefault(pth, rv)
        return e
    e1, e2 = entries(t1), entries(t2)
    res = {'r1': r1, 'r2': r2, 'added': sorted(p for p in e2 if p not in e1), 'removed': sorted(p for p in e1 if p not in e2),
           'changed': [[p, e1[p], e2[p]] for p in sorted(e2) if p in e1 and e1[p] != e2[p]],
           'n_same': sum(1 for p in e2 if p in e1 and e1[p] == e2[p] and e1[p] is not None), 'n_head': sum(1 for p in e2 if p in e1 and e1[p] is None and e2[p] is None),
           'identical': t1 == t2}
    if with_log and root:
        for ch in res['changed'][:15]:
            if isinstance(ch[1], int) and isinstance(ch[2], int) and ch[2] > ch[1]:
                ch.append(svn_log(bom_file_url(root, ch[0]), ch[2], ch[1]))
        res['log'] = 1
    _diff_cache[key] = res
    return res

def list_diff(url, r1, r2):
    """What changed in a hierarchy BOM (name  revision  [hierarchy] lines) between revision r1 and r2: entries added / removed / listed with another revision. Cached."""
    key = f'{url}|{r1}|{r2}|L'
    if key in _diff_cache:
        return _diff_cache[key]
    t1, t2 = svn_read(f'{url}?p={r1}'), svn_read(f'{url}?p={r2}')
    if t1 is None or t2 is None:
        return {'err': 'the hierarchy BOM could not be read at r%s' % (r1 if t1 is None else r2)}
    def ents(t):
        e = {}
        for it in parse_list_bom(t):
            e.setdefault(re.sub(r'\.(csh|bom)$', '', it['name'].lower()), it['rev'])
        return e
    e1, e2 = ents(t1), ents(t2)
    res = {'added': sorted(n for n in e2 if n not in e1), 'removed': sorted(n for n in e1 if n not in e2),
           'changed': [[n, e1[n], e2[n]] for n in sorted(e2) if n in e1 and e1[n] != e2[n]], 'same': sum(1 for n in e2 if n in e1 and e1[n] == e2[n])}
    _diff_cache[key] = res
    return res

BOM_CHG_FILE = 'bom_changes.json'      # data folder: {"<project>|<ip>": [{to, frm, date, na, nr, nc, added, removed, changed}]}: the change log of every IP BOM

def _bom_changes_update():
    """The CHANGE LOG of the IP BOMs. RELEASED revisions (one per official release ticket of the BOM file) are recorded for good and compared with the previous release:
    files added / removed / listed with another revision, and the SVN commits of those files. The first time an IP is seen, its last 4 releases are recorded (their date is unknown).
    A revision that no official ticket covers yet (not released) is recorded in ONE slot only, not compared: when a newer revision appears (still not released) it replaces
    that slot; when a release ticket covers it, it becomes a released entry. Needs the IP release tickets; without them only the one slot of the current revision exists.
    Whether a change is released is worked out when the page is written. Sets x['chg'] = the log of each IP for the page."""
    mode = args.bom_diff.strip().lower()
    with_log = (mode == 'log')
    _diff_cache_load()
    try:
        with open(BOM_CHG_FILE) as fh:
            chg = json.load(fh)
        if not isinstance(chg, dict):
            chg = {}
    except Exception:
        chg = {}
    today = date.today().isoformat()
    pend = []                                                         # (x, entry) whose comparison is still to do
    for d in BOM_DATA:
        pn = d['p']['name']
        for x in d['ipdet']:
            x['chg'] = []
            if not x['found'] or x['rev'] is None or not x['url']:
                continue
            key = f'{pn}|{x["m"]}'
            old = [e for e in chg.get(key, []) if e.get('released') or e.get('pending')]      # (entries of an older format are dropped and rebuilt)
            offs = sorted({t['rev'] for t in ((x.get('rel') or {}).get('list') or []) if t['official'] and t['rev'] is not None})      # revisions of the official releases
            released = [e for e in old if e.get('released')]
            known = {e['to'] for e in released}
            first_time = not released
            for k, rv in enumerate(offs):                              # RELEASED revisions: recorded for good and compared with the previous release
                if rv in known or (first_time and k < len(offs) - 4):      # the first time only the last 4 releases are recorded
                    continue
                released.append({'to': rv, 'frm': offs[k - 1] if k else None, 'date': '' if first_time else today, 'released': 1, 'first': 0 if k else 1})
            released.sort(key=lambda e: e['to'])
            top = offs[-1] if offs else None
            hist = released
            if top is None or x['rev'] > top:                         # NOT RELEASED: ONE slot for the latest revision, replaced when a newer revision appears (never compared)
                prev_p = next((e for e in old if e.get('pending')), None)
                hist = released + [{'to': x['rev'], 'frm': top, 'pending': 1, 'first': 0, 'date': prev_p['date'] if prev_p and prev_p['to'] == x['rev'] else today}]
            hist = hist[-40:]
            chg[key] = hist
            for e in hist:
                if mode != 'no' and e.get('released') and not e.get('first') and e.get('frm') is not None and 'na' not in e:
                    pend.append((x, e))
            x['chg'] = hist                                          # the same list: filled below; the page gets the last 6 entries
    hjobs = []                                                        # hierarchy BOMs: every revision of a hier BOM is official, so each change is recorded and compared
    for d in BOM_DATA:
        pn = d['p']['name']
        d['hchg'] = {}
        for r in d['hrows']:
            h, url, rv = r[0], str(r[2]), d['hrevs'].get(r[0])
            if not url.startswith('http') or rv is None:
                continue
            key = f'{pn}|hier|{h}'
            hist = [e for e in chg.get(key, []) if 'to' in e]
            if not hist:                                              # first time: the last commits of the hier BOM from the SVN log (best effort)
                logs = sorted(svn_log(url, rv, 0, limit=8), key=lambda l: l['rev']) if with_log else []
                for k_, c in enumerate(logs):
                    hist.append({'to': c['rev'], 'frm': logs[k_ - 1]['rev'] if k_ else None, 'date': c['date'], 'commits': [c], 'first': 0 if k_ else 1})
            last_to = hist[-1]['to'] if hist else None
            if last_to is None or rv > last_to:
                commits = svn_log(url, rv, last_to, limit=3) if (with_log and last_to is not None) else []
                hist.append({'to': rv, 'frm': last_to, 'date': commits[0]['date'] if commits else today, 'commits': commits, 'first': 1 if last_to is None else 0})
            hist = hist[-40:]
            chg[key] = hist
            d['hchg'][h] = hist
            for e in hist:
                if mode != 'no' and not e.get('first') and e.get('frm') is not None and 'na' not in e:
                    hjobs.append((url, e))
    if hjobs:
        def hone(j):
            return list_diff(j[0], j[1]['frm'], j[1]['to'])
        with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
            for (url_, e), res in zip(hjobs, ex.map(hone, hjobs)):
                if res.get('err'):
                    e['err'] = res['err']
                    continue
                e.pop('err', None)
                e.update({'na': len(res['added']), 'nr': len(res['removed']), 'nc': len(res['changed']), 'same': res['same'],
                          'added': res['added'][:30], 'removed': res['removed'][:30], 'changed': res['changed'][:30]})
        _diff_cache_save()
    if pend and mode != 'no':
        run = pend[:max(0, args.bom_diff_max)]
        print(f'### BOM change log: {len(run)} comparisons now, {len(pend) - len(run)} left for the next runs, mode {mode} ###')
        def one(j):
            x, e = j
            return bom_diff(x['url'], x.get('root', ''), e['frm'], e['to'], with_log)
        with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
            for (x, e), res in zip(run, ex.map(one, run)):
                if res.get('err'):
                    e['err'] = res['err']
                    continue
                e.pop('err', None)
                isd = lambda p_: 'dftspec' in str(p_).lower()
                e.update({'na': len(res['added']), 'nr': len(res['removed']), 'nc': len(res['changed']), 'same': res['n_same'], 'head': res['n_head'],
                          'added': res['added'][:15], 'removed': res['removed'][:15], 'changed': res['changed'][:15],
                          'dft': {'changed': [c[:3] for c in res['changed'] if isd(c[0])][:5], 'added': [p_ for p_ in res['added'] if isd(p_)][:5],
                                  'removed': [p_ for p_ in res['removed'] if isd(p_)][:5]}})          # the DFT spec files, kept apart: the lists above are cut at 15
        _diff_cache_save()
        if _diff_log_fail[0] and _diff_log_fail[1] == _diff_log_fail[0]:
            print('--> WARNING: the SVN server did not answer any log request (REPORT): the change log shows the changed files without their commits')
    try:
        with open(BOM_CHG_FILE + '.tmp', 'w') as fh:
            json.dump(chg, fh, separators=(',', ':'))
        os.replace(BOM_CHG_FILE + '.tmp', BOM_CHG_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {BOM_CHG_FILE} ({e}): the change log cannot grow')

def bom_release_check():
    """Adds x['rel'] ({'st': OK | NO RELEASE | PROGRESS | NEVER, 'list': [tickets, newest revision first], 'latest': id of the newest official}) and x['relerr'] (error text or '')
    to every IP of BOM_DATA that has an IP BOM. Not run without --ip_release_sum, with --bom_release no, or when the IP release sheets gave no ticket."""
    for d in BOM_DATA:
        for x in d['ipdet']:
            x['rel'], x['relerr'] = None, ''
    if args.bom_release.strip().lower() not in ('yes', 'y', 'true', '1') or not ip_sheets:
        return
    byfile, n_t = {}, 0
    for s in ip_sheets:
        for tid, r in sheet_rows.get(s, {}).items():
            rel = _rel_from_row(tid, r)
            n_t += 1
            for f in rel['files']:
                byfile.setdefault(f, []).append(rel)
    if not n_t:
        return
    never_err = args.bom_release_never.strip().lower() == 'error'
    n_err = n_ok = n_never = 0
    jobs = []
    for d in BOM_DATA:
        for x in d['ipdet']:
            if not x['found'] or x['rev'] is None or not x['url']:
                continue
            base = x['url'].rstrip('/').rsplit('/', 1)[-1].lower()
            ipath = x['url'].split('/svn/', 1)[-1]
            cands = byfile.get(base, [])
            same = [t for t in cands if t['paths'].get(base) and t['paths'][base].split('/svn/', 1)[-1] == ipath]      # the same project / path first
            def per_file(t, base=base):
                d = dict(t, rev=t['revs'].get(base, t['rev']))      # the revision of THIS file in the ticket
                if t.get('fof'):                                    # multi-IP format: released = the checklist item of the hierarchy of this file is ticked (the ticket status does not matter)
                    d['official'] = bool(t['fof'].get(base, False))
                if t.get('rejected'):                               # aborted / stopped = the 1st hier lead refused the release: never official, whatever the checklist says
                    d['official'] = False
                fr = (t.get('frows') or {}).get(base)
                if fr:                                              # the release number, designer, updates and bugs of the IP of this file
                    d.update({k: fr[k] for k in ('relnum', 'designer', 'flags', 'fixed', 'open', 'ut')})
                return d
            use = [per_file(t) for t in (same or cands)]
            off = sorted([t for t in use if t['official'] and t['rev'] is not None], key=lambda t: -t['rev'])
            prog = [t for t in use if not t['official'] and not t.get('rejected') and (t['rev'] is None or t['rev'] >= x['rev'])]
            rej = sorted([t for t in use if t.get('rejected')], key=lambda t: -(t['rev'] or 0))      # refused releases (aborted / stopped): a special case, recorded but never counted as a release
            err = ''
            if off and off[0]['rev'] >= x['rev']:
                st = 'OK'
                n_ok += 1
            elif prog:
                st = 'PROGRESS'
            elif off:
                st = 'NO RELEASE'
                err = f'NO RELEASE TICKET: IP BOM is r{x["rev"]}, the last official release #{off[0]["id"]} covers up to r{off[0]["rev"]}'
            else:                       # no ticket lists this BOM file at all: also "not released" (the current revision has no release ticket)
                st = 'NO RELEASE'
                n_never += 1
                if never_err:
                    err = f'NO RELEASE TICKET: IP BOM r{x["rev"]} has no IP release ticket (no ticket lists this BOM file)'
            if err:
                n_err += 1
            shown = off[:15] + sorted([t for t in use if not t['official'] and not t.get('rejected')], key=lambda t: -(t['rev'] or 0))[:3] + rej[:5]
            x['rel'] = {'st': st, 'latest': off[0]['id'] if off else '', 'nrej': len(rej),
                        'list': [{k: v for k, v in t.items() if k not in ('files', 'paths', 'revs', 'fof', 'frows')} for t in shown]}
            x['relerr'] = err
    print(f'### IP BOM <-> IP release tickets: {n_t} tickets read; {n_ok} IP BOMs covered, {n_err} without a release ticket for their revision, {n_never} never released ###')

def bom_cat(probs):
    """Chart class of an IP = its first problem."""
    if not probs:
        return 'OK'
    p = probs[0]
    if p.startswith('NO RELEASE'):
        return 'No release ticket'
    if p.startswith('NO IP BOM'):
        return 'No IP BOM'
    if p.startswith(('MISSING', 'NO HIER')):
        return 'Not in hier BOM'
    if p.startswith('OLDER'):
        return 'Older than IP BOM'
    if p.startswith('MISMATCH'):
        return 'Revision mismatch'
    return 'File problems'

BOM_TREND_FILE = 'bom_trend.json'      # data folder: {"<project>": [{d, ok, n}]} = day, IPs fully OK, IPs: one point per day, for the trend line of the BOM page (800 days at most)

def _bom_trend_svg(proj, n_ok, n_ip):
    """Returns (svg, delta html): the delta = change of the OK % (points) and of the IPs fully OK since the last earlier run day. Add today's point (a second run of the day replaces it) and return the SVG of the trend line of 'IPs fully OK' for the card at the top of the BOM page (like the Summary page)."""
    try:
        with open(BOM_TREND_FILE) as fh:
            allh = json.load(fh)
        if not isinstance(allh, dict):
            allh = {}
    except Exception:
        allh = {}
    today = date.today().isoformat()
    h = sorted([x for x in allh.get(proj, []) if isinstance(x, dict) and x.get('d') and x['d'] != today] + [{'d': today, 'ok': n_ok, 'n': n_ip}], key=lambda x: x['d'])[-800:]
    delta = ''
    if len(h) > 1 and h[-1]['d'] == today:
        pv = h[-2]
        try:
            pp_, pn_ = 100.0 * pv['ok'] / pv['n'], 100.0 * n_ok / n_ip
            dd_ = round(pn_ - pp_, 1)
            dok_ = n_ok - pv['ok']
            delta = ('<div class="hs" style="font-weight:600" title="OK %% today %.1f%% vs %.1f%% on %s">'
                     '<span style="color:%s">%s %.1f pts</span> <span style="opacity:.8;font-weight:400">(%s%d fully OK) vs %s</span></div>'
                     % (pn_, pp_, pv['d'], '#7ee2a8' if dd_ > 0 else '#ff8a8a' if dd_ < 0 else '#aab4d4', '&#9650; +' if dd_ > 0 else '&#9660; ' if dd_ < 0 else '&plusmn; ', dd_ if dd_ else 0.0,
                        '+' if dok_ > 0 else '' if dok_ < 0 else '&plusmn;', dok_, pv['d'][5:])).replace('%%', '%')
        except (KeyError, TypeError, ZeroDivisionError):
            delta = ''
    allh[proj] = h
    try:
        with open(BOM_TREND_FILE + '.tmp', 'w') as fh:
            json.dump(allh, fh, separators=(',', ':'))
        os.replace(BOM_TREND_FILE + '.tmp', BOM_TREND_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {BOM_TREND_FILE} ({e}): the trend line cannot grow')
    pts = h[-60:]
    if len(pts) < 2:
        return '<div class="hs" style="opacity:.7">Trend line: starts with the next run on another day</div>', delta
    v = [x['ok'] for x in pts]
    mx, mn = max(v), min(v)
    p = [(i * 300.0 / (len(v) - 1), 40 - 34.0 * (y - mn) / ((mx - mn) or 1)) for i, y in enumerate(v)]
    return ('<svg viewBox="0 0 300 46" preserveAspectRatio="none" style="width:100%%;height:46px" title="IPs fully OK per day, %s to %s">'
            '<polyline fill="none" stroke="#7cc4f5" stroke-width="2.5" vector-effect="non-scaling-stroke" points="%s"/><circle cx="%.1f" cy="%.1f" r="4.5" fill="#7cc4f5"/></svg>'
            % (pts[0]['d'], pts[-1]['d'], ' '.join('%.1f,%.1f' % a for a in p), p[-1][0], p[-1][1])).replace('%%', '%'), delta

SOC_HIST_FILE = 'soctag_history.json'      # data folder: {"<project>": [{"d": date, "h": {HIER: {SOCTAG: IPs}}}]} = the SOCTAG ACCEPTED in each hier BOM, one entry only when it changed (400 at most)

def _soc_snapshot_update(proj, acc, pr=None, hr=None):
    """Record, when it changed, how many IPs of each hierarchy are accepted (listed in its hier BOM at a revision) with each SOCTAG, and the revision of the project BOM (pr) and of every hier BOM (hr)
    at that moment. A second run of the day replaces the entry of the day. Returns the history of the project."""
    try:
        with open(SOC_HIST_FILE) as fh:
            allh = json.load(fh)
        if not isinstance(allh, dict):
            allh = {}
    except Exception:
        allh = {}
    lst = allh.setdefault(proj, [])
    today = date.today().isoformat()
    cur = {h: dict(c) for h, c in acc.items()}
    hr = {h: v for h, v in (hr or {}).items() if v is not None}
    if lst and lst[-1].get('h') == cur and lst[-1].get('pr') == pr and (lst[-1].get('hr') or {}) == hr:
        pass
    elif lst and lst[-1].get('d') == today:
        lst[-1].update(h=cur, pr=pr, hr=hr)
    else:
        lst.append({'d': today, 'h': cur, 'pr': pr, 'hr': hr})
    del lst[:-400]
    try:
        with open(SOC_HIST_FILE + '.tmp', 'w') as fh:
            json.dump(allh, fh, separators=(',', ':'))
        os.replace(SOC_HIST_FILE + '.tmp', SOC_HIST_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {SOC_HIST_FILE} ({e}): the history of the accepted SOCTAGs cannot grow')
    return lst

BOM_HIST_FILE = 'bom_history.json'      # data folder: {"<project>|ip|<module>" / "|hier|<HIER>" / "|proj|<file>": [{rev, clean, first, last, n_err, why}]}

def _latest_soctag(xs):
    """Latest SOCTAG over IPs (entries of d['ipdet'] with x['rel']): the tag of the newest (highest number) OFFICIAL release ticket that has one; '' = none."""
    best = (-1, '')
    for x in xs:
        for t in ((x.get('rel') or {}).get('list') or []):
            if t.get('official') and t.get('trace'):
                n = int(t['id']) if str(t['id']).isdigit() else 0
                if n > best[0]:
                    best = (n, t['trace'])
    return best[1]

def _bom_hist_update():
    """Keep, for every IP BOM, hierarchy BOM and project BOM of this run, WHEN IT WAS CLEAN (no error): one entry per change of verdict, e.g. r1 clean -> r2 dirty -> r10 clean.
    The file grows by one small entry per change of verdict, not per run or per revision (60 entries per BOM at most).
    Clean = IP BOM: all its files exist and are not older than SVN, no shared file with different revisions (needs --bom_quality yes);
    hierarchy BOM: lists every IP with a revision >= its IP BOM, nothing extra; project BOM: every hierarchy BOM listed with a revision >= its own. Returns the history."""
    try:
        with open(BOM_HIST_FILE) as fh:
            hist = json.load(fh)
        if not isinstance(hist, dict):
            hist = {}
    except Exception:
        hist = {}
    today = date.today().isoformat()

    def note(key, rev_, clean, n_err, why, soc=''):
        """A NEW entry only when the verdict changes (clean -> dirty or dirty -> clean): rev = the revision where it changed. While the verdict stays the same
        (clean -> clean, dirty -> dirty) the latest entry is updated: 'to' = the newest revision seen, 'last' = the day, and its error count / reason."""
        if rev_ is None:
            return
        lst = hist.setdefault(key, [])
        if lst and bool(lst[-1].get('clean')) == clean:
            lst[-1].update(to=rev_, last=today, n_err=n_err, why=why, soc=soc)
        else:
            lst.append({'rev': rev_, 'to': rev_, 'clean': clean, 'first': today, 'last': today, 'n_err': n_err, 'why': why, 'soc': soc})
        del lst[:-60]
    for d in BOM_DATA:
        pn = d['p']['name']
        # IP BOMs have no clean / dirty history: their official history is the list of IP release tickets (IP panel). Hierarchy and project BOMs are always official.
        for r in d['hrows']:
            n_err = (r[7] if isinstance(r[7], int) else 0) + (r[8] if isinstance(r[8], int) else 0) + (len([e for e in str(r[9]).split(',') if e.strip()]) if r[9] else 0)
            note(f'{pn}|hier|{r[0]}', d['hrevs'].get(r[0]), r[10] == 'OK', n_err, '' if r[10] == 'OK' else str(r[10]), _latest_soctag([x for x in d['ipdet'] if x['hier'] == r[0]]))
        bad = [r for r in d['prows'] if _bom_class(r[4]) == 'bad']
        note(f'{pn}|proj|{d["pname"]}', d.get('prev'), bool(d['prows']) and not bad, len(bad), '; '.join(str(r[0]) + ': ' + str(r[4]) for r in bad[:3]), _latest_soctag(d['ipdet']))
    try:
        with open(BOM_HIST_FILE + '.tmp', 'w') as fh:
            json.dump(hist, fh, separators=(',', ':'))
        os.replace(BOM_HIST_FILE + '.tmp', BOM_HIST_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {BOM_HIST_FILE} ({e}): the history of clean revisions cannot grow')
    return hist

class _Raw(str):
    """A table cell that already is HTML."""

CHIP_STATUS_FILE = 'chip_status.json'      # data folder, read by Chip_Explorer.html (through /api/chip/status): {"projects": {project: {module (lower): status}}}

def _write_chip_status(D_):
    """The status of every IP BOM of this run for the Chip Explorer page: IP BOM class and problems, the release state, the newest official release with its SOCTAG,
    the revision of the IP BOM and where the IP is on the BOM page. One entry per project."""
    try:
        projs = {}
        for k, x in D_.items():
            m = re.match(r'^i(\d+):(.+)$', k)
            if not m or x.get('is_h') or 'cat' not in x:
                continue
            pname = BOM_DATA[int(m.group(1))]['p']['name']
            rl = x.get('rel') or {}
            off = next((t for t in (rl.get('list') or []) if t.get('official')), None)
            tr = x.get('trace') or {}
            projs.setdefault(pname, {})[x['m'].lower()] = {
                'mod': x['m'], 'hier': x.get('hier', ''), 'cat': x.get('cat', ''), 'status': x.get('status', ''), 'probs': [str(p)[:200] for p in (x.get('probs') or [])[:8]],
                'bom_rev': x.get('rev_n'), 'bom_url': x.get('url', ''), 'kind': x.get('ikind', ''), 'lead': x.get('leader', ''), 'recept': x.get('receptionist', ''),
                'rel': {'st': rl.get('st', ''), 'n': len(rl.get('list') or []), 'rej': rl.get('nrej', 0), 'id': off.get('id') if off else None, 'url': off.get('url') if off else '',
                        'rev': off.get('rev') if off else None, 'soctag': tr.get('tag') or '', 'tag_ok': (not tr.get('bad')) if tr else None}}
        with open(CHIP_STATUS_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump({'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'page': f'{outdir}/{BOM_PAGE}', 'projects': projs}, fh, separators=(',', ':'), default=str)
        os.replace(CHIP_STATUS_FILE + '.tmp', CHIP_STATUS_FILE)
        print(f'### {CHIP_STATUS_FILE} written ({sum(len(v) for v in projs.values())} IPs, for the Chip Explorer) ###')
    except Exception as e:
        print(f'--> WARNING: cannot write {CHIP_STATUS_FILE} ({e})')

def bom_write_page(rel, dest=None):
    """output/BOM_Summary.html (dashboard style): per project the project BOM <-> hierarchy BOMs, hierarchy BOMs <-> IP BOMs, the IPs, the IP BOM file
    problems and the files with different revisions. Every BOM / file is a link. The counts of the hierarchy table and every IP row open a side panel
    (list of IPs with their BOM links / the details of one IP). rel = {module: {ticket id: (status, subject, url, closed)}} = IP release tickets."""
    def lk(u, t):
        return '<a href="%s" target="_blank">%s</a>' % (html_escape(u, quote=True), html_escape(str(t)))

    def badge(s):
        return '<span class="bd bd-%s">%s</span>' % (_bom_class(s), html_escape(str(s)))

    def prob_badges(probs):
        """Status cell of an IP: one short tag per KIND of problem (the full text is the tooltip and is listed in the IP panel); 'OK' when there is none.
        The tags are separated by a hidden ';' so that the column filter can list every kind on its own."""
        return tag_cells([(bom_cat([pr]), pr, _bom_class(pr)) for pr in probs])

    def tag_cells(pairs):
        """Cell of short coloured tags from [(tag, full text = tooltip, class ok|warn|bad)]; no pair = a green OK."""
        if not pairs:
            return _Raw(badge('OK'))
        seen, out = [], []
        for lab, full, cls in pairs:
            if lab in seen:
                continue
            seen.append(lab)
            out.append('<span class="bd bd-%s" title="%s">%s</span>' % (cls, html_escape(str(full), quote=True), html_escape(lab)))
        return _Raw(' <span style="display:none">;</span>'.join(out))

    def pstat_lab(s):
        s = str(s)
        return ('OK' if s.startswith('OK') else 'missing' if s.startswith('MISSING') else 'no hier BOM file' if s.startswith('NO HIER') else
                'no project BOM file' if s.startswith('NO PROJECT') else 'older than hier BOM' if s.startswith('OLDER') else 'extra (not a hierarchy)' if s.startswith('EXTRA') else s[:30])

    def pstat_tag(s):
        """Status of a hierarchy in the project BOM as one short tag (the full text, with its revisions, is the tooltip)."""
        return tag_cells([(pstat_lab(s), str(s), _bom_class(str(s)))])

    def table(tid, heads, rows, stcols, attrs=None):
        # a heading that starts with '*' is a column whose cells hold SEVERAL values (separated by ';'): its filter lists each value once
        h = '<div class="table-card"><table id="%s" class="t"><thead><tr>%s</tr></thead><tbody>' % (tid, ''.join(
            '<th%s>%s</th>' % (' data-mv="1"' if x.startswith('*') else '', html_escape(x.lstrip('*'))) for x in heads))
        for n, r in enumerate(rows):
            h += '<tr%s>' % (attrs[n] if attrs else '')
            for i, c in enumerate(r):
                h += '<td>%s</td>' % (badge(c) if i in stcols else (c if isinstance(c, _Raw) else html_escape(str(c))))
            h += '</tr>'
        return h + '</tbody></table></div>'

    def rev(v):
        return 'r%s' % v if isinstance(v, int) else '-'
    D, L, body, CH, REC = {}, {}, '', [], {}
    CH2 = []                                     # data of the second row of charts (table columns per hierarchy, SOCTAG per hierarchy / month)
    HIST = _bom_hist_update()                  # which revisions were clean: recorded at every page write (once per day per revision / verdict)
    H = {}                                       # the part of it that the page shows (history panel)
    today_h = date.today().isoformat()

    def last_clean(key):
        """(text, key) for the 'Last clean' cells: the newest clean revision and until when it was current."""
        lst = HIST.get(key) or []
        H[key] = lst[-20:]
        cl = [e for e in lst if e.get('clean')]
        if not cl:
            return 'never' if lst else '-'
        e = cl[-1]
        cur = (e is lst[-1])
        return 'r%s %s' % (e.get('to', e['rev']), '(current)' if cur else '(until ' + e['last'] + ')')

    HU = {}                                      # history key -> URL of the BOM file in SVN: a revision of the history opens that revision of the file (?p=<revision>)

    def hist_link(key, text, url=''):
        if url and str(url).startswith('http'):
            HU[key] = url
        return _Raw('<a href="#" class="hist" data-k="%s">%s</a>' % (html_escape(key, quote=True), html_escape(text)))
    tcol = 1 if mod_team else 0                  # the Function team column (next to Hierarchy) exists when the master list has a function team column

    def frev(v):
        return 'HEAD' if v is None else str(v)

    def trace_of(x, rev=None):
        """The release ticket of an IP that has a Trace tag (SOC RTL version): the one for IP BOM revision `rev` (any when None), official tickets first, newest first. None = none."""
        ts = [t for t in ((x.get('rel') or {}).get('list') or []) if t.get('trace') and (rev is None or t.get('rev') == rev)]
        ts.sort(key=lambda t: not t.get('official'))
        return ts[0] if ts else None

    def rev_lk(url, v):
        """An SVN revision as a link to that revision of the file (url?p=<revision>); HEAD links to the file; anything else stays text."""
        s = str(v)
        m = re.match(r'^r?(\d+)$', s.strip())
        if not url or not str(url).startswith('http') or not (m or s.strip().upper() == 'HEAD'):
            return _Raw(html_escape(s))
        return _Raw(lk(str(url) + ('?p=' + m.group(1) if m else ''), s))

    def _acc_rev(d, h):
        """Revision of the hier BOM that is ACCEPTED = the one listed in the project BOM ('-' when the project BOM does not list it)."""
        for r_ in d['prows']:
            if r_[0] == h:
                v = r_[2]
                return rev(v) if isinstance(v, int) else (str(v) if v not in (None, '') else '-')
        return '-'

    def lead_cell(h):
        """1st hier lead of a hierarchy (hier_leaders.txt): name with the e-mail as a mailto link; '-' when unknown."""
        nm, ml = hier_lead_info(h)
        return _Raw('<a href="mailto:%s" title="%s">%s</a>' % (html_escape(ml, quote=True), html_escape(ml, quote=True), html_escape(nm))) if ml else '-'

    def soc_cell(e):
        """SOCTAG cell: the tag with its release ticket; a tag that is not SOCRTL_x.y.z is flagged."""
        if not e:
            return '-'
        return _Raw(html_escape(e['tag']) + (' <span class="bd bd-bad" title="the format must be SOCRTL_x.y.z">format?</span>' if e.get('bad') else '') + ' ' + lk(e['url'], '#' + e['id']) +
                    (' <span class="meta">' + html_escape(e['ip']) + '</span>' if e.get('ip') and e.get('showip') else ''))

    def trace_hist(x):
        """Release tickets of an IP that have a Trace tag, newest ticket (highest number) first."""
        return sorted([t for t in ((x.get('rel') or {}).get('list') or []) if t.get('trace')], key=lambda t: -(int(t['id']) if str(t['id']).isdigit() else 0))

    def soc_ver(tag):
        """(x, y, z) of a SOCRTL_x.y.z tag, None for any other text: SOCRTL_0.2.0 is later than SOCRTL_0.1.9."""
        m = re.match(r'^SOCRTL_(\d+)\.(\d+)\.(\d+)$', str(tag or '').strip(), re.I)
        return tuple(int(g) for g in m.groups()) if m else None

    def best_tag(items, get=lambda t: t):
        """The latest tag of OFFICIAL entries (items newest first): the highest SOCRTL_x.y.z version (a later ticket of an older tag does not win); without a valid tag the newest one."""
        good = [t for t in items if soc_ver(get(t)['trace'] if 'trace' in get(t) else get(t).get('tag')) is not None]
        if good:
            return max(good, key=lambda t: soc_ver(get(t)['trace'] if 'trace' in get(t) else get(t).get('tag')))
        return items[0] if items else None

    def latest_trace(x):
        """The latest Trace tag of an IP = the HIGHEST version (SOCRTL_x.y.z) among its OFFICIAL (closed) release tickets that have a tag; None = none."""
        return best_tag([t for t in trace_hist(x) if t.get('official')])

    def trace_entry(t, ip=''):
        return {'tag': t['trace'], 'id': t['id'], 'url': t['url'], 'official': bool(t.get('official')), 'ip': ip, 'rev': t.get('rev'), 'bad': bool(t.get('tracebad')), 'rejected': bool(t.get('rejected'))}

    def trace_note(x, rev=None):
        """Comment text for a line of the recommended hier BOM."""
        t = trace_of(x, rev)
        return '   # SOCTAG: %s [release #%s%s]' % (t['trace'], t['id'], '' if t.get('official') else ', not closed yet') if t else ''

    def x_keys(i, h):
        """D keys (project i) of the IPs that the master list puts in ANOTHER hierarchy but whose release checklist names `h` as impacted: they belong in the hier BOM of h too."""
        pairs = chk_pairs().get(hier_nkey(h), set())
        return [k for k, x in D.items() if k.startswith('i%d:' % i) and not x.get('is_h') and x.get('m') in pairs and x.get('hier') != h]

    def rec_hier(d, h, ks, official=False):
        """Recommended <hier>.bom: every released IP of the hierarchy with revision >= its IP BOM revision (existing order kept, new IPs appended).
        Returns (file text, [what changes compared with the BOM in SVN])."""
        ents = d['hents'].get(h, {})
        by_mod = {D[k]['m']: D[k] for k in ks}

        def target(x):
            """The revision of the IP BOM to list: the latest one, or (official=True) the revision of its last OFFICIAL release (IP release ticket Closed / Approved&Closed); None = none."""
            if official:
                ext = x['hier'] != h            # an IP that the master list puts elsewhere, named by a release checklist: accepted when THIS hierarchy ticked its checklist item
                offs = [t['rev'] for t in ((x.get('rel') or {}).get('list') or []) if t.get('rev') is not None and
                        ((_chkh_get(t, h) is True and not t.get('rejected')) if ext else t.get('official'))]
                return max(offs) if offs else None
            return x['rev_n'] if (x['url'] and x['rev_n'] is not None) else None

        def cmt(x, rev):
            """Comment of a line: the SOCTAG, and for an IP that is not in the master list of this hierarchy the reason it is listed (the release checklist names the hierarchy)."""
            t = trace_note(x, rev) if rev is not None else ''
            if x['hier'] != h:
                why_ = 'not in the master list of %s: named by the release checklist' % h
                t = (t + ' | ' + why_) if t else '   # ' + why_
            return t
        # NEW FORMAT: "!Section1 List_of_BoMs", then  name  revision  type (see BOM_TYPES); "!Section2 List_of_Direct_paths" lines are kept
        lines, notes, seen = [BOM_LIST_HEADER, ('# recommended %s.bom, OFFICIAL RELEASES ONLY: every IP at the revision of its last official release ticket (generated %s)' if official else
                                                '# recommended %s.bom: revision of every IP >= the revision of its IP BOM (generated %s)') % (h.lower(), datetime.now().strftime('%Y-%m-%d'))], [], set()
        if not ents and not d['hurls'].get(h):
            notes.append('NEW FILE %s.bom' % h.lower())
        for lab, t_ in d.get('hprobs', {}).get(h, []):
            if lab == 'Wrong format':
                notes.append('FORMAT: ' + t_.replace('Hier BOM layout: ', ''))
        for name, e in ents.items():
            x = by_mod.get(name)
            if x is None and e.get('type') == 'SOC_BOM':             # another top / subsys BoM (.bom) listed here: kept as it is (its own page checks it)
                seen.add(name)
                lines.append('%s\t%s\tSOC_BOM' % (name, frev(e['rev'])))
                continue
            if x is None:
                lines.append('# not an IP of %s in the master list, removed: %s\t%s' % (h, name, frev(e['rev'])))
                notes.append('REMOVE %s (not an IP of %s in the master list)' % (name, h))
                continue
            seen.add(name)
            new = e['rev']
            typ = 'IP_BOM' if x['loc'] == 'IP SVN' else 'SOC_IP_BOM'      # an IP (.csh): IP SVN trunk_IP/VNET/IP_BOM = IP_BOM, SOC SVN trunk/VNET/SOC_BOM = SOC_IP_BOM
            tr = target(x)
            if official:
                if tr is None:
                    notes.append('WAIT %s: no official release yet (kept as listed)' % name)
                elif e['rev'] != tr:
                    new = tr
                    notes.append('UPDATE %s %s -> r%s%s' % (name, ('r%s' % e['rev']) if e['rev'] is not None else 'HEAD', tr, ' (a newer, unreleased revision is listed)' if e['rev'] is not None and e['rev'] > tr else ''))
            elif tr is not None and e['rev'] is not None and e['rev'] < tr:
                new = tr
                notes.append('UPDATE %s r%s -> r%s' % (name, e['rev'], new))
            elif not x['url']:
                notes.append('CHECK %s: listed, but no IP BOM was found' % name)
            if e.get('type') != typ:
                notes.append('TYPE %s: %s -> %s' % (name, e.get('type') or 'none', typ))
            lines.append('%s\t%s\t%s%s' % (name, frev(new), typ, cmt(x, new)))
        for k in ks:
            x = D[k]
            if x['m'] in seen:
                continue
            tr = target(x)
            ext = x['hier'] != h            # not an IP of this hierarchy in the master list, but a release checklist names the hierarchy as impacted
            if tr is not None:
                lines.append('%s\t%s\t%s%s' % (x['m'], tr, 'IP_BOM' if x['loc'] == 'IP SVN' else 'SOC_IP_BOM', cmt(x, tr)))
                notes.append('ADD %s r%s%s' % (x['m'], tr, (' (named by the release checklist; not an IP of %s in the master list: please add it there)' % h) if ext else ''))
            else:
                why = (('not yet accepted by %s (its checklist item is not ticked)' % h) if ext else 'no official release yet') if official else 'no IP BOM released yet'
                lines.append('# %s: %s' % (why, x['m']))
                notes.append('WAIT %s: %s' % (x['m'], why))
        direct = (d.get('hdirect') or {}).get(h) or []
        if direct:                                                   # Section 2: the files used directly are kept as they are
            lines += ['', BOM_DIRECT_HEADER] + ['%s -r %s' % (pth, r if r is not None else 'HEAD') for pth, r in direct]
        return '\n'.join(lines) + '\n', notes

    def rec_proj(d, hiers, hier_ok):
        """Recommended project BOM: every hierarchy BOM with the revision it has in SVN. A hierarchy BOM that itself needs the changes above
        is written as HEAD: commit the recommended hierarchy BOM first, then put its new revision."""
        lines, notes, seen = [BOM_LIST_HEADER, '# recommended %s: revision of every hierarchy BOM >= its revision in SVN (generated %s)' % (d['pname'], datetime.now().strftime('%Y-%m-%d'))], [], set()
        hs = {h.lower(): h for h in hiers}
        for r_ in d['prows']:
            if str(r_[4]).startswith('WRONG FORMAT'):
                notes.append('FORMAT: ' + str(r_[4])[len('WRONG FORMAT: '):])

        def rev_for(h, old):
            if not d['hurls'].get(h):
                return None, '%s.bom was not found in SVN' % h.lower()
            if not hier_ok.get(h):
                return 'HEAD', 'commit the recommended %s.bom first, then use its new revision' % h.lower()
            return d['hrevs'].get(h), ''
        for n, e in d['pents'].items():
            h = hs.get(n)
            if h is None:
                lines.append('# not a hierarchy of the master list, removed: %s' % e['name'])
                notes.append('REMOVE %s (no IP of this hierarchy in the master list)' % e['name'])
                continue
            seen.add(n)
            r, why = rev_for(h, e['rev'])
            if r is None:
                lines.append('# %s: %s' % (e['name'], why))
                notes.append('CHECK %s: %s' % (e['name'], why))
                continue
            keep_head = e['rev'] is None and hier_ok.get(h)
            new = 'HEAD' if (keep_head or r == 'HEAD') else str(r)
            lines.append('%-16s %s  SOC_BOM%s' % (e['name'], new, ('   # ' + why) if why else ''))      # a hierarchy BOM lives in the SOC SVN
            if str(e['rev'] if e['rev'] is not None else 'HEAD') != new:
                notes.append('UPDATE %s %s -> %s%s' % (e['name'], frev(e['rev']), new, (' (' + why + ')') if why else ''))
            if e.get('type') != 'SOC_BOM':
                notes.append('TYPE %s: %s -> SOC_BOM' % (e['name'], e.get('type') or 'none'))
        for h in sorted(hiers):
            if h.lower() in seen:
                continue
            r, why = rev_for(h, None)
            if r is None:
                lines.append('# %s.bom: %s' % (h.lower(), why))
                notes.append('CHECK %s.bom: %s' % (h.lower(), why))
                continue
            lines.append('%-16s %s  SOC_BOM%s' % (h.lower() + '.bom', r, ('   # ' + why) if why else ''))
            notes.append('ADD %s.bom %s' % (h.lower(), r))
        return '\n'.join(lines) + '\n', notes
    for i, d in enumerate(BOM_DATA):
        p = d['p']
        badf = {}
        for r in d['qrows']:
            badf.setdefault(r[1], []).append({'path': r[2], 'listed': str(r[3]), 'svn': str(r[4]), 'status': r[5], 'url': r[6]})
        by_h, irows, iattrs = {}, [], []
        n_ok = n_noip = n_notin = 0
        for x in d['ipdet']:
            key = 'i%d:%s' % (i, x['m'])
            probs = bom_problems(d, x)
            tick = [{'id': str(t), 'status': v[0], 'subject': v[1], 'url': v[2]} for t, v in sorted(rel.get(x['m'], {}).items(), key=lambda kv: str(kv[0]))]
            files = '-' if not x['found'] else ('%d files, %d with a problem' % (x['nfiles'], x['nbad']) if d['quality'] else '%d files (not checked)' % x['nfiles'])
            pst = d['pstat'].get(x['hier'], '-')
            D[key] = {'m': x['m'], 'hier': x['hier'], 'loc': 'IP SVN' if x['isip'] else 'SOC SVN', 'url': x['url'], 'rev': rev(x['rev']), 'ip_st': x['ip_st'],
                      'in_st': x['in_st'], 'rev_n': x['rev'], 'rev_in': ('HEAD' if x['listed'] and x['rev_in'] is None else rev(x['rev_in'])), 'hurl': x['hurl'], 'hrev': rev(x['hrev']),
                      'pst': pst, 'files': files, 'probs': probs, 'status': 'OK' if not probs else probs[0], 'bad_files': badf.get(x['m'], [])[:200], 'tickets': tick}
            D[key]['cat'] = bom_cat(probs)
            # kind of the IP (master list): dummy = "IFCHK enable" is no (first, whatever its trunk); IP = trunk_IP; common IP = trunk. A dummy IP still releases like any other
            D[key]['ikind'] = 'dum' if _mod_field(x['m'], 'ifchk').strip().lower() in ('no', 'n', 'false', '0') else ('ip' if x['isip'] else 'com')
            D[key]['rel'] = x.get('rel')                       # IP release tickets of this IP BOM (what each release updated), None = not checked
            D[key]['root'] = x.get('root', '')                 # SVN root of the files listed in the IP BOM (links of the BOM comparison)
            by_h.setdefault(x['hier'], []).append(key)
            n_ok += not probs
            n_noip += not x['found']
            n_notin += (not x['in_st'].startswith('OK'))
            tick_html = _Raw(', '.join(lk(t['url'], '#' + t['id']) + ' ' + html_escape(t['status']) for t in tick) or '-')
            tt = latest_trace(x)                               # latest Trace tag (SOC RTL version) = newest official (closed) release ticket with a tag; the panel has the history
            trace_html = soc_cell(trace_entry(tt, x['m']) if tt else None)
            D[key]['trace'] = trace_entry(tt, x['m']) if tt else None
            D[key]['thist'] = [trace_entry(t, x['m']) for t in trace_hist(x)][:40]
            D[key]['receptionist'] = _mod_field(x['m'], 'receptionist')
            D[key]['leader'] = _mod_field(x['m'], 'function leader')
            D[key]['team'] = ', '.join(mod_team.get(x['m'], [])) or '-'
            ikey = f'{p["name"]}|ip|{x["m"]}'
            rl_ = x.get('rel')
            # IP BOM revision with its release state, coloured: released (green) / not released (red) / release in progress, never released (amber)
            rv_txt = lk(x['url'], rev(x['rev'])) if x['url'] else 'no IP BOM'          # the revision is the link to the IP BOM file
            if not rl_:
                rev_html = _Raw(rv_txt)
            else:
                lt = next((t for t in rl_['list'] if t['official']), None)
                tip = ('last official release #%s r%s' % (lt['id'], lt['rev'])) if lt else 'no official release ticket'
                lab, cls = {'OK': ('released', 'ok'), 'NO RELEASE': ('not released', 'bad' if x.get('relerr') else 'warn'), 'PROGRESS': ('release in progress', 'warn')}.get(rl_['st'], ('?', 'warn'))
                rev_html = _Raw('%s <span class="bd bd-%s" title="%s">%s</span>' % (rv_txt, cls, html_escape(tip, quote=True), lab))
            # the column can be switched (switcher above the table): the LATEST revision of the IP BOM in SVN (as above) or the LAST OFFICIAL one = the revision of its newest closed release ticket
            lt_o = next((t for t in ((rl_ or {}).get('list') or []) if t['official'] and t['rev'] is not None), None)
            rev_o = (lk(x['url'] + '?p=%s' % lt_o['rev'], 'r%s' % lt_o['rev']) + ' ' + lk(lt_o['url'], '#' + lt_o['id'])) if (x['url'] and lt_o) else ('no official release' if rl_ else 'not checked')
            rev_html = _Raw('<span class="rvc" data-l="%s" data-o="%s">%s</span>' % (html_escape(str(rev_html), quote=True), html_escape(str(rev_o), quote=True), rev_html))
            # change log of this IP BOM: every recorded revision change, with what it contains and whether a release ticket covers it
            offs_t = sorted([t for t in ((rl_ or {}).get('list') or []) if t['official'] and t['rev'] is not None], key=lambda t: t['rev'])
            chg_e = []
            progs_t = sorted([t for t in ((rl_ or {}).get('list') or []) if not t['official'] and not t.get('rejected') and (t['rev'] is None or t['rev'] >= x['rev'])], key=lambda t: (t['rev'] is None, t['rev'] or 0))
            rejs_t = [t for t in ((rl_ or {}).get('list') or []) if t.get('rejected')]
            for e in (x.get('chg') or [])[-6:]:
                cov = next((t for t in offs_t if t['rev'] >= e['to']), None)
                tk, rj = cov, False
                if rl_ is None:
                    lab, cls = '', 'warn'
                elif cov:
                    lab, cls = 'released', 'ok'
                elif e['to'] == x['rev'] and rl_['st'] == 'PROGRESS':
                    lab, cls = 'release in progress', 'warn'
                    tk = progs_t[0] if progs_t else None            # the ticket in progress: its link, SOCTAG and change points are shown in the row
                elif any(t['rev'] == e['to'] for t in rejs_t):
                    lab, cls, rj = 'rejected (aborted / stopped)', 'bad', True       # special case: the 1st hier lead refused this release
                    tk = next(t for t in rejs_t if t['rev'] == e['to'])
                else:
                    lab, cls = 'not released', ('bad' if x.get('relerr') else 'warn')
                ee = dict(e, rel=lab, cls=cls, rejected=rj, soctag=tk.get('trace', '') if tk else '', soctagbad=bool(tk and tk.get('tracebad')), tid=tk['id'] if tk else '', turl=tk['url'] if tk else '',
                          tstatus=tk['status'] if tk else '', flags=[f[0] for f in tk['flags'] if f[1] == 'YES'] if tk else [],
                          cp=({'sum': (tk.get('summary') or tk.get('other') or '')[:220], 'fixed': (tk.get('fixed') or '')[:120], 'open': (tk.get('open') or '')[:120]} if tk else None))
                chg_e.append(ee)
            D[key]['chg'] = chg_e
            # DFT spec of the IP: the file(s) of the IP BOM whose path has DFTSPEC (listed revision); "changed" = it changed in the last RELEASED change of the log
            dft_files = list(x.get('dft') or [])
            ent = next((e for e in reversed(chg_e) if e.get('released') and 'na' in e), None)
            dd = (ent or {}).get('dft') or {}
            dstate = 'changed' if dd.get('changed') else ('added' if dd.get('added') else '')
            if dft_files:
                rtxt = ', '.join(('r%s' % r_) if r_ is not None else 'HEAD' for _p, r_ in dft_files)
                dtxt = rtxt + (' (%s)' % dstate if dstate else '')
                dft_html = _Raw(html_escape(rtxt) + (' <span class="bd bd-warn" title="in the last released change of the IP BOM">%s</span>' % dstate if dstate else ''))
            elif dd.get('removed'):
                dtxt, dft_html = '- (removed)', _Raw('- <span class="bd bd-bad" title="in the last released change of the IP BOM">removed</span>')
            else:
                dtxt, dft_html = '', '-'
            D[key]['dft'] = {'files': [[p_, 'HEAD' if r_ is None else r_] for p_, r_ in dft_files], 'txt': dtxt, 'chg': dd}
            D[key]['dftchg'] = bool(dstate) or bool(dd.get('removed') and not dft_files)
            sel_html = _Raw('<input type="checkbox" class="sel" data-k="%s" title="tick the IPs of an IP release ticket">' % html_escape(key, quote=True)) if x['url'] else _Raw('')
            _ln, _lm = hier_lead_info(x['hier'])
            D[key]['hlead'] = ('%s (%s)' % (_ln, _lm)) if _lm else ''
            irows.append([sel_html, x['hier'], lead_cell(x['hier'])] + ([D[key]['team']] if mod_team else []) +
                         [x['m'], prob_badges(probs), D[key]['receptionist'] or '-', rev_html, trace_html, dft_html,
                          _Raw(str(rev_lk(x['url'], D[key]['rev_in'])) + ('' if x['in_st'].startswith('OK') else ' ' + badge(x['in_st']))), tick_html])
            iattrs.append(' class="clk" data-ip="%s" data-i="%d" data-h="%s" data-c="%s"' % (html_escape(key), i, html_escape(x['hier']), html_escape(D[key]['cat'])))
        hrows, hattrs, HCNT, ACCN = [], [], {}, {}
        for r in d['hrows']:
            h = r[0]
            ks = by_h.get(h, [])
            def _rst(k):
                return (D[k].get('rel') or {}).get('st', '')

            def _offt(k):
                """Official (closed) release tickets of an IP."""
                return [t_ for t_ in ((D[k].get('rel') or {}).get('list') or []) if t_.get('official')]
            kinds = [('all', 'all IPs', ks), ('ip', 'IPs (trunk_IP in the master list)', [k for k in ks if D[k]['ikind'] == 'ip']),
                     ('com', 'common IPs (trunk in the master list)', [k for k in ks if D[k]['ikind'] == 'com']),
                     ('dum', 'dummy IPs (IFCHK enable = no in the master list: created to register the BOM only)', [k for k in ks if D[k]['ikind'] == 'dum']),
                     ('rel', 'IP BOM released', [k for k in ks if D[k]['url']]),
                     ('tkt', 'IP BOM with an official release ticket', [k for k in ks if _rst(k) == 'OK']),
                     ('notkt', 'IP BOM without a release ticket (revision newer than the last ticket, never released, or ticket not closed)', [k for k in ks if _rst(k) in ('NO RELEASE', 'NEVER', 'PROGRESS')]),
                     ('noip', 'without IP BOM', [k for k in ks if not D[k]['url']]),
                     ('rej', 'IPs with a rejected release ticket (aborted / stopped: never counts as a release)', [k for k in ks if (D[k].get('rel') or {}).get('nrej', 0) > 0]),
                     ('nosoc', 'released IPs without a SOCTAG (official release tickets, none with a SOCTAG)', [k for k in ks if _offt(k) and not D[k].get('trace')]),
                     ('badsoc', 'IPs with a bad SOCTAG format (an official release ticket whose SOCTAG is not SOCRTL_x.y.z)', [k for k in ks if any(t_.get('tracebad') for t_ in _offt(k))]),
                     ('miss', 'missing in hier BOM', [k for k in ks if D[k]['in_st'].startswith('MISSING')]),
                     ('old', 'older than the IP BOM in hier BOM', [k for k in ks if D[k]['in_st'].startswith('OLDER')]),
                     ('dft', 'IPs whose DFT spec changed in their last release', [k for k in ks if D[k].get('dftchg')])]
            cells = []
            HCNT[h] = {kd_: len(items_) for kd_, _l, items_ in kinds}      # the numbers of the table columns, for the charts under the KPI cards
            for kd, label, items in kinds:
                lid = 'h%d:%s:%s' % (i, h, kd)
                L[lid] = {'t': '%s &mdash; %s (%d)' % (html_escape(h), label, len(items)), 'k': items}
                if kd == 'rel':                       # "IP BOM released" is IPs minus "No IP BOM": it stays a list in the panel, not a column
                    continue
                cells.append(_Raw('<a href="#" class="cnt" data-l="%s">%d</a>' % (html_escape(lid), len(items))) if items else '0')
            ksx = ks + x_keys(i, h)                            # + the IPs of other hierarchies named by a release checklist
            rt, rn = rec_hier(d, h, ksx)
            rid = 'h%d:%s' % (i, h)
            ot, on = rec_hier(d, h, ksx, True)                  # the same BOM with the OFFICIAL releases only
            REC[rid] = {'file': h.lower() + '.bom', 'text': rt, 'notes': rn, 'url': d['hurls'].get(h, ''), 'otext': ot, 'onotes': on}
            rec_cell = _Raw('<a href="#" class="rec" data-r="%s">%s</a>' % (html_escape(rid), ('%d change%s' % (len(rn), '' if len(rn) == 1 else 's')) if rn else 'no change'))
            hkey = f'{p["name"]}|hier|{h}'
            lc = last_clean(hkey)
            hid = 'hp%d:%s' % (i, h)
            D[hid] = {'is_h': 1, 'm': h, 'file': r[1], 'url': r[2] if str(r[2]).startswith('http') else '', 'rev': rev(r[3] if isinstance(r[3], int) else None), 'status': r[10],
                      'pst': r[11], 'lastclean': lc, 'extra': r[9], 'rid': rid, 'rec': ('%d change%s' % (len(rn), '' if len(rn) == 1 else 's')) if rn else 'no change',
                      'hk': hkey, 'lists': [['h%d:%s:%s' % (i, h, kd), label, len(items)] for kd, label, items in kinds]}
            hattrs.append(' class="clk" data-hp="%s"' % html_escape(hid))
            hp_ = list(d.get('hprobs', {}).get(h, []))
            if not str(r[11]).startswith('OK') and str(r[11]) != '-':          # how this hierarchy BOM is listed in the project BOM is part of its status
                hp_.append(('Project BOM: ' + pstat_lab(r[11]), 'In the project BOM: ' + str(r[11])))
            D[hid]['probs'] = [t for _l, t in hp_]
            hlink = lk(r[2], r[1]) if str(r[2]).startswith('http') else html_escape(str(r[1]))
            D[hid]['chg'] = (d.get('hchg') or {}).get(h, [])[-8:]            # change log of this hierarchy BOM (shown in its panel)
            th_ = sorted([trace_entry(t, D[k]['m']) for k in ks for t in trace_hist(D[k])], key=lambda e: -(int(e['id']) if str(e['id']).isdigit() else 0))     # all tags of the IPs, newest ticket first
            tl_ = best_tag([e for e in th_ if e['official']])                    # latest = the HIGHEST SOCRTL_x.y.z among the OFFICIAL (closed) release tickets of the IPs of the hierarchy
            D[hid]['trace'], D[hid]['thist'] = tl_, th_[:80]
            # change log of the SOCTAG of the hierarchy: every time its highest SOCRTL_x.y.z moved up, by the closing date of the official release ticket
            evs = []
            for k_ in ks:
                for t_ in ((D[k_].get('rel') or {}).get('list') or []):
                    if t_.get('official') and t_.get('trace') and soc_ver(t_['trace']) is not None:
                        evs.append((str((ticket_index.get(str(t_['id'])) or {}).get('closed_on') or '')[:10] or '9999', int(t_['id']) if str(t_['id']).isdigit() else 0, t_, D[k_]['m']))
            evs.sort(key=lambda e_: (e_[0], e_[1]))
            best_v, slog = None, []
            for dt_, id_, t_, ip_ in evs:
                v_ = soc_ver(t_['trace'])
                if best_v is None or v_ > best_v:
                    best_v = v_
                    slog.append({'date': '-' if dt_ == '9999' else dt_, 'tag': t_['trace'], 'ip': ip_, 'id': t_['id'], 'url': t_['url']})
            D[hid]['soclog'] = slog[::-1][:30]
            # the SOCTAG ACCEPTED in the hier BOM: per IP the official release whose revision is the one listed in the hier BOM (or the newest below it; HEAD = the newest)
            accn = {}
            for k_ in ks:
                ri_ = str(D[k_].get('rev_in') or '-')
                if ri_ == '-':
                    continue                                                   # not listed in the hier BOM
                rn_ = int(ri_[1:]) if re.match(r'^r\d+$', ri_) else None
                ok_ = [t_ for t_ in ((D[k_].get('rel') or {}).get('list') or []) if t_.get('official') and t_.get('trace') and soc_ver(t_['trace']) is not None
                       and (rn_ is None or (t_.get('rev') is not None and t_['rev'] <= rn_))]
                pk_ = max(ok_, key=lambda t_: (t_['rev'] if t_.get('rev') is not None else -1, soc_ver(t_['trace']))) if ok_ else None
                tg_ = pk_['trace'] if pk_ else '(no tag)'
                accn[tg_] = accn.get(tg_, 0) + 1
            ACCN[h] = accn
            _ln, _lm = hier_lead_info(h)
            D[hid]['hlead'] = ('%s (%s)' % (_ln, _lm)) if _lm else ''
            D[hid]['xlist'] = sorted(set(d.get('hxl', {}).get(h, [])) | {D[k]['m'] for k in x_keys(i, h)})      # IPs here because a release checklist names this hierarchy (not in the master list)
            agg_ = {}                                                        # status of the IPs of this hierarchy (from the IP BOM data): how many IPs per kind of problem, OK first
            for k_ in ks:
                agg_[D[k_]['cat']] = agg_.get(D[k_]['cat'], 0) + 1
            HCNT[h].update({'s%d' % n_: agg_.get(c_, 0) for n_, (c_, _cl) in enumerate(BOM_CATS) if n_})      # the IP status classes (first problem of each IP) for the Issues view of the chart; a click lists those IPs
            D[hid]['ipst'] = []                                              # panel: the IP status of the hierarchy (OK first), each a link to the list of those IPs
            for n_, (c_, _cl) in enumerate(BOM_CATS):
                its_ = [k_ for k_ in ks if D[k_]['cat'] == c_]
                L['h%d:%s:s%d' % (i, h, n_)] = {'t': '%s &mdash; IP status: %s (%d)' % (html_escape(h), c_, len(its_)), 'k': its_}
                if its_:
                    D[hid]['ipst'].append(['h%d:%s:s%d' % (i, h, n_), c_, len(its_), 'ok' if n_ == 0 else 'bad'])
                    D[hid]['lists'].append(['h%d:%s:s%d' % (i, h, n_), 'IP status: ' + c_, len(its_)])
            ipst_ = tag_cells([('%s %d' % (c_, n_), '%d IP(s): %s' % (n_, c_), 'ok' if c_ == 'OK' else 'bad') for c_, n_ in sorted(agg_.items(), key=lambda kv_: (kv_[0] != 'OK', -kv_[1], kv_[0]))]) if agg_ else _Raw('-')
            hrows.append([h, lead_cell(h), tag_cells([(lab, full, 'bad') for lab, full in hp_]), ipst_, _Raw(hlink), rev_lk(r[2], rev(r[3] if isinstance(r[3], int) else None)),
                          rev_lk(d['hurls'].get(h), _acc_rev(d, h)), soc_cell(dict(tl_, showip=True) if tl_ else None), hist_link(hkey, lc, r[2])] + cells + [rec_cell])
        prows = [[r[0], lead_cell(r[0]), pstat_tag(r[4]), _Raw(lk(d['hurls'][r[0]], r[1]) if d['hurls'].get(r[0]) else html_escape(str(r[1]))), rev_lk(d['hurls'].get(r[0]), r[2]), rev_lk(d['hurls'].get(r[0]), r[3])] for r in d['prows']]
        qrows = [[r[0], lead_cell(r[0])] + ([', '.join(mod_team.get(r[1], [])) or '-'] if mod_team else []) +
                 [r[1], _mod_field(r[1], 'receptionist') or '-', _Raw(lk(r[6], r[2])), rev_lk(r[6], r[3]), rev_lk(r[6], r[4]), r[5]] for r in d['qrows']]
        mrows = [[_Raw(lk(r[3], r[0])), r[1], ', '.join(sorted({_mod_field(m, 'receptionist') for m in r[4]} - {''})) or '-', r[2]] for r in d['mism']]
        n_hprob = sum(1 for r in d['prows'] if _bom_class(r[4]) == 'bad')
        body += '<div class="header-card" id="proj%d"><h1>%s <span class="issue-tag">BOM</span></h1><div class="meta">IP SVN: %s<br>SOC SVN: %s<br>Project BOM: %s</div>' % (
            i, html_escape(p['name']), lk(p['ip'], p['ip']) if p['ip'] else '-', lk(p['soc'], p['soc']) if p['soc'] else '-', lk(d['purl'], d['purl']) if d['purl'] else 'not found')
        # top of the page, in the style of the Summary / Overview dashboard: KPI cards with an icon (one row), a dark hero card and the charts in rounded cards
        _ic = {'folder': '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
               'chip': '<rect x="5" y="5" width="14" height="14" rx="2"/><path d="M9 1v4M15 1v4M9 19v4M15 19v4M1 9h4M1 15h4M19 9h4M19 15h4"/>',
               'check': '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
               'x': '<circle cx="12" cy="12" r="10"/><path d="M15 9l-6 6M9 9l6 6"/>',
               'alert': '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4M12 17h.01"/>',
               'file': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/>',
               'tag': '<path d="M20.59 13.41l-7.17 7.17a2 2 0 0 1-2.83 0L2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82z"/><path d="M7 7h.01"/>',
               'copy': '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>'}
        n_rel_err = sum(1 for x in d['ipdet'] if x.get('relerr')) if any(x.get('rel') for x in d['ipdet']) else 'n/a'
        kp = [('Hierarchies', len(d['hrows']), 'n', 'folder'), ('IPs', len(d['ipdet']), 'n', 'chip'), ('IPs fully OK', n_ok, 'ok', 'check'),
              ('IPs without IP BOM', n_noip, 'bad', 'x'), ('Not in / older than IP BOM in hier BOM', n_notin, 'bad', 'alert'),
              ('Project BOM problems', n_hprob, 'bad', 'alert'), ('IP BOM file problems', len(d['qrows']) if d['quality'] else 'n/a', 'bad', 'file'),
              ('Revision without release ticket', n_rel_err, 'bad', 'tag'), ('Common files, different revisions', len(d['mism']), 'bad', 'copy')]
        body += '<div class="kpis">' + ''.join(
            '<div class="kpi k-%s"><div class="kl">%s</div><div class="kb"><div class="kv">%s</div><div class="ki"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">%s</svg></div></div></div>' % ('n' if (kind == 'bad' and v in (0, 'n/a')) else kind, html_escape(lab), v, _ic[ic])
            for lab, v, kind, ic in kp) + '</div></div>'
        # data of the amCharts: status of all IPs (donut), status per hierarchy (stacked columns), checks passed per hierarchy (%)
        cnt = {c: 0 for c, _ in BOM_CATS}
        hier_pts = []
        for h in sorted(by_h, key=lambda h: (-len(by_h[h]), h)):
            row, tot = {'h': h}, len(by_h[h])
            row.update({c: 0 for c, _ in BOM_CATS})
            for k in by_h[h]:
                row[D[k]['cat']] += 1
                cnt[D[k]['cat']] += 1
            xs = [D[k] for k in by_h[h]]
            row['r1'] = round(100.0 * sum(1 for x in xs if x['url']) / tot)
            row['r2'] = round(100.0 * sum(1 for x in xs if x['in_st'].startswith('OK') and x['url']) / tot)
            row['r3'] = round(100.0 * sum(1 for x in xs if x['url'] and not any(p.endswith('with a problem') for p in x['probs'])) / tot)
            hier_pts.append(row)
        CH.append({'pie': [{'c': c, 'v': cnt[c], 'fill': int(col[1:], 16)} for c, col in BOM_CATS if cnt[c]], 'pct': round(100.0 * cnt['OK'] / max(1, len(d['ipdet']))),
                   'hier': hier_pts})
        # chart of the table "Hierarchy BOM <-> IP BOMs": every numeric column per hierarchy (IP = trunk_IP, common IP = trunk, dummy IP = IFCHK enable no)
        order_h = [r_['h'] for r_ in hier_pts]
        cols2 = [['all', 'IPs (all)', 0x334155, 0], ['ip', 'IP (trunk_IP)', 0x2563eb, 1], ['com', 'Common IP (trunk)', 0x14b8a6, 1], ['dum', 'Dummy IP (IFCHK no)', 0x94a3b8, 1],
                 ['tkt', 'With release ticket', 0x10b981, 1], ['notkt', 'Without release ticket', 0xf59e0b, 1], ['noip', 'No IP BOM', 0xe11d48, 1],
                 ['rej', 'Rejected release', 0x9f1239, 1], ['nosoc', 'No SOCTAG', 0xa16207, 1], ['badsoc', 'Bad SOCTAG', 0xdb2777, 1]] + \
                [['s%d' % n_, c_, int(cl_[1:], 16), 1] for n_, (c_, cl_) in enumerate(BOM_CATS) if n_] + [['dft', 'DFT spec updated', 0x7c3aed, 1]]       # [key, name, colour, shown at first]; s1.. = IP status classes
        # the SOCTAG accepted in each hier BOM, recorded when it changes (soctag_history.json) together with the revision of the project BOM and of every hier BOM at that moment
        ACCH = _soc_snapshot_update(p['name'], ACCN, d.get('prev'), {r_[0]: d['hrevs'].get(r_[0]) for r_ in d['hrows']})
        for r_ in d['hrows']:
            D['hp%d:%s' % (i, r_[0])]['sochist'] = [{'d': e_['d'], 'k': e_['h'].get(r_[0], {})} for e_ in ACCH[-12:] if r_[0] in e_['h']]
        # SOCTAG overview: per SOCTAG (SOCRTL_x.y.z) the IP releases = official (closed) release tickets of the IPs, for all hierarchies and for each one, with the Yes answers of the tickets (RTL update, IO update ...)
        sc_rows, sc_attr = {}, {}
        for h_ in order_h:
            for k_ in by_h.get(h_, []):
                for t_ in ((D[k_].get('rel') or {}).get('list') or []):
                    v_ = soc_ver(t_.get('trace')) if (t_.get('official') and t_.get('trace')) else None
                    if v_ is None:
                        continue
                    tg_ = 'SOCRTL_%d.%d.%d' % v_                                     # one spelling per tag
                    cd_ = str((ticket_index.get(str(t_['id'])) or {}).get('closed_on') or '')[:10]
                    yes_ = {f_[0] for f_ in (t_.get('flags') or []) if len(f_) > 1 and f_[1] == 'YES'}
                    # kind of the release: design update = RTL / IO / BBOX / Port list answered YES; collaterals = any other item answered YES (META FLOP, DRC, SDC, TMR, Filelist, DFT spec ...);
                    # A bug fix is not a kind of its own: it is a fix INSIDE a design update or a collateral update ("Design bugs fixed" has a text); a fix without any YES item counts as a design update.
                    # So a release is a design update and / or a collateral update; "fix" counts the ones of them that contain a bug fix.
                    fx_ = (t_.get('fixed') or '').strip()
                    fx_ = '' if fx_.upper() in ('NA', 'N/A', 'NONE', '-') else fx_
                    k_col = any(not re.match(r'(?i)(rtl|io|bbox|port\s*list)\b', f_) for f_ in yes_)
                    k_des = any(re.match(r'(?i)(rtl|io|bbox|port\s*list)\b', f_) for f_ in yes_) or (bool(fx_) and not yes_)
                    kd_ = {'d': k_des, 'k': k_col, 'b': bool(fx_), 'db': k_des and bool(fx_), 'kb': k_col and bool(fx_)}
                    for sk_ in (h_, 'ALL'):
                        e_ = sc_rows.setdefault(sk_, {}).setdefault(tg_, {'n': 0, 'ips': set(), 'first': '', 'last': '', 'a': {}, 'cp': [], 'c': {'d': 0, 'k': 0, 'b': 0, 'db': 0, 'kb': 0}})
                        e_['n'] += 1
                        for kk_, vv_ in kd_.items():
                            e_['c'][kk_] += 1 if vv_ else 0
                        txt_ = (t_.get('summary') or t_.get('other') or '').strip()                  # change points of the release (what the ticket says was updated / fixed)
                        if (txt_ or fx_) and len(e_['cp']) < 40:
                            e_['cp'].append({'ip': D[k_]['m'], 'id': t_['id'], 'u': t_['url'], 's': txt_[:200], 'fx': fx_[:120], 'd': cd_, 'k': ''.join(c_ for c_, kk_ in (('D', 'd'), ('C', 'k'), ('B', 'b')) if kd_[kk_])})
                        e_['ips'].add(D[k_]['m'])
                        if cd_:
                            e_['first'] = min(e_['first'] or cd_, cd_)
                            e_['last'] = max(e_['last'], cd_)
                        for f_ in yes_:
                            e_['a'][f_] = e_['a'].get(f_, 0) + 1
                    for f_ in yes_:
                        sc_attr[f_] = sc_attr.get(f_, 0) + 1
        sc_attrs = [f_ for f_, _n in sorted(sc_attr.items(), key=lambda kv_: (-kv_[1], kv_[0]))[:12]]          # the 12 most used Yes/No items
        sc_rev = {}                                                                  # SOCTAG -> hierarchy / ALL -> the revisions recorded when it was FIRST accepted (listed in the hier BOM at that IP revision)
        for n_, e_ in enumerate(ACCH):                                               # + lhr / lpr / ld = the LAST recorded revisions that still accept it (the range first -> last)
            all_ = set()
            for hh_, cc_ in e_['h'].items():
                for tg_, c_ in cc_.items():
                    if not c_ or soc_ver(tg_) is None:
                        continue
                    tr_ = sc_rev.setdefault(tg_, {})
                    hrv_ = (e_.get('hr') or {}).get(hh_)
                    if hh_ not in tr_:
                        tr_[hh_] = {'d': e_['d'], 'pr': e_.get('pr'), 'hr': hrv_, 'ini': n_ == 0}
                    if hrv_ is not None:
                        tr_[hh_]['lhr'] = hrv_
                    if e_.get('pr') is not None:
                        tr_[hh_]['lpr'] = e_.get('pr')
                    tr_[hh_]['ld'] = e_['d']
                    if 'ALL' not in tr_:
                        tr_['ALL'] = {'d': e_['d'], 'pr': e_.get('pr'), 'ini': n_ == 0}
                    if tg_ not in all_:
                        all_.add(tg_)
                        if e_.get('pr') is not None:
                            tr_['ALL']['lpr'] = e_.get('pr')
                        tr_['ALL']['ld'] = e_['d']
        SC = {'tags': sorted(sc_rows.get('ALL', {}), key=soc_ver), 'hs': [h_ for h_ in order_h if h_ in sc_rows], 'attrs': sc_attrs, 'rev': sc_rev, 'pr': d.get('prev'), 'pu': d['purl'],
              'hu': {h_: d['hurls'].get(h_, '') for h_ in order_h}, 'since': ACCH[0]['d'] if ACCH else '',
              'rows': {sk_: {tg_: {'n': v_['n'], 'ips': len(v_['ips']), 'f': v_['first'], 'l': v_['last'], 'a': {a_: v_['a'][a_] for a_ in sc_attrs if v_['a'].get(a_)}, 'cp': v_['cp'], 'c': v_['c']} for tg_, v_ in tgs_.items()}
                       for sk_, tgs_ in sc_rows.items()}}
        CH2.append({'hier': [dict({'h': h_}, **HCNT.get(h_, {})) for h_ in order_h], 'cols': cols2, 'sc': SC})
        pct_ok = round(100.0 * n_ok / max(1, len(d['ipdet'])))
        spark_, delta_ = _bom_trend_svg(d['p']['name'], n_ok, len(d['ipdet']))
        body += ('<div class="charts"><div class="bhero"><div><div class="hl">IPs fully OK</div><div class="hb">%d</div><div class="hs">of %d IPs in %d hierarchies</div></div>'
                 '<div class="hm"><div class="ring" style="--p:%d"><span>%d%%</span></div><div><div class="hn">%d</div><div class="hs">IPs with at least one problem</div>' + delta_.replace('%', '%%') + '</div></div>'
                 + spark_.replace('%', '%%') +
                 '<div class="hf"><span><b>%d</b> fully OK</span><span class="neg">%s without release ticket &middot; %d without IP BOM</span></div></div>'
                 '<div class="chart-card wide"><h3>Status per hierarchy <small>(click a bar to list the IPs)</small></h3><div class="chart" id="bar%d"></div></div>'
                 '<div class="chart-card"><h3>Status of all IPs <small>(click a slice to list them)</small></h3><div class="chart" id="pie%d"></div></div>'
                 '<div class="chart-card wide"><h3>Checks passed per hierarchy (%%)</h3><div class="chart" id="chk%d"></div></div></div>') % (
            n_ok, len(d['ipdet']), len(d['hrows']), pct_ok, pct_ok, len(d['ipdet']) - n_ok, n_ok, n_rel_err, n_noip, i, i, i)
        # SOCTAG overview at the top: a table (one row per SOCTAG, a hierarchy can be chosen) and a chart (area lines: total + one per hierarchy), switched with Table / Chart
        body += ('<h2>SOCTAG overview <small>(IP release = one official, closed release ticket of one IP that carries the SOCTAG; the latest SOCTAG is the highest SOCRTL_x.y.z)</small> '
                 '<span class="seg" data-k="sc" data-i="__I__" data-t="sct__I__" data-c="scc__I__"><a href="#" data-m="t" class="on">Table</a><a href="#" data-m="c">Chart</a></span></h2>'
                 '<div id="sct__I__"><div class="table-card"><div class="scbar">Hierarchy: <select class="scsel" data-i="__I__"></select></div>'
                 '<div id="sctb__I__"></div><p class="meta" id="scn__I__"></p></div></div>'
                 '<div id="scc__I__" style="display:none"><div class="chart-card" style="margin:0"><h3>IP releases per SOCTAG <small>(x = SOCTAG, oldest first; tick / untick the lines; hover a point for the details)</small> '
                 '<select class="scm" id="scm__I__"><option value="n">All IP releases</option><option value="d">Design updates (RTL / IO / BBOX / Port list)</option><option value="k">Collaterals (other design-related items)</option><option value="b">Bug fixes (inside design / collateral updates)</option></select></h3>'
                 '<div class="kf" id="scf__I__" style="margin:4px 0 8px"></div><div class="chart" id="sch__I__" style="height:420px"></div></div></div>').replace('__I__', str(i))
        hier_ok = {r[0]: r[10] == 'OK' for r in d['hrows']}
        pt, pn = rec_proj(d, sorted(by_h), hier_ok)
        REC['p%d' % i] = {'file': d['pname'], 'text': pt, 'notes': pn, 'url': d['purl']}
        pkey = f'{p["name"]}|proj|{d["pname"]}'
        if d['purl']:
            HU[pkey] = d['purl']
        body += ('<h2>Project BOM <small><a href="#" class="rec" data-r="p%d">Recommended %s (%d change%s)</a> &nbsp; '
                 '<a href="#" class="bed" data-r="p%d">Edit &amp; commit to SVN</a> &nbsp; '
                 '<a href="#" class="hist" data-k="%s">Clean revisions of %s: last %s</a></small></h2>') % (
            i, html_escape(d['pname']), len(pn), '' if len(pn) == 1 else 's', i, html_escape(pkey, quote=True), html_escape(d['pname']), html_escape(last_clean(pkey))) + table(
            'p%d' % i, ['Hierarchy', 'Hier lead', 'Status', 'Hier BOM', 'Revision in project BOM', 'Revision of hier BOM in SVN'], prows, set())
        body += ('<h2>Hierarchy BOM <small>(click a number to list the IPs; click a last clean revision for the history; IP = trunk_IP, Common IP = trunk, Dummy IP = IFCHK enable no: the three add up to IPs)</small> '
                 '<span class="seg" data-k="hb" data-i="__I__" data-t="hbt__I__" data-c="hbc__I__"><a href="#" data-m="t" class="on">Table</a><a href="#" data-m="c">Chart</a></span></h2><div id="hbt__I__">').replace('__I__', str(i)) + table(
            'h%d' % i, ['Hierarchy', 'Hier lead', '*Status', '*IP status', 'Hier BOM', 'Revision (latest in SVN)', 'Revision accepted (in project BOM)', 'SOCTAG (latest)', 'Last clean revision', 'IPs', 'IP', 'Common IP', 'Dummy IP', 'With release ticket', 'Without release ticket', 'No IP BOM', 'Rejected release', 'No SOCTAG', 'Bad SOCTAG',
                        'Missing in hier BOM', 'Older than IP BOM', 'DFT spec updated', 'Recommended BOM'], hrows, set(), hattrs) + (
            '</div><div id="hbc__I__" style="display:none"><div class="chart-card" style="margin:0"><h3>IPs per hierarchy <small>(click a bar part to list the IPs)</small> '
            '<span class="kf"><label><input type="radio" name="hbm__I__" value="k" checked> IP kinds</label> <label><input type="radio" name="hbm__I__" value="r"> Release state (rejected / SOCTAG can overlap)</label> '
            '<label><input type="radio" name="hbm__I__" value="i"> Issues = IP status (+ DFT spec updated)</label></span></h3>'
            '<div class="chart" id="cols__I__" style="height:400px"></div></div></div>').replace('__I__', str(i))
        body += ('<h2>IP BOM <small>(click a row for the details)</small></h2><div class="rvsw" data-t="i%d" style="margin:6px 0 10px"><b>IP BOM revision column:</b> <label><input type="radio" name="rvm%d" value="l" checked> latest (in SVN, with its release state)</label> &nbsp; <label><input type="radio" name="rvm%d" value="o"> last official (released: revision of the newest closed release ticket)</label></div>' % (i, i, i)) + table(
            'i%d' % i, ['Select', 'Hierarchy', 'Hier lead'] + (['Function team'] if mod_team else []) + ['IP', '*Status', 'Receptionist', 'IP BOM revision (latest)', 'SOCTAG (latest)', 'DFT spec', 'Revision in hier BOM', 'IP release ticket'],
            irows, set(), iattrs)
        body += '<h2>IP BOM quality: files with a problem</h2>' + (table('q%d' % i, ['Hierarchy', 'Hier lead'] + (['Function team'] if mod_team else []) + ['IP', 'Receptionist', 'File', 'Listed revision', 'Last change in SVN', 'Status'], qrows, {7 + tcol})
                                                                  if d['quality'] else '<p class="meta">not checked (--bom_quality no)</p>')
        body += '<h2>Common files listed with different revisions <small>(also a folder listed at one revision and a file or sub-folder inside it at another)</small></h2>' + table('m%d' % i, ['File', 'Revision: IPs', 'Receptionist(s)', 'Status'], mrows, {3})
    css = """
:root{--primary:#2563eb;--primary-light:#eff6ff;--s900:#0f172a;--s800:#1e293b;--s700:#334155;--s500:#64748b;--s200:#e2e8f0;--s100:#f1f5f9;--s50:#f8fafc;--r:14px}
*{box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;background:#f1f5f9;color:var(--s800);margin:0;padding:24px 20px;min-height:100vh}
.wrap{max-width:1560px;margin:0 auto}
.top-nav{display:flex;align-items:center;justify-content:space-between;margin-bottom:20px;flex-wrap:wrap;gap:12px}
#backButton{display:inline-flex;align-items:center;gap:8px;background:#fff;color:var(--s700);border:1px solid var(--s200);border-radius:10px;padding:9px 16px;font-size:.88rem;font-weight:600;text-decoration:none;box-shadow:0 2px 6px rgba(0,0,0,.04)}
#backButton:hover{background:var(--s50);color:var(--primary);border-color:var(--primary)}
.header-card{background:rgba(255,255,255,.95);border:1px solid rgba(226,232,240,.8);border-radius:var(--r);padding:22px 26px;margin:24px 0 8px;box-shadow:0 4px 18px rgba(15,23,42,.05)}
.header-card h1{font-size:1.35rem;font-weight:700;color:var(--s900);margin:0 0 8px;display:flex;align-items:center;gap:12px}
.issue-tag{font-family:'JetBrains Mono',monospace;font-size:.88rem;background:var(--primary-light);color:var(--primary);border:1px solid #bfdbfe;padding:4px 10px;border-radius:6px;font-weight:700}
.meta{color:var(--s500);font-size:.85rem;line-height:1.6}.meta a{color:var(--primary);text-decoration:none}
h2{font-size:1.05rem;color:var(--s900);margin:26px 0 8px}h2 small{font-weight:500;color:var(--s500);font-size:.78rem}
.cards{display:flex;gap:10px;flex-wrap:nowrap;overflow-x:auto;margin-top:14px;padding-top:14px;border-top:1px solid var(--s200)}
.cards div{flex:1 1 0;min-width:120px;background:var(--s50);border:1px solid var(--s200);border-radius:10px;padding:8px 14px;font-size:.78rem;color:var(--s500);font-weight:600}
.cards b{display:block;font-size:1.4rem;color:var(--s900)}.cards b.bad{color:#e11d48}.cards b.good{color:#059669}
a[title*="amCharts"],a[href*="amcharts.com"]{display:none!important}
.table-card{background:rgba(255,255,255,.98);border:1px solid var(--s200);border-radius:var(--r);box-shadow:0 4px 20px rgba(15,23,42,.05);padding:12px 16px;overflow-x:auto;max-height:640px;overflow-y:auto}
.t{width:100%;border-collapse:separate;border-spacing:0;font-size:.84rem}
.t th{background:var(--s800);color:#fff;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.05em;padding:11px 12px;text-align:left;position:sticky;top:0;z-index:1}
.t td{padding:9px 12px;border-bottom:1px solid var(--s200);color:var(--s700);vertical-align:middle}
.t tr:nth-child(even) td{background:#fafbfc}.t tr:hover td{background:#f0f7ff}.t tr.clk{cursor:pointer}
.t a{color:var(--primary);text-decoration:none;font-weight:600}.t a:hover{text-decoration:underline}
a.cnt{display:inline-block;min-width:30px;text-align:center;background:var(--primary-light);border:1px solid #bfdbfe;border-radius:8px;padding:2px 8px}
.bd{display:inline-block;padding:3px 11px;border-radius:999px;font-size:.76rem;font-weight:700;white-space:nowrap}
.bd-ok{background:#dcfce7;color:#166534;border:1px solid #86efac}.bd-bad{background:#ffe4e6;color:#9f1239;border:1px solid #fda4af}.bd-warn{background:#fef3c7;color:#92400e;border:1px solid #fcd34d}
.charts{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:16px;margin:16px 0 4px}
.charts>.bhero,.charts>.chart-card{grid-column:span 4}.charts>.chart-card.wide{grid-column:span 8}
@media(max-width:1100px){.charts>*{grid-column:1 / -1 !important}}
.chart-card{background:#fff;border:0;border-radius:22px;box-shadow:0 8px 28px rgba(22,37,107,.08);padding:18px 20px}
.bhero{background:linear-gradient(150deg,#16256b,#2a3f9a) !important;box-shadow:0 14px 34px rgba(22,37,107,.35) !important;color:#fff;border-radius:22px;padding:20px 24px;position:relative;overflow:hidden;box-shadow:0 14px 34px rgba(22,37,107,.35);display:flex;flex-direction:column;justify-content:space-between;gap:14px;min-height:250px}
.bhero:before{content:"";position:absolute;right:-60px;top:-60px;width:200px;height:200px;border-radius:50%;background:rgba(124,196,245,.12)}
.bhero>*{position:relative}.bhero .hl{font-size:.85rem;opacity:.85}.bhero .hb{font-size:2.8rem;font-weight:800;line-height:1.1}.bhero .hs{font-size:.78rem;opacity:.75}
.kf{font-size:.74rem;font-weight:500;margin-left:10px;color:var(--s700)}.kf label{margin-right:10px;cursor:pointer;white-space:nowrap}.hsel{font-size:.76rem;margin-left:8px;border:1px solid var(--s200);border-radius:6px;padding:2px 6px}
.tbtools{display:flex;gap:6px;align-items:center;margin:0 0 8px;flex-wrap:wrap}.tbtools button{border:1px solid var(--s200);background:#fff;border-radius:8px;padding:4px 12px;font-size:.78rem;font-weight:700;color:var(--s700);cursor:pointer}
.tbtools button:hover{border-color:var(--primary);color:var(--primary)}.tbtools .tbmsg{font-size:.78rem;color:var(--s500);margin-left:6px}
.seg{display:inline-flex;margin-left:12px;border:1px solid var(--s200);border-radius:999px;overflow:hidden;vertical-align:middle;background:#fff;font-weight:700}
.seg a{padding:3px 16px;font-size:.78rem;color:var(--s700);text-decoration:none;cursor:pointer}.seg a.on{background:var(--primary);color:#fff}
.scbar{margin:0 0 10px;font-size:.84rem;color:var(--s700);font-weight:600}.scbar select{margin-left:6px;border:1.5px solid var(--s200);border-radius:8px;padding:4px 9px;font-size:.84rem}
.sct{width:100%;border-collapse:separate;border-spacing:0;font-size:.84rem}
.sct th{background:var(--s800);color:#fff;font-size:.72rem;font-weight:700;text-transform:uppercase;letter-spacing:.05em;padding:10px 12px;text-align:left;white-space:nowrap}
.sct td{padding:8px 12px;border-bottom:1px solid var(--s200);color:var(--s700);vertical-align:top}.sct td.z{color:#cbd5e1}
.sct tr:hover td{background:#f0f7ff}.sct .chip{display:inline-block;background:#fef3c7;border:1px solid #fcd34d;color:#92400e;border-radius:999px;padding:0 8px;margin:1px 3px 1px 0;font-size:.72rem;white-space:nowrap}
.sct details summary{cursor:pointer;color:var(--primary);font-weight:600}.sct details table td{padding:3px 10px;border-bottom:1px solid var(--s100)}.sct a{color:var(--primary);text-decoration:none;font-weight:600}.sct a:hover{text-decoration:underline}
.bhero .hm{display:flex;align-items:center;gap:18px}.bhero .hn{font-size:1.5rem;font-weight:800}
.bhero .ring{width:78px;height:78px;border-radius:50%;background:conic-gradient(#7fe0b6 calc(var(--p)*1%),rgba(255,255,255,.2) 0);display:grid;place-items:center;position:relative}
.bhero .ring:before{content:"";position:absolute;inset:9px;border-radius:50%;background:#1d2f84}.bhero .ring span{position:relative;font-weight:800;font-size:.95rem}
.bhero .hf{display:flex;justify-content:space-between;gap:10px;font-size:.78rem;flex-wrap:wrap}.bhero .hf b{color:#7fe0b6}.bhero .hf .neg{color:#ff9aa6}
.kpis{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(150px,1fr);gap:12px;overflow-x:auto;margin-top:14px;padding:2px 2px 8px}
.kpi{background:#fff;border-radius:18px;box-shadow:0 6px 20px rgba(22,37,107,.08);padding:14px 16px 12px;display:flex;flex-direction:column;justify-content:space-between;gap:8px;min-height:112px;transition:transform .15s}
.kpi:hover{transform:translateY(-2px)}.kpi .kl{font-size:.66rem;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#64748b;line-height:1.3;min-height:3.9em}
.kpi .kb{display:flex;align-items:center;justify-content:space-between;gap:8px}
.kpi .kv{font-size:1.8rem;font-weight:800;color:#0f172a;line-height:1}
.kpi .ki{width:34px;height:34px;flex:none;border-radius:10px;display:flex;align-items:center;justify-content:center;background:#eff6ff;color:#2563eb}
.kpi .ki svg{display:block}
.kpi.k-ok .kv{color:#047857}.kpi.k-ok .ki{background:#ecfdf5;color:#047857}.kpi.k-bad .kv{color:#b91c1c}.kpi.k-bad .ki{background:#fef2f2;color:#b91c1c}
.chart-card h3{margin:0 0 6px;font-size:.92rem;color:var(--s900)}.chart-card h3 small{font-weight:500;color:var(--s500);font-size:.74rem}
.chart{width:100%;height:330px}.chart .nochart{padding:40px 10px;color:var(--s500);text-align:center}
#cfb{display:none;align-items:center;gap:8px;margin:12px 0 0;font-size:.85rem;color:var(--s700)}
#cfb span{background:var(--primary-light);border:1px solid #bfdbfe;border-radius:999px;padding:4px 12px;font-weight:600}
#cfb button{border:1px solid var(--s200);background:#fff;border-radius:8px;padding:4px 10px;cursor:pointer;font-weight:600}
@media(max-width:1000px){.charts{grid-template-columns:1fr}}
.table-card{max-height:78vh;overflow:auto}
.t thead th,.sct th{position:sticky!important}
.t th.sk,.t td.sk,.sct th.sk,.sct td.sk{position:sticky!important;z-index:2;background:#fff;box-shadow:1px 0 0 var(--s200)}
.t tr:nth-child(even) td.sk{background:#fafbfc}.t tr:hover td.sk,.sct tr:hover td.sk{background:#f0f7ff}
.t th.sk,.sct th.sk{z-index:4;background:var(--s800)}.t thead tr.flt th.sk{background:#f1f5f9}
.sct th{position:sticky;top:0;z-index:3}.sct th.sk{z-index:5}
.dataTables_wrapper{font-size:.84rem;color:var(--s700)}
.dataTables_wrapper .dataTables_length,.dataTables_wrapper .dataTables_filter,.dataTables_wrapper .dataTables_info,.dataTables_wrapper .dataTables_paginate{margin:8px 0;color:var(--s500);font-weight:500}
.dataTables_wrapper .dataTables_filter input,.dataTables_wrapper .dataTables_length select{border:1.5px solid var(--s200);border-radius:8px;padding:5px 9px;outline:none;background:#fff}
.dataTables_wrapper .dataTables_filter input:focus{border-color:var(--primary)}
.dataTables_wrapper .dataTables_paginate .paginate_button{border-radius:8px !important;border:1px solid transparent !important;padding:4px 10px !important}
.dataTables_wrapper .dataTables_paginate .paginate_button.current{background:var(--primary) !important;color:#fff !important;border-color:var(--primary) !important}
.dataTables_wrapper .dataTables_paginate .paginate_button:hover{background:var(--primary-light) !important;color:var(--primary) !important;border-color:#bfdbfe !important}
table.dataTable.t thead th{border-bottom:none}table.dataTable.t.no-footer{border-bottom:1px solid var(--s200)}
.t thead tr.flt th{background:#f1f5f9;padding:6px 8px;border-bottom:2px solid var(--s200);text-transform:none;font-weight:500}
.msb{width:100%;min-width:72px;text-align:left;padding:4px 22px 4px 8px;border:1.5px solid var(--s200);border-radius:6px;background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M0 0l5 6 5-6z' fill='%2364748b'/%3E%3C/svg%3E") no-repeat right 8px center;font-size:.78rem;color:var(--s700);cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.msb.on{border-color:var(--primary);background-color:var(--primary-light);color:var(--primary);font-weight:600}
#msg{display:none;position:fixed;z-index:200;width:300px;background:#fff;border:1px solid var(--s200);border-radius:10px;box-shadow:0 10px 30px rgba(15,23,42,.2);padding:10px}
#msg .mss{width:100%;padding:6px 9px;border:1.5px solid var(--s200);border-radius:8px;font-size:.82rem;outline:none}#msg .mss:focus{border-color:var(--primary)}
#msg .msa{display:flex;gap:14px;margin:8px 2px 2px;font-size:.78rem}#msg .msa a{color:var(--primary);font-weight:600;text-decoration:none}
#msg .msl{max-height:260px;overflow-y:auto;margin-top:4px}
#msg .msl label{display:flex;gap:7px;align-items:center;padding:4px 4px;border-radius:6px;font-size:.8rem;color:var(--s700);cursor:pointer}
#msg .msl label:hover{background:var(--s50)}#msg .msl label .n{margin-left:auto;color:var(--s500);font-size:.74rem}
.t thead tr.flt select,.t thead tr.flt input{width:100%;min-width:72px;padding:4px 6px;background:#fff;border:1.5px solid var(--s200);border-radius:6px;font-size:.78rem;color:var(--s700);outline:none}
.t thead tr.flt select:focus,.t thead tr.flt input:focus{border-color:var(--primary)}
#fclr{border:1px solid var(--s200);background:#fff;border-radius:10px;padding:9px 14px;font-size:.84rem;font-weight:600;color:var(--s700);cursor:pointer}#fclr:hover{border-color:var(--primary);color:var(--primary)}
a.hist{display:inline-block;background:#eef2ff;border:1px solid #c7d2fe;color:#3730a3 !important;border-radius:8px;padding:2px 10px;font-weight:600;text-decoration:none;white-space:nowrap}
h2 small a.hist{font-size:.78rem}
a.rec{display:inline-block;background:#ecfdf5;border:1px solid #86efac;color:#166534 !important;border-radius:8px;padding:2px 10px;font-weight:600;text-decoration:none}
h2 small a.rec{font-size:.78rem}
#pb pre{background:var(--s900);color:#e2e8f0;border-radius:10px;padding:12px 14px;overflow:auto;max-height:46vh;font:12px/1.5 'JetBrains Mono',Consolas,monospace;white-space:pre}
#pb .btns{display:flex;gap:8px;margin:8px 0}#pb .btns button{border:1px solid var(--s200);background:#fff;border-radius:8px;padding:6px 14px;cursor:pointer;font-weight:600;color:var(--s700)}
#pb .btns button.primary{background:var(--primary);border-color:var(--primary);color:#fff}
#f{padding:9px 14px;width:360px;border:1.5px solid var(--s200);border-radius:10px;font-size:.88rem;outline:none}#f:focus{border-color:var(--primary)}
#pnl{position:fixed;top:0;right:-640px;width:620px;max-width:96vw;height:100vh;background:#fff;box-shadow:-8px 0 30px rgba(15,23,42,.18);transition:right .25s;z-index:50;display:flex;flex-direction:column}
#pnl.open{right:0}
#ph{display:flex;align-items:center;gap:10px;padding:16px 20px;border-bottom:1px solid var(--s200);background:var(--s50)}
#pt{flex:1;font-weight:700;color:var(--s900);font-size:1.02rem}
#ph button{border:1px solid var(--s200);background:#fff;border-radius:8px;padding:6px 12px;cursor:pointer;font-weight:600;color:var(--s700)}
#pb{padding:16px 20px;overflow-y:auto;font-size:.86rem;color:var(--s700)}
#pb h4{margin:18px 0 6px;font-size:.74rem;text-transform:uppercase;letter-spacing:.05em;color:var(--s500)}
#pb .kv{display:grid;grid-template-columns:170px 1fr;gap:6px 12px}#pb .kv b{color:var(--s500);font-weight:600}
#pb a{color:var(--primary);text-decoration:none;font-weight:600}#pb a:hover{text-decoration:underline}
#pb .li{padding:8px 0;border-bottom:1px solid var(--s100);display:flex;gap:10px;align-items:center;justify-content:space-between}
#pb ul{margin:4px 0;padding-left:18px}#pb li{margin:3px 0;word-break:break-all}
#selbar{display:none;position:fixed;left:24px;bottom:24px;z-index:60;align-items:center;gap:16px;background:#0f172a;color:#fff;border-radius:16px;padding:12px 18px;box-shadow:0 12px 34px rgba(15,23,42,.45);font-size:.9rem}
#selbar .selmsg b{font-size:1.25rem;color:#fbbf24;margin-right:4px}
#selbar a{color:#cbd5e1;font-size:.8rem}
.rfb{border:0;background:linear-gradient(135deg,#f97316,#ef4444);color:#fff;border-radius:12px;padding:12px 22px;font-size:1rem;font-weight:800;cursor:pointer;box-shadow:0 6px 16px rgba(239,68,68,.45);animation:rfpulse 2s infinite}
.rfb:hover{filter:brightness(1.1);transform:translateY(-1px)}
@keyframes rfpulse{0%{box-shadow:0 0 0 0 rgba(249,115,22,.6)}70%{box-shadow:0 0 0 14px rgba(249,115,22,0)}100%{box-shadow:0 0 0 0 rgba(249,115,22,0)}}
#pb .rfip{border:1px solid var(--s200);border-radius:10px;padding:8px 12px;margin:8px 0}
#pb .rfip input[type=text],#pb .rfform input[type=text],#pb .rfform select{border:1.5px solid var(--s200);border-radius:6px;padding:4px 7px;font-size:.84rem;max-width:100%}
#pb .rfip label{display:inline-block;margin:2px 10px 2px 0;font-weight:400}
#pb .rfscroll{overflow-x:auto}#pb .rfscroll table{min-width:520px}
#pb .rferr{color:#9f1239;font-weight:600;margin-top:8px}#pb .rfok{color:#166534;font-weight:600;margin-top:8px}
#pb .bdiff{border:1px solid var(--s200);border-radius:8px;max-height:280px;overflow:auto;font:12px/1.55 Consolas,'JetBrains Mono',monospace;white-space:pre;background:#fff}
#pb .bdiff .dl{padding:0 10px}#pb .dl-add{background:#dcfce7;color:#166534}#pb .dl-del{background:#fee2e2;color:#991b1b}#pb .dl-ctx{color:#64748b}
#pb .dl-add b{background:#86efac;color:#14532d;border-radius:3px}#pb .dl-del b{background:#fca5a5;color:#7f1d1d;border-radius:3px}
#pb .dl-skip{color:#94a3b8;background:#f8fafc;font-style:italic;padding:0 10px}
input.sel{cursor:pointer;width:16px;height:16px}
#pb .rel p{white-space:pre-line;margin:6px 0}
"""
    js = """
var D=__D__,L=__L__,prev=null;
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function a(u,t){return u?'<a href="'+esc(u)+'" target="_blank">'+esc(t||u)+'</a>':esc(t||'-')}
function bc(s){s=String(s);return /^(OK|RELEASED)/.test(s)?'ok':/^(MISSING|NO |OLDER|STALE|EXTRA|MISMATCH|WRONG|NOT |\\d)/.test(s)?'bad':'warn'}
function bd(s){return '<span class="bd bd-'+bc(s)+'">'+esc(s)+'</span>'}
var PS=[],pmode='reset';      /* history of the panel: what was shown before, restored by the Back button. A click INSIDE the panel adds a step, a click on the page starts a new history */
function show(t,h,back){
  var pt=document.getElementById('pt'),pb=document.getElementById('pb'),pn=document.getElementById('pnl');
  if(pn.className==='open'&&pmode==='push'&&pb.innerHTML)PS.push({t:pt.innerHTML,b:pb.innerHTML});else if(pn.className!=='open'||pmode==='reset')PS=[];
  pmode='reset';
  pt.innerHTML=t;
  pb.innerHTML=(PS.length?'<p><a href="#" class="bk2">&larr; Back</a></p>':(back?'<p><a href="#" class="bk">&larr; back to the list</a></p>':''))+h;
  pb.scrollTop=0;pn.className='open';
}
function ipPanel(k,back){
  var x=D[k];if(!x)return;
  var h='<div class="kv"><b>Hierarchy</b><span>'+esc(x.hier)+' &nbsp; <a href="/Chip_Explorer.html#mod='+encodeURIComponent(x.m)+'" target="_blank" rel="noopener">Open in Chip Explorer</a></span><b>Hier lead</b><span>'+esc(x.hlead||'-')+'</span><b>Function team</b><span>'+esc(x.team||'-')+'</span><b>Receptionist</b><span>'+esc(x.receptionist||'-')+'</span><b>Function leader</b><span>'+esc(x.leader||'-')+'</span><b>BOM location</b><span>'+esc(x.loc)+'</span>'+
   '<b>IP BOM</b><span>'+(x.url?a(x.url)+' ('+esc(x.rev)+') <a href="#" class="bed" data-k="'+esc(k)+'">Edit</a>':'<span class="bd bd-bad">not released</span>')+'</span>'+
   '<b>Hierarchy BOM</b><span>'+(x.hurl?a(x.hurl)+' ('+esc(x.hrev)+')':'not found')+'</span>'+
   '<b>Revision in hier BOM</b><span>'+esc(x.rev_in)+'</span><b>In hier BOM</b><span>'+bd(x.in_st)+'</span>'+
   '<b>Hier BOM in project BOM</b><span>'+bd(x.pst)+'</span><b>SOCTAG (latest)</b><span>'+(x.trace?esc(x.trace.tag)+' ('+a(x.trace.url,'#'+x.trace.id)+')':'-')+'</span><b>DFT spec</b><span>'+dftHtml(x)+'</span><b>IP BOM files</b><span>'+esc(x.files)+'</span></div>';
  h+='<h4>Problems</h4>'+(x.probs.length?'<ul>'+x.probs.map(function(p){return '<li>'+bd(p)+'</li>'}).join('')+'</ul>':'<p>'+bd('OK')+' nothing to fix</p>');
  if(x.bad_files.length)h+='<h4>BOM files with a problem ('+x.bad_files.length+')</h4><ul>'+x.bad_files.map(function(f){return '<li>'+a(f.url,f.path)+'<br>listed '+esc(f.listed)+', SVN '+esc(f.svn)+' '+bd(f.status)+'</li>'}).join('')+'</ul>';
  h+='<h4>IP release tickets</h4>'+(x.tickets.length?'<ul>'+x.tickets.map(function(t){return '<li>'+a(t.url,'#'+t.id)+' '+esc(t.status)+' &mdash; '+esc(t.subject)+'</li>'}).join('')+'</ul>':'<p>none found in this run</p>');
  h+=thistHtml(x,false);
  h+=relBlock(x,k);
  show(esc(x.m)+' '+bd(x.status),h,back);
  if(x.rel&&document.getElementById('rss'))relSum(k);
}
function dftHtml(x){      /* the DFT spec file(s) of the IP BOM (a path with DFTSPEC), their listed revision, and whether the last released change touched them */
  var d=x.dft;if(!d||!d.files||!d.files.length)return (d&&d.chg&&d.chg.removed&&d.chg.removed.length)?'<span class="bd bd-bad">removed in the last released change</span> '+d.chg.removed.map(esc).join(', '):'- (the IP BOM lists no DFTSPEC file)';
  var h=d.files.map(function(f){return fileLink(x,f[0],f[1]==='HEAD'?null:f[1])+' '+(f[1]==='HEAD'?'HEAD':'r'+esc(f[1]))}).join('<br>');
  var c=d.chg||{};
  if(c.changed&&c.changed.length)h+='<br><span class="bd bd-warn">changed in the last released change</span> '+c.changed.map(function(q){return esc((q[1]==null?'HEAD':'r'+q[1])+' -> '+(q[2]==null?'HEAD':'r'+q[2]))}).join(', ');
  else if(c.added&&c.added.length)h+='<br><span class="bd bd-warn">added in the last released change</span>';
  return h;
}
function rvl(x,n){return x.url?a(x.url+'?p='+n,'r'+n):'r'+esc(n)}      /* an SVN revision of the IP BOM as a link to that revision */
function fileLink(x,p,rv){return x.root?a(x.root+'/'+p+(rv!=null?'?p='+rv:''),p):esc(p)}
function chgTag(e){return e.rel?'<span class="bd bd-'+e.cls+'">'+esc(e.rel)+'</span>'+(e.turl?' '+a(e.turl,'#'+e.tid)+(e.tstatus?' <span class="meta">'+esc(e.tstatus)+'</span>':''):''):''}
function cpHtml(e){      /* change points of a row of the change log: what the release ticket says was updated (flags answered YES, design updates, bugs), else the file counts */
  var p=[],c=e.cp||{};
  if(e.flags&&e.flags.length)p.push(e.flags.map(function(f){return '<span class="bd bd-warn" style="margin:1px 2px 1px 0">'+esc(f)+'</span>'}).join(''));
  if(c.sum)p.push(esc(c.sum));
  if(c.fixed&&c.fixed!=='NA')p.push('<b>bugs fixed:</b> '+esc(c.fixed));
  if(c.open&&c.open!=='NA')p.push('<b>bugs open:</b> '+esc(c.open));
  if(!p.length&&e.na!==undefined)p.push(e.na+' added, '+e.nr+' removed, '+e.nc+' changed');
  return p.join('<br>')||'-'
}
function chgHtml(x){      /* the change log of the IP BOM as a table in the panel, newest first; a click on a row opens the files and commits of that change */
  var c=x.chg||[];if(!c.length)return '';
  var cn=function(e,k){return e[k]!==undefined?e[k]:((e.first||e.pending)?'-':'?')};
  var h='<h4>Change log of the IP BOM <span class="meta">(click a row for the files and commits)</span></h4><table class="t" style="width:100%"><thead><tr><th>Date</th><th>Revisions</th><th>SOCTAG</th><th>Release</th><th>Change points</th><th>Added</th><th>Removed</th><th>Changed</th><th>Updated</th></tr></thead><tbody>';
  c.slice().reverse().forEach(function(e){
    h+='<tr class="cr" style="cursor:pointer"><td>'+(e.date?esc(e.date):'-')+'</td><td>'+(e.frm!=null?rvl(x,e.frm)+' &rarr; ':'')+'<b>'+rvl(x,e.to)+'</b>'+(e.first?' (first)':'')+'</td><td>'+(e.soctag?esc(e.soctag)+(e.soctagbad?' <span class="bd bd-bad">format?</span>':''):'-')+'</td><td>'+chgTag(e)+'</td><td>'+cpHtml(e)+'</td><td>'+cn(e,'na')+'</td><td>'+cn(e,'nr')+'</td><td>'+cn(e,'nc')+'</td><td>'+esc((e.flags||[]).join(', ')||'-')+'</td></tr>'+
      '<tr class="cd" style="display:none"><td colspan="9">'+chgDetail(x,e)+'</td></tr>';
  });
  return h+'</tbody></table>';
}
document.addEventListener('click',function(ev){var r=ev.target.closest&&ev.target.closest('tr.cr');if(r&&!ev.target.closest('a')){var n=r.nextElementSibling;if(n)n.style.display=n.style.display==='none'?'':'none'}});
function chgDetail(x,e){      /* what one recorded change contains */
  var h='';
  {
    if(e.first)h+='<p class="meta">First release seen: there is nothing to compare it with.</p>';
    else if(e.pending)h+='<p class="meta">Not released yet, so it is not compared. This line is the latest revision seen: it is replaced when a newer revision appears, and compared and kept when a release ticket covers it.</p>';
    else if(e.err)h+='<p class="meta">'+esc(e.err)+'</p>';
    else if(e.na===undefined)h+='<p class="meta">Not compared yet (the limit --bom_diff_max was reached: it follows in the next run).</p>';
    else{
      h+='<p><span class="bd bd-'+(e.na?'warn':'ok')+'">'+e.na+' added</span> <span class="bd bd-'+(e.nr?'bad':'ok')+'">'+e.nr+' removed</span> <span class="bd bd-'+(e.nc?'warn':'ok')+'">'+e.nc+' with another revision</span> <span class="meta">'+e.same+' unchanged'+(e.head?', '+e.head+' listed as HEAD (cannot be compared)':'')+'</span></p>';
      if(e.added.length)h+='<p><b>Added</b></p><ul>'+e.added.map(function(p){return '<li>'+fileLink(x,p,null)+'</li>'}).join('')+'</ul>';
      if(e.removed.length)h+='<p><b>Removed</b></p><ul>'+e.removed.map(function(p){return '<li>'+esc(p)+'</li>'}).join('')+'</ul>';
      if(e.changed.length)h+='<p><b>Revision changed</b></p><ul>'+e.changed.map(function(q){
        var o=q[1]==null?'HEAD':'r'+q[1],n=q[2]==null?'HEAD':'r'+q[2];
        return '<li>'+fileLink(x,q[0],q[2])+'<br>'+esc(o)+' &rarr; '+esc(n)+(q[3]&&q[3].length?'<br>'+q[3].map(function(l){return '<span class="meta">r'+l.rev+' '+esc(l.author)+' '+esc(l.date)+': '+esc(l.msg)+'</span>'}).join('<br>'):'')+'</li>'}).join('')+'</ul>';
    }
    var dc=e.dft||{};
    if(dc.changed&&dc.changed.length)h+='<p><span class="bd bd-warn">DFT spec changed</span> '+dc.changed.map(function(q){return esc(q[0]+': '+(q[1]==null?'HEAD':'r'+q[1])+' -> '+(q[2]==null?'HEAD':'r'+q[2]))}).join('; ')+'</p>';
    if(dc.added&&dc.added.length)h+='<p><span class="bd bd-warn">DFT spec added</span> '+dc.added.map(esc).join(', ')+'</p>';
    if(dc.removed&&dc.removed.length)h+='<p><span class="bd bd-bad">DFT spec removed</span> '+dc.removed.map(esc).join(', ')+'</p>';
    if(e.flags&&e.flags.length)h+='<p><b>Release ticket says updated:</b> '+esc(e.flags.join(', '))+'</p>';
  }
  return h;
}
function relSum(k){      /* summary of the updates of the official releases between two chosen releases (flags: YES if any release says YES) */
  var x=D[k],of=x.rel.list.filter(function(t){return t.official}),box=document.getElementById('rss');
  var fi=+document.getElementById('rsf').value,ti=+document.getElementById('rst').value;
  if(fi<=ti){box.innerHTML='<p class="meta">Choose a "from" release that is older than the "to" release.</p>';return}
  var ts=of.slice(ti,fi),fl={},sm=[];
  ts.forEach(function(t){
    t.flags.forEach(function(f){if(f[1]==='YES')fl[f[0]]='YES';else if(!(f[0] in fl))fl[f[0]]=f[1]});
    if(t.summary)sm.push('#'+t.id+' (r'+t.rev+'): '+t.summary);
    if(t.other)sm.push('#'+t.id+' other update: '+t.other);
    if(t.fixed&&!/^none/i.test(t.fixed))sm.push('#'+t.id+' bugs fixed: '+t.fixed);
  });
  box.innerHTML='<p>'+ts.length+' official release'+(ts.length===1?'':'s')+': '+ts.map(function(t){return a(t.url,'#'+t.id)+' r'+t.rev}).join(', ')+'</p>'+
    '<div>'+Object.keys(fl).map(function(n){return '<span class="bd bd-'+(fl[n]==='YES'?'warn':'ok')+'" style="margin:2px 4px 2px 0">'+esc(n)+': '+esc(fl[n])+'</span>'}).join('')+'</div>'+
    (sm.length?sm.map(function(s){return '<p>'+esc(s)+'</p>'}).join(''):'<p class="meta">no design update text in these tickets</p>');
}
document.addEventListener('change',function(e){var s=e.target;if(s&&s.classList&&s.classList.contains('rrg'))relSum(s.getAttribute('data-k'))});
function relBlock(x,k){      /* IP release tickets of this IP BOM and what each official release updated */
  var r=x.rel;
  if(!r)return chgHtml(x)+'<h4>Official releases</h4><p class="meta">not checked (needs --ip_release_sum and --bom_release yes)</p>';
  var h='<h4>Official releases (IP release ticket Closed / Approved&amp;Closed)</h4><p>'+
    (r.st==='OK'?'<span class="bd bd-ok">OK: the IP BOM revision '+esc(x.rev)+' is covered by a release ticket</span>':
     r.st==='NEVER'?'<span class="bd bd-warn">never released: no IP release ticket lists this BOM file</span>':
     r.st==='PROGRESS'?'<span class="bd bd-warn">release in progress: the ticket is not closed yet</span>':
     '<span class="bd bd-bad">NOT RELEASED: no IP release ticket covers the revision '+esc(x.rev)+'</span>'+(r.list.some(function(t){return t.official})?'':' <span class="meta">(no official ticket lists this BOM file at all)</span>'))+'</p>';
  if(r.nrej)h+='<p><span class="bd bd-bad">'+r.nrej+' rejected</span> release ticket(s) (aborted or stopped: the 1st hier lead refused them) are listed below; they never count as a release</p>';
  h+=chgHtml(x);
  var of=r.list.filter(function(t){return t.official});
  if(of.length>=2){      /* summary between any two official releases */
    var opt=function(sel){return of.map(function(t,i){return '<option value="'+i+'"'+(i===sel?' selected':'')+'>#'+esc(t.id)+' r'+t.rev+(t.relnum?' v'+esc(t.relnum):'')+'</option>'}).join('')};
    h+='<h4>Summary of the updates between two official releases</h4><p>After release <select class="rrg" id="rsf" data-k="'+esc(k)+'">'+opt(1)+'</select> up to and including <select class="rrg" id="rst" data-k="'+esc(k)+'">'+opt(0)+'</select></p><div class="rel" id="rss" style="border:1px solid var(--s200);border-radius:10px;padding:10px 12px"></div>';
  }
  var first=true;
  r.list.forEach(function(t){
    var lab=t.official?(first?'<span class="bd bd-ok">latest official</span>':'<span class="bd bd-ok">official</span>'):(t.rejected?'<span class="bd bd-bad" title="the 1st hier lead refused this release">rejected (aborted / stopped)</span>':'<span class="bd bd-warn">not closed yet</span>');
    if(t.official)first=false;
    var rv=t.rev!=null?(x.url?a(x.url+'?p='+t.rev,'r'+t.rev):'r'+t.rev):'no revision';
    h+='<div class="rel" style="border:1px solid var(--s200);border-radius:10px;padding:10px 12px;margin:8px 0"><p style="margin:0 0 6px">'+a(t.url,'#'+t.id)+' '+esc(t.status)+' '+lab+'<br>BOM file version <b>'+rv+'</b>'+
      (t.revurl?' ('+a(t.revurl,'commit')+')':'')+(t.relnum?' &middot; IP release number <b>'+esc(t.relnum)+'</b>':'')+(t.designer?' &middot; designer '+esc(t.designer):'')+(t.trace?' &middot; SOCTAG <b>'+esc(t.trace)+(t.tracebad?' <span class="bd bd-bad">format?</span>':'')+'</b>':'')+'</p>';
    if(t.flags.length)h+='<div>'+t.flags.map(function(f){return '<span class="bd bd-'+(f[1]==='YES'?'warn':'ok')+'" style="margin:2px 4px 2px 0">'+esc(f[0])+': '+esc(f[1])+'</span>'}).join('')+'</div>';
    if(t.summary)h+='<p><b>Design updates:</b> '+esc(t.summary)+'</p>';
    if(t.fixed)h+='<p><b>Design bugs fixed:</b> '+esc(t.fixed)+'</p>';
    if(t.open)h+='<p><b>Design bugs open:</b> '+esc(t.open)+'</p>';
    if(t.ut)h+='<p><b>UT verification:</b> '+esc(t.ut)+'</p>';
    if(t.other)h+='<p><b>Other update:</b> '+esc(t.other)+'</p>';
    h+='</div>';
  });
  return h;
}
function fixTix(x,kind){      /* the release tickets to open to fix it: no SOCTAG / bad SOCTAG = the official tickets, rejected = the rejected tickets */
  var ts=((x.rel&&x.rel.list)||[]).filter(function(t){return kind==='rej'?t.rejected:(kind==='nosoc'||(kind==='badsoc'&&t.tracebad))&&t.official});
  if(kind!=='rej'&&kind!=='nosoc'&&kind!=='badsoc')return '';
  return ts.length?'<br>'+ts.slice(0,6).map(function(t){return a(t.url,'#'+t.id)+(t.trace?' <span class="meta">'+esc(t.trace)+'</span>':'')+' <span class="meta">'+esc(t.status)+'</span>'}).join(' &middot; '):'';
}
function listPanel(id){
  var l=L[id];if(!l)return;prev=id;var kd=String(id).split(':').pop();
  show(l.t,l.k.length?l.k.map(function(k){var x=D[k];return '<div class="li"><span><a href="#" class="ipl" data-k="'+esc(k)+'">'+esc(x.m)+'</a>'+(x.receptionist?' <span class="meta">'+esc(x.receptionist)+'</span>':'')+'<br>'+
    (x.url?a(x.url,'IP BOM '+x.rev):'<span style="color:#9f1239">no IP BOM</span>')+relTag(x)+fixTix(x,kd)+(x.dft&&x.dft.txt?'<br>DFT spec '+esc(x.dft.txt):'')+'</span><span>'+bd(x.status)+'</span></div>'}).join(''):'<p>none</p>');
}
function relTag(x){      /* release ticket state of an IP in a list: badge + the last official ticket */
  var r=x.rel;if(!r)return '';
  var t=r.list.filter(function(t){return t.official})[0];
  return '<br>'+(r.st==='OK'?'<span class="bd bd-ok">release ticket ok</span>':r.st==='NEVER'?'<span class="bd bd-warn">never released</span>':r.st==='PROGRESS'?'<span class="bd bd-warn">release in progress</span>':'<span class="bd bd-bad">no release ticket for '+esc(x.rev)+'</span>')+
    (t?' last official '+a(t.url,'#'+t.id)+' r'+esc(t.rev)+(t.relnum?' v'+esc(t.relnum):''):'');
}
document.addEventListener('click',function(e){
  pmode=e.target.closest('#pnl')?'push':'reset';
  if(e.target.closest('a.bk2')){e.preventDefault();var ps=PS.pop();if(ps){document.getElementById('pt').innerHTML=ps.t;document.getElementById('pb').innerHTML=ps.b;document.getElementById('pb').scrollTop=0}return}
  var be=e.target.closest('a.bed');if(be){e.preventDefault();var bk=be.getAttribute('data-k'),br=REC[be.getAttribute('data-r')||''],bx=bk?D[bk]:null;bomEdit(bx?bx.url:(br&&br.url),bx?(bx.file||bx.url.split('/').pop()):(br&&br.file),br?br.text:'',br?(br.otext||''):'');return}
  var hs=e.target.closest('a.hist');if(hs){e.preventDefault();histPanel(hs.getAttribute('data-k'));return}
  var rs=e.target.closest('a.rsw');if(rs){e.preventDefault();recPanel(rs.getAttribute('data-r'),rs.getAttribute('data-o')==='1');return}
  var rc=e.target.closest('a.rec');if(rc){e.preventDefault();recPanel(rc.getAttribute('data-r'));return}
  var c=e.target.closest('a.cnt');if(c){e.preventDefault();listPanel(c.getAttribute('data-l'));return}
  var i=e.target.closest('a.ipl');if(i){e.preventDefault();ipPanel(i.getAttribute('data-k'),true);return}
  if(e.target.closest('a.bk')){e.preventDefault();listPanel(prev);return}
  if(e.target.closest('#pnl'))return;
  if(e.target.closest('a')||e.target.closest('input'))return;
  var tr=e.target.closest('tr[data-ip]');if(tr){prev=null;ipPanel(tr.getAttribute('data-ip'),false);return}
  var hr=e.target.closest('tr[data-hp]');if(hr){prev=null;hierPanel(hr.getAttribute('data-hp'))}
});
document.addEventListener('change',function(e){      /* switcher of the IP BOM revision column of the IPs table: latest <-> last official */
  var r=e.target,sw=r.closest&&r.closest('.rvsw');if(!sw)return;
  var t=document.getElementById(sw.getAttribute('data-t'));if(!t)return;
  var m=r.value,ths=t.tHead.rows[0].cells,ix=-1;for(var i=0;i<ths.length;i++)if(ths[i].textContent.indexOf('IP BOM revision')===0)ix=i;
  if(ix<0)return;ths[ix].textContent='IP BOM revision ('+(m==='o'?'last official':'latest')+')';
  [].forEach.call(t.tBodies[0].rows,function(tr){var s=tr.cells[ix]&&tr.cells[ix].querySelector('.rvc');if(s)s.innerHTML=s.getAttribute(m==='o'?'data-o':'data-l')})
});
document.getElementById('px').onclick=function(){document.getElementById('pnl').className=''};
document.addEventListener('keydown',function(e){if(e.key==='Escape')document.getElementById('pnl').className=''});
var CH=__CH__,CATS=__CATS__,REC=__REC__,H=__H__,HU=__HU__,CF=null;
function histPanel(k){
  var nm=k.split('|'),kind={ip:'IP BOM',hier:'Hierarchy BOM',proj:'Project BOM'}[nm[1]]||'BOM';
  show(esc(nm[2]||k)+' &mdash; '+kind+' history',histBody(k),false);
}
function hierPanel(id){      /* same idea as the IP panel: everything about one hierarchy BOM */
  var x=D[id];if(!x)return;
  var h='<div class="kv"><b>Hierarchy BOM</b><span>'+(x.url?a(x.url,x.file)+' ('+esc(x.rev)+') <a href="#" class="bed" data-k="'+esc(id)+'" data-r="'+esc(x.rid)+'">Edit</a>':'<span class="bd bd-bad">not found in SVN</span>')+'</span>'+
    '<b>Problems</b><span>'+(x.probs&&x.probs.length?x.probs.map(function(p){return '<span class="bd bd-bad" style="white-space:normal;margin:2px 0">'+esc(p)+'</span>'}).join('<br>'):bd('OK'))+'</span><b>In project BOM</b><span>'+bd(x.pst)+'</span><b>Last clean revision</b><span>'+esc(x.lastclean)+'</span>'+
    '<b>IP problems</b><span>'+((x.ipst&&x.ipst.length)?x.ipst.map(function(s){return '<a href="#" class="cnt bd bd-'+s[3]+'" data-l="'+esc(s[0])+'" title="click to list these IPs" style="margin:2px 4px 2px 0;text-decoration:none">'+esc(s[1])+' <b>'+s[2]+'</b></a>'}).join(' '):'-')+'</span>'+
    '<b>Extra entries</b><span>'+esc(x.extra||'-')+'</span><b>SOCTAG (latest)</b><span>'+(x.trace?esc(x.trace.tag)+' ('+a(x.trace.url,'#'+x.trace.id)+', '+esc(x.trace.ip)+')':'-')+'</span><b>Hier lead</b><span>'+esc(x.hlead||'-')+'</span></div>';
  h+=socLogHtml(x);
  h+=thistHtml(x,true);
  h+='<h4>IPs of this hierarchy (click to list them)</h4><ul>'+x.lists.map(function(l){return '<li><a href="#" class="cnt" data-l="'+esc(l[0])+'">'+esc(l[1])+'</a> ('+l[2]+')</li>'}).join('')+'</ul>';
  if(x.xlist&&x.xlist.length)h+='<h4>IPs named by release checklists</h4><p class="meta">The master module list does not put these IPs in '+esc(x.m)+', but the checklist of their release tickets names it as impacted. They are accepted in the hier BOM and added to the recommended BOM (official-only: when '+esc(x.m)+' ticked its checklist item). Please add them to the master module list.</p><ul>'+x.xlist.map(function(n){return '<li>'+esc(n)+'</li>'}).join('')+'</ul>';
  h+='<h4>Recommended BOM</h4><p><a href="#" class="rec" data-r="'+esc(x.rid)+'">'+esc(x.rec)+'</a></p>';
  h+=hierChgHtml(x);
  h+='<h4>Clean / dirty history of this hierarchy BOM</h4>'+histBody(x.hk);
  show(esc(x.m)+' '+bd(x.status),h,false);
}
function socLogHtml(x){      /* SOCTAG of a hierarchy: when its latest (highest) SOCTAG moved up, and the SOCTAG accepted in the hier BOM over time */
  var l=x.soclog||[],s=x.sochist||[],h='';
  if(s.length)h+='<h4>SOCTAG accepted in the hier BOM <span class="meta">(IPs per SOCTAG at the revision listed in the hier BOM; recorded when it changes)</span></h4><table class="t" style="width:100%"><thead><tr><th>Date</th><th>IPs per SOCTAG</th></tr></thead><tbody>'+
    s.slice().reverse().map(function(e){return '<tr><td>'+esc(e.d)+'</td><td>'+Object.keys(e.k).sort().reverse().map(function(t){return esc(t)+': <b>'+e.k[t]+'</b>'}).join(' &middot; ')+'</td></tr>'}).join('')+'</tbody></table>';
  return h;
}
function thistHtml(x,withIp){      /* history of the SOCTAG (SOC RTL version): one row per release ticket that has a tag, newest ticket first */
  var l=x.thist||[];if(!l.length)return '';
  return '<h4>SOCTAG history</h4><table class="t" style="width:100%"><thead><tr><th>Release ticket</th>'+(withIp?'<th>IP</th>':'')+'<th>SOCTAG</th><th>BOM rev</th><th>State</th></tr></thead><tbody>'+
    l.map(function(e){return '<tr><td>'+a(e.url,'#'+e.id)+'</td>'+(withIp?'<td>'+esc(e.ip)+'</td>':'')+'<td>'+esc(e.tag)+'</td><td>'+(e.rev!=null?(withIp?'r'+esc(e.rev):rvl(x,e.rev)):'-')+'</td><td>'+(e.official?'<span class="bd bd-ok">closed</span>':e.rejected?'<span class="bd bd-bad">rejected</span>':'<span class="bd bd-warn">not closed yet</span>')+'</td></tr>'}).join('')+'</tbody></table>';
}
function hsoc(x,n){      /* SOCTAG recorded for the clean / dirty period that contains revision n of the hier BOM (empty before it was recorded) */
  var l=H[x.hk]||[];for(var i=0;i<l.length;i++){var e=l[i],t=e.to!=null?e.to:e.rev;if(+e.rev<=+n&&+n<=+t)return e.soc||''}return ''
}
function hierChgHtml(x){      /* change log of a hierarchy BOM (every revision of it is official): a table, a click on a row opens its details */
  var c=x.chg||[];if(!c.length)return '';
  var cn=function(e,k){return e[k]!==undefined?e[k]:(e.first?'-':'?')};
  var rl=function(n){return x.url?a(x.url+'?p='+n,'r'+n):'r'+n};
  var h='<h4>Change log of this hierarchy BOM <span class="meta">(click a row for the details)</span></h4><table class="t" style="width:100%"><thead><tr><th>Date</th><th>Revisions</th><th>SOCTAG</th><th>Commit</th><th>IPs added</th><th>IPs removed</th><th>IP revisions changed</th></tr></thead><tbody>';
  c.slice().reverse().forEach(function(e){
    var cm=(e.commits&&e.commits[0])?e.commits[0]:null;
    h+='<tr class="cr" style="cursor:pointer"><td>'+esc(e.date||'-')+'</td><td>'+(e.frm!=null?rl(e.frm)+' &rarr; ':'')+'<b>'+rl(e.to)+'</b></td><td>'+esc(hsoc(x,e.to)||'-')+'</td><td>'+(cm?esc(cm.author)+': '+esc(cm.msg):'-')+'</td><td>'+cn(e,'na')+'</td><td>'+cn(e,'nr')+'</td><td>'+cn(e,'nc')+'</td></tr>'+
      '<tr class="cd" style="display:none"><td colspan="7">'+hierChgDetail(e)+'</td></tr>';
  });
  return h+'</tbody></table>';
}
function hierChgDetail(e){
  if(e.first)return '<p class="meta">First revision seen: there is nothing to compare it with.</p>';
  if(e.err)return '<p class="meta">'+esc(e.err)+'</p>';
  if(e.na===undefined)return '<p class="meta">Not compared yet (it follows in the next run).</p>';
  var h='<p><span class="bd bd-'+(e.na?'warn':'ok')+'">'+e.na+' added</span> <span class="bd bd-'+(e.nr?'bad':'ok')+'">'+e.nr+' removed</span> <span class="bd bd-'+(e.nc?'warn':'ok')+'">'+e.nc+' with another revision</span> <span class="meta">'+e.same+' unchanged</span></p>';
  if(e.added.length)h+='<p><b>IPs added</b></p><ul>'+e.added.map(function(n){return '<li>'+esc(n)+'</li>'}).join('')+'</ul>';
  if(e.removed.length)h+='<p><b>IPs removed</b></p><ul>'+e.removed.map(function(n){return '<li>'+esc(n)+'</li>'}).join('')+'</ul>';
  if(e.changed.length)h+='<p><b>IP revision changed</b></p><ul>'+e.changed.map(function(q){return '<li>'+esc(q[0])+': '+esc(q[1]==null?'HEAD':'r'+q[1])+' &rarr; '+esc(q[2]==null?'HEAD':'r'+q[2])+'</li>'}).join('')+'</ul>';
  if(e.commits&&e.commits.length)h+='<p><b>Commits</b></p><ul>'+e.commits.map(function(l){return '<li><span class="meta">r'+l.rev+' '+esc(l.author)+' '+esc(l.date)+': '+esc(l.msg)+'</span></li>'}).join('')+'</ul>';
  return h;
}
function histBody(k){
  var l=H[k]||[],nm=k.split('|');
  var cl=l.filter(function(e){return e.clean}),last=cl.length?cl[cl.length-1]:null,cur=l.length?l[l.length-1]:null;
  var base=HU[k]||'';       // every revision is a link: it opens that revision of the BOM file in SVN
  var rl=function(n){return base?a(base+'?p='+encodeURIComponent(n),'r'+n):'r'+esc(n)};
  var rv=function(e){return rl(e.rev)+(e.to!=null&&e.to!==e.rev?' - '+rl(e.to):'')};
  var h='<p>'+(last?'Last clean revision: <b>'+rl(last.to!=null?last.to:last.rev)+'</b> '+(last===cur?'<span class="bd bd-ok">current</span>':'(clean until '+esc(last.last)+')'):'<span class="bd bd-bad">no clean revision recorded yet</span>')+'</p>';
  h+='<p class="meta">Clean = no error. A line is added only when the verdict changes (clean to dirty, or dirty to clean), for example r1 clean, r2 dirty, r10 clean; while it stays the same the line is updated with the newest revision (r2 - r9). The dates are the first and the last run of that period. History starts at the first run after this feature was added.</p>';
  h+='<table class="t" style="width:100%"><thead><tr><th>Revisions</th><th>SOCTAG</th><th>Verdict</th><th>First seen</th><th>Last seen</th><th>Errors</th></tr></thead><tbody>'+
    l.slice().reverse().map(function(e){return '<tr><td><b>'+rv(e)+'</b></td><td>'+esc(e.soc||'-')+'</td><td>'+(e.clean?'<span class="bd bd-ok">CLEAN</span>':'<span class="bd bd-bad">errors</span>')+'</td><td>'+esc(e.first)+'</td><td>'+esc(e.last)+'</td><td>'+(e.clean?'-':esc(e.n_err)+(e.why?' - '+esc(e.why):''))+'</td></tr>'}).join('')+'</tbody></table>';
  return h;
}
function bomDiffHtml(a,b){      /* coloured line diff of a BOM file: green = added / new value, red = removed / old value; unchanged lines are folded except 2 around each change */
  var NL=String.fromCharCode(10),CR=String.fromCharCode(13);
  var A=String(a).split(NL).map(function(l){return l.split(CR).join('')}),B=String(b).split(NL).map(function(l){return l.split(CR).join('')});
  while(A.length&&A[A.length-1]==='')A.pop();
  while(B.length&&B[B.length-1]==='')B.pop();
  var n=A.length,m=B.length,L=[],i,j;
  if(n*m>1500000)return '<p class="meta">The file is too large to show the changes.</p>';
  for(i=0;i<=n;i++){var row=[];for(j=0;j<=m;j++)row.push(0);L.push(row)}
  for(i=n-1;i>=0;i--)for(j=m-1;j>=0;j--)L[i][j]=A[i]===B[j]?L[i+1][j+1]+1:Math.max(L[i+1][j],L[i][j+1]);
  var o=[];i=0;j=0;
  while(i<n&&j<m){if(A[i]===B[j]){o.push([' ',A[i]]);i++;j++}else if(L[i+1][j]>=L[i][j+1]){o.push(['-',A[i]]);i++}else{o.push(['+',B[j]]);j++}}
  while(i<n)o.push(['-',A[i++]]);
  while(j<m)o.push(['+',B[j++]]);
  var na=0,nr=0;o.forEach(function(x){if(x[0]==='+')na++;else if(x[0]==='-')nr++});
  if(!na&&!nr)return '<p class="meta">No change yet: the text is the same as in SVN.</p>';
  var near=o.map(function(x,k){if(x[0]!==' ')return true;for(var d=-2;d<=2;d++){if(o[k+d]&&o[k+d][0]!==' ')return true}return false});
  var h='<p class="meta"><span class="bd bd-ok">'+na+' line(s) added / changed</span> <span class="bd bd-bad">'+nr+' line(s) removed / replaced</span></p><div class="bdiff">',skip=0;
  function mid(x,y){      /* the part that differs between an old and a new line, in bold */
    var p=0,s=0;while(p<x.length&&p<y.length&&x.charAt(p)===y.charAt(p))p++;
    while(s<x.length-p&&s<y.length-p&&x.charAt(x.length-1-s)===y.charAt(y.length-1-s))s++;
    return [esc(x.slice(0,p))+'<b>'+esc(x.slice(p,x.length-s))+'</b>'+esc(x.slice(x.length-s)),esc(y.slice(0,p))+'<b>'+esc(y.slice(p,y.length-s))+'</b>'+esc(y.slice(y.length-s))];
  }
  o.forEach(function(x,k){
    if(!near[k]){skip++;return}
    if(skip){h+='<div class="dl dl-skip">... '+skip+' unchanged line(s) ...</div>';skip=0}
    var t=x[1],pair=null;
    if(x[0]==='-'&&o[k+1]&&o[k+1][0]==='+'&&(k===0||o[k-1][0]!=='-')&&(!o[k+2]||o[k+2][0]!=='+'))pair=mid(t,o[k+1][1]);
    if(x[0]==='+'&&k>0&&o[k-1][0]==='-'&&(k<2||o[k-2][0]!=='-')&&(!o[k+1]||o[k+1][0]!=='+'))pair=mid(o[k-1][1],t);
    var txt=pair?(x[0]==='-'?pair[0]:pair[1]):esc(t);
    h+='<div class="dl '+(x[0]==='+'?'dl-add':x[0]==='-'?'dl-del':'dl-ctx')+'">'+(x[0]===' '?'&nbsp;':x[0])+' '+txt+'</div>';
  });
  if(skip)h+='<div class="dl dl-skip">... '+skip+' unchanged line(s) ...</div>';
  return h+'</div>';
}
function bomEdit(url,name,rec,orec){      /* edit a BOM file and commit it to SVN (the dashboard server runs svn with YOUR login); the text can start from a recommended BOM */
  if(!url){show('Edit '+esc(name),'<p><span class="bd bd-bad">This BOM file was not found in SVN: there is nothing to edit.</span></p>',false);return}
  show('Edit '+esc(name),'<p class="meta">Reading '+esc(url)+' from SVN ...</p>',false);
  fetch('/api/bom/read',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-By':'dashboard'},body:JSON.stringify({url:url})})
   .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})
   .then(function(x){
    if(!x.ok||!x.j.ok){show('Edit '+esc(name),'<p><span class="bd bd-bad">'+esc((x.j&&x.j.error)||'cannot read the file')+'</span></p>',false);return}
    var base=x.j.rev,cur=x.j.text;
    var h='<p>'+a(url,name)+' at <b>r'+base+'</b>. The commit is made in <b>your name</b>; it is refused when somebody else changed the file after r'+base+'.</p>'+
      '<p class="meta">Format of a .bom file: the first line <code>!Section1 List_of_BoMs</code>, then <code>name revision type</code> (type SOC_BOM, IP_BOM or SOC_IP_BOM); optional <code>!Section2 List_of_Direct_paths</code> with <code>path -r revision</code>. A .csh file is a list of files, no sections. # starts a comment.</p>'+
      '<p>'+(rec?'<a href="#" id="bedr">Fill in the recommended BOM (latest IP BOM revisions)</a>':'')+(orec?' &nbsp;|&nbsp; <a href="#" id="bedo">Fill in the recommended BOM (official releases only)</a>':'')+(rec||orec?' &nbsp;|&nbsp; ':'')+'<a href="#" id="bedc">Back to the file in SVN</a></p>'+
      '<h4>Changes <span class="meta">(green = new, red = old; it updates while you type)</span></h4><div id="bedf"></div><h4>Text of the file (editable)</h4>'+
      '<textarea id="bedt" style="width:100%;height:300px;font-family:monospace;font-size:12px" spellcheck="false"></textarea>'+
      '<p>Commit message: <input id="bedm" type="text" style="width:78%" placeholder="what you changed and why"></p>'+
      '<div class="btns"><button type="button" class="primary" id="bedg">Commit to SVN</button> <span id="beds" class="meta"></span></div>';
    show('Edit '+esc(name),h,false);
    var tx=document.getElementById('bedt'),df=document.getElementById('bedf');tx.value=cur;
    var ud=function(){df.innerHTML=bomDiffHtml(cur,tx.value)};tx.oninput=ud;ud();
    var set=function(id,t){var el=document.getElementById(id);if(el)el.onclick=function(ev){ev.preventDefault();tx.value=t;ud()}};
    set('bedr',rec);set('bedo',orec);set('bedc',cur);
    document.getElementById('bedg').onclick=function(){
      var m=document.getElementById('bedm').value.trim(),st=document.getElementById('beds'),b=this;
      if(!m){st.textContent='Write a commit message first.';return}
      if(tx.value.trim()===cur.trim()){st.textContent='No change: the text is the same as in SVN.';return}
      if(!confirm('Commit '+name+' to SVN in your name? '+url+' (base revision r'+base+') message: '+m))return;
      b.disabled=true;st.textContent='Committing ...';
      fetch('/api/bom/commit',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-By':'dashboard'},body:JSON.stringify({url:url,base_rev:base,text:tx.value,message:m})})
       .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})
       .then(function(y){b.disabled=false;
         if(!y.ok||!y.j.ok){st.innerHTML='<span class="bd bd-bad">'+esc((y.j&&y.j.error)||'commit failed')+'</span>';return}
         st.innerHTML='<span class="bd bd-ok">Committed '+(y.j.rev?'r'+y.j.rev:'')+'</span> this page shows the new revision after the next run of the summary script';b.style.display='none'})
       .catch(function(e){b.disabled=false;st.innerHTML='<span class="bd bd-bad">Cannot reach the dashboard server ('+esc(e.message)+'). Open this page from the dashboard server address.</span>'})
    }
   })
   .catch(function(e){show('Edit '+esc(name),'<p><span class="bd bd-bad">Cannot reach the dashboard server ('+esc(e.message)+'). Open this page from the dashboard server address.</span></p>',false)});
}
function recPanel(id,off){
  var r0=REC[id];if(!r0)return;
  var o=!!(off&&r0.otext),r={file:r0.file,url:r0.url,text:o?r0.otext:r0.text,notes:o?r0.onotes:r0.notes};      /* hierarchy BOMs have two versions: latest IP BOM revisions / official releases only */
  var h='<p>'+(r.url?'Current file in SVN: '+a(r.url,r.file):'Current file: <span class="bd bd-bad">not found in SVN</span>')+'</p>'+
    (r0.otext?'<p><b>Version:</b> <a href="#" class="rsw" data-r="'+esc(id)+'" data-o="0">'+(o?'':'&#9679; ')+'Latest IP BOM revisions</a> &nbsp;|&nbsp; <a href="#" class="rsw" data-r="'+esc(id)+'" data-o="1">'+(o?'&#9679; ':'')+'Official releases only</a></p><p class="meta">'+(o?'Every IP at the revision of its last official release (IP release ticket Closed / Approved&amp;Closed); an IP without an official release keeps its listed revision.':'Every IP at the newest revision of its IP BOM, released or not.')+'</p>':'')+
    '<h4>Changes compared with the BOM in SVN ('+r.notes.length+')</h4>'+
    (r.notes.length?'<ul>'+r.notes.map(function(n){var k=n.split(' ')[0];return '<li><span class="bd bd-'+(k==='ADD'||k==='UPDATE'?'warn':k==='REMOVE'?'bad':'warn')+'">'+esc(k)+'</span> '+esc(n.substr(k.length+1))+'</li>'}).join('')+'</ul>':'<p>'+bd('OK')+' the BOM in SVN already matches</p>')+
    '<h4>Recommended '+esc(r.file)+'</h4><div class="btns"><button type="button" class="primary" id="rcp">Copy</button><button type="button" id="rdl">Download '+esc(r.file)+'</button> <button type="button" id="red">Edit &amp; commit to SVN</button></div><pre id="rtx"></pre>';
  show(esc(r.file)+' &mdash; recommended',h,false);
  document.getElementById('rtx').textContent=r.text;
  document.getElementById('red').onclick=function(){bomEdit(r.url,r.file,r0.text,r0.otext||'')};
  document.getElementById('rcp').onclick=function(){var t=r.text,b=this;(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(function(){b.textContent='Copied'},function(){var s=window.getSelection(),g=document.createRange();g.selectNodeContents(document.getElementById('rtx'));s.removeAllRanges();s.addRange(g);b.textContent='Selected: press Ctrl+C'})};
  document.getElementById('rdl').onclick=function(){var u=URL.createObjectURL(new Blob([r.text],{type:'text/plain'})),l=document.createElement('a');l.href=u;l.download=r.file;document.body.appendChild(l);l.click();l.remove()};
}
function colOK(r){
  var t=r.closest('table'),f=t&&t._flt;if(!f)return true;
  for(var i=0;i<f.length;i++){var x=f[i];if(!x||!x.v)continue;var c=r.cells[i],s=c?c.textContent.trim():'';
    if(x.t==='eq'?s!==x.v:s.toLowerCase().indexOf(x.v)<0)return false}
  return true;
}
function buildFilters(){      // a filter row under every table header: a drop-down per column (a text box when the column has many different values)
  document.querySelectorAll('table.t').forEach(function(t){
    if(!t.tHead||!t.tBodies[0])return;
    var n=t.tHead.rows[0].cells.length,rows=[].slice.call(t.tBodies[0].rows),fr=t.tHead.insertRow();
    fr.className='flt';t._flt=[];
    for(var i=0;i<n;i++)(function(i){
      var vals={};rows.forEach(function(r){var c=r.cells[i];if(c)vals[c.textContent.trim()]=1});
      var keys=Object.keys(vals).sort(),th=document.createElement('th'),el=null;
      if(keys.length>=2&&keys.length<=200){
        el=document.createElement('select');
        el.innerHTML='<option value="">All</option>'+keys.map(function(k){return '<option value="'+esc(k)+'">'+esc(k||'(empty)')+'</option>'}).join('');
        el.onchange=function(){t._flt[i]={t:'eq',v:el.value};applyAll()};
      }else if(keys.length>200){
        el=document.createElement('input');el.placeholder='contains...';
        el.oninput=function(){t._flt[i]={t:'in',v:el.value.toLowerCase()};applyAll()};
      }
      if(el)th.appendChild(el);fr.appendChild(th);
    })(i);
    var h1=t.tHead.rows[0].offsetHeight||38;fr.querySelectorAll('th').forEach(function(th){th.style.top=h1+'px'});
  });
}
function updChip(){
  var b=document.getElementById('cfb');
  if(CF){b.style.display='flex';b.innerHTML='IP list filtered: <span>'+esc([CF.h,CF.c].filter(Boolean).join(' / '))+'</span><button type="button" id="cfx">Clear</button>';
    document.getElementById('cfx').onclick=function(){CF=null;applyAll()}}else b.style.display='none';
}
/* ---- tables like the Redmine dashboard tables: DataTables (show N entries, search, sortable headers, paging) + a drop-down filter per column ---- */
var USE_DT=!!(window.jQuery&&jQuery.fn&&jQuery.fn.dataTable),DT={};
function plain(h){var d=document.createElement('div');d.innerHTML=h;return d.textContent.replace(/\\s+/g,' ').trim()}
function rx(s){return s.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&')}
/* multi-select column filter: a button under the header opens a list of checkboxes (with the number of rows, a search box, Select all / Clear).
   The values listed are those of the rows that pass the filters of the OTHER columns, so the choices follow each other. */
var SEL={},TXT={},MV={},MS={id:null,i:null};
function msVals(id,i,v){return MV[id]&&MV[id][i]?v.split(';').map(function(x){return x.trim()}).filter(function(x){return x}):[v]}      /* a cell with several values (heading marked with *) is split at ; */
function msCount(id,i){
  var rows=TXT[id],o={};
  for(var r=0;r<rows.length;r++){
    var ok=true;
    for(var j=0;j<rows[r].length;j++){if(j===i)continue;var s=SEL[id][j];if(s&&s.n&&!msVals(id,j,rows[r][j]).some(function(x){return s.v[x]})){ok=false;break}}
    if(ok)msVals(id,i,rows[r][i]).forEach(function(v){o[v]=(o[v]||0)+1});
  }
  return o;
}
function msBtn(id,i){return document.querySelector('#'+id+'_f button[data-c="'+i+'"]')}
function msLabel(id,i){
  var s=SEL[id][i],b=msBtn(id,i),k=s?Object.keys(s.v):[];if(!b)return;
  b.textContent=!k.length?'All':(k.length===1?(k[0]||'(empty)'):k.length+' selected');
  b.className='msb'+(k.length?' on':'');b.title=k.join(', ');
}
function msApply(id,i){
  var s=SEL[id][i],k=Object.keys(s.v);s.n=k.length;
  var alt=k.map(function(v){return rx(v).replace(/ /g,'\\\\s+')}).join('|');
  DT[id].column(i).search(!k.length?'':(MV[id]&&MV[id][i]?'(^|;)\\\\s*('+alt+')\\\\s*(;|$)':'^\\\\s*('+alt+')\\\\s*$'),true,false).draw();
  msLabel(id,i);
}
function msRender(){
  var id=MS.id,i=MS.i,g=document.getElementById('msg'),q=g.querySelector('.mss').value.toLowerCase(),o=msCount(id,i),s=SEL[id][i];
  Object.keys(s.v).forEach(function(k){if(!(k in o))o[k]=0});
  var keys=Object.keys(o).sort().filter(function(k){return !q||k.toLowerCase().indexOf(q)>=0});
  g.querySelector('.msl').innerHTML=keys.slice(0,600).map(function(k){
    return '<label><input type="checkbox" value="'+esc(k)+'"'+(s.v[k]?' checked':'')+'> <span>'+esc(k||'(empty)')+'</span><span class="n">'+o[k]+'</span></label>'}).join('')+
    (keys.length>600?'<div class="meta">... '+(keys.length-600)+' more: type in the search box</div>':'')+(keys.length?'':'<div class="meta">no value</div>');
}
/* the list works like Excel: type a value and / or tick values, then press OK (nothing is filtered before); Cancel / Esc / a click outside drops what was ticked */
var MSBK=null;
function msCur(){return SEL[MS.id][MS.i]}
function msKeep(){MSBK=JSON.stringify(msCur().v)}
function msCancel(){var g=document.getElementById('msg');if(MSBK!==null){msCur().v=JSON.parse(MSBK)}MSBK=null;g.style.display='none'}
function msOk(){var g=document.getElementById('msg'),s=msCur();
  if(!Object.keys(s.v).length&&g.querySelector('.mss').value.trim())g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});      /* a typed value and nothing ticked: all the values found */
  MSBK=null;msApply(MS.id,MS.i);g.style.display='none'}
function msOpen(id,i,btn){
  var g=document.getElementById('msg');
  var same=(g.style.display==='block'&&MS.id===id&&MS.i===i);
  msCancel();
  if(same)return;
  MS.id=id;MS.i=i;msKeep();g.querySelector('.mss').value='';msRender();
  var r=btn.getBoundingClientRect();g.style.display='block';
  g.style.left=Math.max(6,Math.min(r.left,window.innerWidth-g.offsetWidth-8))+'px';g.style.top=(r.bottom+4)+'px';
  g.querySelector('.mss').focus();
}
function msInit(){
  var g=document.getElementById('msg');
  g.addEventListener('click',function(e){e.stopPropagation()});
  g.querySelector('.mss').oninput=msRender;
  g.addEventListener('change',function(e){
    var c=e.target;if(!c||c.type!=='checkbox')return;
    var s=SEL[MS.id][MS.i];if(c.checked)s.v[c.value]=1;else delete s.v[c.value];
  });
  g.querySelector('.msall').onclick=function(e){e.preventDefault();var s=SEL[MS.id][MS.i];g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});msRender()};
  g.querySelector('.msnone').onclick=function(e){e.preventDefault();SEL[MS.id][MS.i].v={};msRender()};
  g.querySelector('.msok').onclick=function(e){e.preventDefault();msOk()};
  g.querySelector('.mscn').onclick=function(e){e.preventDefault();msCancel()};
  g.querySelector('.mss').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();msOk()}});
  document.addEventListener('click',function(){msCancel()});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')msCancel()});
  window.addEventListener('resize',function(){msCancel()});
}
function stickAuto(t,n){stickT(t,n);if(window.ResizeObserver&&!t._so){var tm=null;t._so=new ResizeObserver(function(){clearTimeout(tm);tm=setTimeout(function(){stickT(t,n)},60)});t._so.observe(t)}if(window.document.fonts&&document.fonts.ready)document.fonts.ready.then(function(){stickT(t,n)});window.addEventListener('load',function(){stickT(t,n)})}
function stickT(t,n){      /* sticky header (rows of the thead) and the first n columns while the card scrolls */
  if(!t||!t.rows.length)return;
  var hd=[].filter.call(t.rows,function(r){return r.parentNode.tagName==='THEAD'}),h0=hd.length?hd[0].offsetHeight:0,left=0,ws=[];
  hd.slice(1).forEach(function(r){[].forEach.call(r.cells,function(c){c.style.top=h0+'px'})});
  for(var k=0;k<n&&hd.length&&k<hd[0].cells.length;k++){ws.push(left);left+=hd[0].cells[k].offsetWidth}
  [].forEach.call(t.rows,function(tr){if(tr.cells.length<ws.length)return;ws.forEach(function(w,k){var c=tr.cells[k];if(c&&c.colSpan===1){c.classList.add('sk');c.style.left=w+'px'}})});
}
function dtInit(){
  jQuery.fn.dataTable.ext.search.push(function(s,data,idx){      // the chart filter only touches the IP table of its project
    if(!CF||s.nTable.id!=='i'+CF.i)return true;
    var tr=s.aoData[idx]&&s.aoData[idx].nTr;if(!tr)return true;
    return (!CF.h||tr.getAttribute('data-h')===CF.h)&&(!CF.c||tr.getAttribute('data-c')===CF.c);
  });
  jQuery('table.t').each(function(){
    var t=this,id=t.id,n=t.tHead.rows[0].cells.length,fh=document.createElement('thead'),fr=fh.insertRow(),rows=[].slice.call(t.tBodies[0].rows);
    fh.id=id+'_f';fr.className='flt';SEL[id]=[];MV[id]=[].map.call(t.tHead.rows[0].cells,function(c){return c.hasAttribute('data-mv')});
    TXT[id]=rows.map(function(r){return [].map.call(r.cells,function(c){return c.textContent.replace(/\\s+/g,' ').trim()})});
    for(var i=0;i<n;i++)(function(i){
      var vals={};rows.forEach(function(r){var c=r.cells[i];if(c)msVals(id,i,c.textContent.replace(/\\s+/g,' ').trim()).forEach(function(v){vals[v]=1})});
      var nk=Object.keys(vals).length,th=document.createElement('th'),el=null;
      SEL[id][i]={v:{},n:0};
      if(nk>=2&&nk<=3000){el=document.createElement('button');el.type='button';el.className='msb';el.textContent='All';el.setAttribute('data-c',i);
        el.onclick=function(e){e.stopPropagation();msOpen(id,i,el)}}
      else if(nk>3000){el=document.createElement('input');el.placeholder='contains...';el.oninput=function(){DT[id].column(i).search(el.value).draw()}}
      if(el)th.appendChild(el);fr.appendChild(th);
    })(i);
    t.tHead.parentNode.insertBefore(fh,t.tHead.nextSibling);
    var sel0=t.tHead.rows[0].cells[0].textContent.trim()==='Select';      /* the IPs table: a tick box per IP (create an IP release ticket) */
    DT[id]=jQuery(t).DataTable({paging:true,searching:true,ordering:true,info:true,autoWidth:false,pageLength:25,order:[],lengthMenu:[[10,25,50,-1],[10,25,50,'All']],dom:'lfrtip',columnDefs:sel0?[{orderable:false,targets:0}]:[]});
    tbAdd(t.closest('.table-card'),function(){return t},function(){return t.closest('.dataTables_wrapper')},'BOM_'+id);
    var nsk=sel0?3:2;stickAuto(t,nsk);DT[id].on('draw',function(){stickT(t,nsk)});window.addEventListener('resize',function(){stickT(t,nsk)});
    if(sel0){jQuery(DT[id].column(0).header()).html('<input type="checkbox" id="selall'+id.substr(1)+'" title="tick / untick all the IPs that pass the filters">');DT[id].on('draw',syncChecks)}
  });
  msInit();
}
function clearAll(){
  CF=null;document.getElementById('f').value='';
  if(USE_DT){Object.keys(DT).forEach(function(id){DT[id].search('').columns().search('');SEL[id].forEach(function(s,i){SEL[id][i]={v:{},n:0};msLabel(id,i)});document.querySelectorAll('#'+id+'_f input').forEach(function(s){s.value=''});DT[id].draw()});updChip();return}
  document.querySelectorAll('table.t').forEach(function(t){t._flt=[];t.querySelectorAll('tr.flt select').forEach(function(s){s.value=''});t.querySelectorAll('tr.flt input').forEach(function(s){s.value=''})});
  applyAll();
}
function legacyApply(){        // without DataTables (cdn.datatables.net not reachable): plain row hiding
  var q=document.getElementById('f').value.toLowerCase();
  document.querySelectorAll('.t tbody tr').forEach(function(r){
    var ok=r.textContent.toLowerCase().indexOf(q)>=0&&colOK(r);
    if(ok&&CF&&r.hasAttribute('data-ip'))ok=r.getAttribute('data-i')==CF.i&&(!CF.h||r.getAttribute('data-h')===CF.h)&&(!CF.c||r.getAttribute('data-c')===CF.c);
    r.style.display=ok?'':'none';
  });
  updChip();
}
function applyAll(){
  if(!USE_DT){legacyApply();return}
  var q=document.getElementById('f').value;
  Object.keys(DT).forEach(function(id){DT[id].search(q).draw()});
  updChip();
}
function setCF(i,h,c){CF={i:i,h:h,c:c};applyAll();var t=document.getElementById('i'+i);if(t)t.scrollIntoView({behavior:'smooth',block:'start'})}
document.getElementById('f').oninput=applyAll;
document.getElementById('fclr').onclick=clearAll;
if(USE_DT)dtInit();else{buildFilters();document.querySelectorAll('table.t[id]').forEach(function(t){if(t.tHead&&t.tBodies.length)stickAuto(t,t.tHead.rows[0].cells[0].textContent.trim()==='Select'?3:2)})}
/* ---- IP release ticket: the BOM files ticked in the column Select -> ONE ticket (the dashboard server creates it as you, with one checklist item per hierarchy lead) ---- */
var SELX={},RF={keys:[],ipn:{},top:{},ipd:{},meta:null,rev:{},urlo:{},hiero:{},chk:null},RFF=['RTL','IO','BBOX','Port list','META FLOP','DRC','SDC','TMR','Filelist','DFT spec','MASTER_TIMING (SDC)','SYN_CONSTRAINTS','MASTER_LAYOUT'];
function selUpdate(){var n=Object.keys(SELX).length,b=document.getElementById('selbar');if(!b)return;b.style.display=n?'flex':'none';document.getElementById('selcnt').textContent=n}
function syncChecks(){document.querySelectorAll('input.sel').forEach(function(c){c.checked=!!SELX[c.getAttribute('data-k')]})}
function rfBase(u){return String(u).split('?')[0].split('/').filter(function(p){return p}).pop()||''}
document.addEventListener('change',function(e){
  var c=e.target;if(!c||!c.classList)return;
  if(c.classList.contains('sel')){var k=c.getAttribute('data-k');if(c.checked)SELX[k]=1;else delete SELX[k];selUpdate();return}
  if(c.id&&c.id.indexOf('selall')===0){
    var id='i'+c.id.substr(6),on=c.checked,set=function(tr){var k=tr&&tr.getAttribute('data-ip');if(k&&D[k]&&D[k].url){if(on)SELX[k]=1;else delete SELX[k]}};
    if(USE_DT&&DT[id])DT[id].rows({search:'applied'}).every(function(){set(this.node())});
    else document.querySelectorAll('#'+id+' tbody tr').forEach(function(r){if(r.style.display!=='none')set(r)});
    syncChecks();selUpdate();
  }
});
document.getElementById('selclr').onclick=function(e){e.preventDefault();SELX={};syncChecks();selUpdate()};
document.getElementById('rfopen').onclick=function(){rfOpen()};
function rfRows(){return RF.keys.map(function(k){var x=D[k],f=(x.dft&&x.dft.files||[]).map(function(q){return String(q[0]).split('/').pop()+' '+(q[1]==='HEAD'?'HEAD':'r'+q[1])}).join(', ');
  var u=RF.urlo[k]?RF.urlo[k]:x.url,rv=RF.rev[k]?parseInt(RF.rev[k],10):x.rev_n,h=RF.hiero[k]?RF.hiero[k]:x.hier;      /* what the person edited in the form wins over the page */
  return {k:k,hier:String(h).trim(),ip:(RF.ipn[k]||'').trim(),file:rfBase(u),url:u,rev:(rv===null||rv===undefined||isNaN(rv))?null:rv,top:(RF.top[k]||'').trim(),dft:f||'-',lead:x.leader||x.receptionist||'',
    last:((x.rel&&x.rel.list)||[]).filter(function(t){return t.official})[0]}})}
function rfOpen(){
  var keys=Object.keys(SELX).filter(function(k){return D[k]&&D[k].url});
  if(!keys.length){alert('Tick the BOM files of the release in the column Select first.');return}
  keys.sort(function(a,b){var sa=D[a].hier+'|'+D[a].m,sb=D[b].hier+'|'+D[b].m;return sa<sb?-1:sa>sb?1:0});
  RF.keys=keys;rfRender();if(!RF.meta)rfMeta();
}
function rfRender(){
  var rows=rfRows(),h='<div class="rfform"><p class="meta">One ticket for the '+rows.length+' ticked BOM files. Hierarchy, BOM path and revision are taken from this page but you can edit them; use the cross to take a BOM file out. Fill in the IP name and the release data.</p>'+
   '<h4>Ticket</h4><div class="kv"><b>Project *</b><span><input type="text" id="rfpq" size="12" placeholder="filter"> <select id="rfp"><option>loading ...</option></select></span><b>Tracker *</b><span><select id="rft"></select></span><b>Assignee</b><span><select id="rfas"><option value="auto">Hierarchy lead (automatic)</option><option value="">-- not assigned --</option></select> <label><input type="checkbox" id="rfwl" checked> add all hierarchy leads as watchers</label> <span class="meta" id="rfasn"></span></span><b>Name in the subject</b><span><input type="text" id="rfpl" size="18"></span></div><p class="meta" id="rfsub"></p>'+
   '<h4>BOM files (sorted by hierarchy)</h4><p>IP name for all: <input type="text" id="rfall" size="14" placeholder="e.g. RSC"> <button type="button" id="rfapply">Apply to all</button></p>'+
   '<div class="rfscroll"><table class="t"><thead><tr><th>Hierarchy</th><th>BOM file</th><th>BOM path</th><th>Revision</th><th>IP Name *</th><th>IP TOP RTL name</th><th>DFT spec</th><th></th></tr></thead><tbody>'+
   rows.map(function(r){var k=esc(r.k);return '<tr><td><input type="text" class="rfhier" data-k="'+k+'" size="9" value="'+esc(r.hier)+'"></td><td>'+a(r.url,r.file)+'</td><td><input type="text" class="rfurl" data-k="'+k+'" size="30" value="'+esc(r.url)+'"></td><td><input type="text" class="rfrev" data-k="'+k+'" size="7" value="'+(r.rev!=null?r.rev:'')+'" placeholder="rev"></td><td><input type="text" class="rfipn" data-k="'+k+'" size="10" value="'+esc(r.ip)+'"></td><td><input type="text" class="rftop" data-k="'+k+'" size="14" value="'+esc(r.top)+'" placeholder="e.g. u7797hrsc*.v"></td><td>'+esc(r.dft)+'</td><td><button type="button" class="rfdel" data-k="'+k+'" title="take this BOM file out of the ticket">&#10005;</button></td></tr>'}).join('')+
   '</tbody></table></div><h4>Per IP</h4><p class="meta rfcp">Same data for all IPs? Choose what to copy, then press <b>Apply to all IPs</b> in the IP that is filled in: '+
   [['rel','IP release no.'],['designer','Designer'],['upd','Updates (YES)'],['fixed','Bugs fixed'],['open','Bugs open'],['ut','UT verification']].map(function(q){return '<label><input type="checkbox" class="rfcf" value="'+q[0]+'" checked> '+q[1]+'</label> '}).join('')+'</p><div id="rfips"></div><h4>Checklist (edit, add or remove items)</h4><div id="rfchk"></div>'+
   '<div class="btns"><button type="button" class="primary" id="rfgo">Create ticket</button><button type="button" id="rfcancel">Close</button></div><div id="rfmsg"></div></div>';
  show('Create an IP release ticket',h,false);
  rfIps();rfChk();if(RF.meta)rfFill();rfSub();
}
function rfIps(){
  var el=document.getElementById('rfips');if(!el)return;
  var cnt={},last={};rfRows().forEach(function(r){if(r.ip){cnt[r.ip]=(cnt[r.ip]||0)+1;if(r.last&&!last[r.ip])last[r.ip]=r.last}});
  var me=(RF.meta&&RF.meta.user&&RF.meta.user.name)||'you';
  el.innerHTML=Object.keys(cnt).sort().map(function(n){
    var d=RF.ipd[n]=RF.ipd[n]||{rel:'',designer:'',updates:[],fixed:'',open:'',ut:''},id=esc(n);
    var inp=function(f,sz,ph){return '<input type="text" data-ip="'+id+'" data-f="'+f+'" size="'+sz+'" value="'+esc(d[f])+'" placeholder="'+esc(ph)+'">'};
    return '<div class="rfip"><b>'+id+'</b> <span class="meta">('+cnt[n]+' BOM file'+(cnt[n]>1?'s':'')+(last[n]?'; last official release of these files: v'+esc(last[n].relnum||'?'):'')+')</span>'+(Object.keys(cnt).length>1?' <button type="button" class="rfapplyip" data-ip="'+id+'" title="copy the chosen fields of this IP to all the other IPs of the ticket">Apply to all IPs</button>':'')+'<div class="kv">'+
     '<b>IP release no. *</b><span>'+inp('rel',8,'e.g. 1.00')+'</span><b>Designer</b><span>'+inp('designer',22,me)+'</span>'+
     '<b>Updates (YES)</b><span>'+(RF.flags||RFF).map(function(f){return '<label><input type="checkbox" data-ip="'+id+'" data-f="upd" value="'+esc(f)+'"'+(d.updates.indexOf(f)>=0?' checked':'')+'> '+esc(f)+'</label>'}).join('')+
       '<br><input type="text" class="rfnew" data-ip="'+id+'" size="16" placeholder="a new Yes/No item"> <button type="button" class="rfaddflag" data-ip="'+id+'" title="adds the item for everybody (it is kept after the ticket is created)">+ add item</button></span>'+
     '<b>Design bugs fixed</b><span>'+inp('fixed',30,'None')+'</span><b>Design bugs open</b><span>'+inp('open',30,'None')+'</span><b>UT verification</b><span>'+inp('ut',30,'None')+'</span></div></div>'}).join('')||'<p class="meta">Type the IP name of each BOM file in the table above.</p>';
}
function rfChkDefault(){      /* one item per hierarchy: "<HIER>: lead (name) has grabbed this release" */
  var hs={};
  rfRows().forEach(function(r){var H=r.hier.toUpperCase();if(!H)return;if(hs[H]===undefined)hs[H]=r.lead;else if(!hs[H]&&r.lead)hs[H]=r.lead});
  return Object.keys(hs).sort().map(function(H){return H+': lead'+(hs[H]?' ('+hs[H]+')':'')+' has grabbed this release'});
}
function rfChkItems(){return RF.chk||rfChkDefault()}
function rfChk(){
  var el=document.getElementById('rfchk');if(!el)return;
  el.innerHTML=rfChkItems().map(function(s,i){return '<div class="rfci"><input type="text" class="rfchk" data-i="'+i+'" size="58" value="'+esc(s)+'"> <button type="button" class="rfchkdel" data-i="'+i+'" title="remove this item">&#10005;</button></div>'}).join('')+
   '<p><button type="button" id="rfchkadd">+ add an item</button> '+(RF.chk?'<a href="#" id="rfchkreset">back to the default items (one per hierarchy)</a>':'<span class="meta">default: one item per hierarchy. The text before the colon is the hierarchy: the lead ticks it to release the BOM files of that hierarchy</span>')+'</p>';
}
function rfSub(){
  var el=document.getElementById('rfsub'),pl=document.getElementById('rfpl');if(!el||!pl)return;var n={};
  RF.keys.forEach(function(k){var v=(RF.ipn[k]||'').trim();if(v)n[v]=1});
  el.textContent='Subject: IP release for '+(pl.value||'?')+' >> '+(Object.keys(n).sort().join(', ')||'?');
}
function rfPl(){
  var p=document.getElementById('rfp'),o=p&&p.options[p.selectedIndex];if(!o)return;
  var n=o.text,i=n.indexOf('['),j=n.indexOf(']');document.getElementById('rfpl').value=(i>=0&&j>i)?n.substring(i+1,j):n;rfSub();rfMembers(p.value);
}
function rfMembers(pv){      /* the assignee list = the members of the chosen project (kept per project, the last choice is remembered) */
  var s=document.getElementById('rfas'),nt=document.getElementById('rfasn');if(!s)return;
  var head='<option value="auto">Hierarchy lead (automatic)</option><option value="none">-- not assigned --</option>';
  if(!pv){s.innerHTML=head;return}
  RF.mem=RF.mem||{};
  var fill=function(j){
    var cur=lsGet('rfAssignee'+pv)||s.value||'auto';
    s.innerHTML=head+(j.members||[]).map(function(m){return '<option value="'+m.id+'">'+esc(m.name+(m.group?' (group)':''))+'</option>'}).join('');
    for(var q=0;q<s.options.length;q++)if(cur&&s.options[q].value===cur)s.selectedIndex=q;
    if(nt)nt.textContent=j.note||((j.members||[]).length?'':'no member list available: the ticket is created without assignee')};
  if(RF.mem[pv]){fill(RF.mem[pv]);return}
  s.innerHTML='<option value="">loading ...</option>';
  fetch('/api/ip_release/members?project='+encodeURIComponent(pv),{headers:{'X-Requested-By':'dashboard'}}).then(function(r){return r.json()})
   .then(function(j){if(j&&j.members){RF.mem[pv]=j;fill(j)}else fill({members:[],note:(j&&j.error)||''})}).catch(function(){fill({members:[],note:'the member list could not be loaded'})});
}
function lsGet(k){try{return localStorage.getItem(k)||''}catch(e){return ''}}
function lsSet(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function rfFill(){      /* project and tracker are CHOSEN in the form: the server defaults and your last choice are only pre-selected, never forced */
  var j=RF.meta,t=document.getElementById('rft');if(!j||!t)return;
  rfProjects();
  t.innerHTML='<option value="">-- choose the tracker --</option>'+j.trackers.map(function(x){return '<option value="'+x.id+'">'+esc(x.name)+'</option>'}).join('');
  var dt=lsGet('rfTracker')||String(j.default_tracker||'');for(var k=0;k<t.options.length;k++)if(dt&&(t.options[k].value===dt||t.options[k].text===dt))t.selectedIndex=k;
}
function rfProjects(){      /* the project list, narrowed by the filter box (several hundred projects are possible) */
  var j=RF.meta,p=document.getElementById('rfp');if(!j||!p)return;
  var q=((document.getElementById('rfpq')||{}).value||'').toLowerCase(),cur=p.value||lsGet('rfProject')||String(j.default_project||'');
  var list=j.projects.filter(function(x){return !q||(x.name+' '+x.identifier).toLowerCase().indexOf(q)>=0});
  p.innerHTML='<option value="">-- choose the project --</option>'+list.map(function(x){return '<option value="'+esc(x.identifier||x.id)+'">'+esc(x.name)+'</option>'}).join('');
  for(var i=0;i<p.options.length;i++)if(cur&&(p.options[i].value===cur||p.options[i].text===cur))p.selectedIndex=i;
  rfPl();
}
function rfMeta(){
  fetch('/api/ip_release/meta',{headers:{'X-Requested-By':'dashboard'}}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j})})
   .then(function(j){RF.meta=j;RF.flags=(j.flags&&j.flags.length)?j.flags:RFF;rfFill();rfIps()})
   .catch(function(e){var m=document.getElementById('rfmsg');if(m)m.innerHTML='<div class="rferr">Cannot reach the dashboard server ('+esc(e.message)+'). Open this page from the dashboard server address, not from a file or another web server.</div>'});
}
function rfGo(){
  var msg=document.getElementById('rfmsg'),rows=rfRows(),bad='';
  rows.forEach(function(r){if(!bad){if(!r.hier)bad='The hierarchy of '+r.file+' is missing.';else if(!r.ip)bad='The IP name of '+r.file+' is missing.';else if(r.rev==null)bad='The revision of '+r.file+' is not known.';else if(r.url.indexOf('http')!==0)bad='The BOM path of '+r.file+' must be a web address.'}});
  var ips={};
  rows.forEach(function(r){if(r.ip&&!ips[r.ip]){var d=RF.ipd[r.ip]||{};ips[r.ip]={rel:(d.rel||'').trim(),designer:(d.designer||'').trim(),updates:d.updates||[],fixed:(d.fixed||'').trim(),open:(d.open||'').trim(),ut:(d.ut||'').trim()};if(!bad&&!ips[r.ip].rel)bad='The IP release number of '+r.ip+' is missing.'}});
  if(bad){msg.innerHTML='<div class="rferr">'+esc(bad)+'</div>';return}
  var p=document.getElementById('rfp'),t=document.getElementById('rft');
  if(!p||!p.value||!t||!t.value){msg.innerHTML='<div class="rferr">Choose the project and the tracker.</div>';return}
  function rfHk(s){return String(s).toUpperCase().trim().replace(/^[0-9]{1,2}[_ -]+/,'').replace(/[^A-Z0-9]/g,'')}
  var leads={};rows.forEach(function(r){var H=r.hier.toUpperCase();if(r.lead&&!leads[H])leads[H]=r.lead});
  var chk=rfChkItems().map(function(s){return s.trim()}).filter(Boolean),hsx={};
  rows.forEach(function(r){hsx[r.hier.toUpperCase()]=1});
  var miss=Object.keys(hsx).filter(function(H){return !chk.some(function(s){var h0=s.split(':')[0];return rfHk(h0)===rfHk(H)||(s.indexOf(':')<0&&rfHk(h0.trim().split(' ')[0])===rfHk(H))})});
  if(miss.length&&!confirm('No checklist item starts with "'+miss.join(', ')+':". The BOM files of that hierarchy can then not be released by a lead ticking its item. Create the ticket anyway?'))return;
  var body={project:p.value,project_label:document.getElementById('rfpl').value.trim()||p.options[p.selectedIndex].text,tracker_id:+t.value,assigned_to_id:((document.getElementById('rfas')||{}).value==='none'?'':((document.getElementById('rfas')||{}).value||'auto')),watch_leads:!!(document.getElementById('rfwl')||{}).checked,
    rows:rows.map(function(r){return {hier:r.hier,ip:r.ip,file:r.file,url:r.url,rev:r.rev,top:r.top,dft:r.dft}}),ips:ips,leads:leads,checklist:chk};
  var btn=document.getElementById('rfgo');btn.disabled=true;msg.innerHTML='<div class="meta">Creating the ticket ...</div>';
  fetch('/api/ip_release',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-By':'dashboard'},body:JSON.stringify(body)})
   .then(function(r){return r.json().then(function(j){return {ok:r.ok,j:j}})})
   .then(function(x){btn.disabled=false;
     if(!x.ok||!x.j.ok){msg.innerHTML='<div class="rferr">Not created: '+esc((x.j&&x.j.error)||'unknown error')+'</div>';return}
     msg.innerHTML='<div class="rfok">Created '+a(x.j.url,'#'+x.j.id)+' &mdash; '+esc(x.j.subject||'')+'</div><p class="meta">Checklist: '+esc(x.j.checklist||'')+'</p><p class="meta">Assignee: '+(x.j.assignee_id?'set':'none')+'; watchers added: '+(x.j.watchers||0)+'</p>'+((x.j.who||[]).length?'<div class="rferr">'+(x.j.who||[]).map(esc).join('<br>')+'</div>':'');
     SELX={};syncChecks();selUpdate();btn.style.display='none'})
   .catch(function(e){btn.disabled=false;msg.innerHTML='<div class="rferr">Cannot reach the dashboard server ('+esc(e.message)+'). Open this page from the dashboard server address.</div>'});
}
document.getElementById('pb').addEventListener('change',function(e){
  var t=e.target;if(!t||!t.classList)return;
  if(t.classList.contains('rfipn')){RF.ipn[t.getAttribute('data-k')]=t.value.trim();rfIps();rfChk();rfSub();return}
  if(t.classList.contains('rftop')){RF.top[t.getAttribute('data-k')]=t.value.trim();return}
  if(t.classList.contains('rfhier')){RF.hiero[t.getAttribute('data-k')]=t.value.trim();rfChk();return}
  if(t.classList.contains('rfurl')){RF.urlo[t.getAttribute('data-k')]=t.value.trim();return}
  if(t.classList.contains('rfrev')){RF.rev[t.getAttribute('data-k')]=t.value.trim().replace(/[^0-9]/g,'');return}
  if(t.classList.contains('rfchk')){var arr=rfChkItems().slice();arr[+t.getAttribute('data-i')]=t.value;RF.chk=arr;return}
  if(t.id==='rfp'){lsSet('rfProject',t.value);rfPl();return}
  if(t.id==='rft'){lsSet('rfTracker',t.value);return}
  if(t.id==='rfas'){var pp=document.getElementById('rfp');if(pp&&pp.value)lsSet('rfAssignee'+pp.value,t.value);return}
  if(t.id==='rfpl'){rfSub();return}
  var ip=t.getAttribute&&t.getAttribute('data-ip'),f=t.getAttribute&&t.getAttribute('data-f');
  if(ip&&f&&RF.ipd[ip]){var d=RF.ipd[ip];if(f==='upd'){var i=d.updates.indexOf(t.value);if(t.checked&&i<0)d.updates.push(t.value);if(!t.checked&&i>=0)d.updates.splice(i,1)}else d[f]=t.value}
});
document.getElementById('pb').addEventListener('input',function(e){if(e.target&&e.target.id==='rfpq')rfProjects()});
document.getElementById('pb').addEventListener('click',function(e){
  var t=e.target;
  if(t&&t.classList&&t.classList.contains('rfaddflag')){      /* a new Yes/No item of the Updates list: ticked for this IP, offered for the other IPs of the form and (after the ticket is created) for everybody */
    var ip=t.getAttribute('data-ip'),box=t.parentNode.querySelector('input.rfnew'),v=box?box.value.split(',').join(' ').split(';').join(' ').split('/').join(' ').split('|').join(' ').trim().substr(0,40):'';
    if(v){RF.flags=RF.flags||RFF.slice();if(RF.flags.indexOf(v)<0)RF.flags.push(v);var d=RF.ipd[ip];if(d&&d.updates.indexOf(v)<0)d.updates.push(v);rfIps()}
    return;
  }
  if(t&&t.classList&&t.classList.contains('rfapplyip')){      /* copy the chosen fields of this IP to every other IP of the form */
    var sp=t.getAttribute('data-ip'),src=RF.ipd[sp],fl=[].slice.call(document.querySelectorAll('input.rfcf:checked')).map(function(q){return q.value});
    if(src&&fl.length){Object.keys(RF.ipd).forEach(function(n){var dd=RF.ipd[n];if(n===sp||!dd)return;
      fl.forEach(function(q){if(q==='upd')dd.updates=src.updates.slice();else dd[q]=src[q]})});rfIps()}
    return;
  }
  if(t&&t.classList&&t.classList.contains('rfdel')){      /* take one BOM file out of the ticket */
    var kd=t.getAttribute('data-k');RF.keys=RF.keys.filter(function(q){return q!==kd});delete SELX[kd];
    if(!RF.keys.length){document.getElementById('pnl').className='';selUpdate();syncChecks();return}
    rfRender();selUpdate();syncChecks();return;
  }
  if(t&&t.classList&&t.classList.contains('rfchkdel')){var a1=rfChkItems().slice();a1.splice(+t.getAttribute('data-i'),1);RF.chk=a1;rfChk();return}
  if(t&&t.id==='rfchkadd'){var a2=rfChkItems().slice();a2.push('');RF.chk=a2;rfChk();var bx=document.querySelectorAll('input.rfchk');if(bx.length)bx[bx.length-1].focus();return}
  if(t&&t.id==='rfchkreset'){e.preventDefault();RF.chk=null;rfChk();return}
  if(!t||!t.id)return;
  if(t.id==='rfapply'){var v=document.getElementById('rfall').value.trim();if(v){RF.keys.forEach(function(k){RF.ipn[k]=v});rfRender()}}
  if(t.id==='rfcancel')document.getElementById('pnl').className='';
  if(t.id==='rfgo')rfGo();
});
function initCharts(){
  CH.forEach(function(c,i){
    if(!window.am5||!window.am5percent||!window.am5xy){['pie','bar','chk'].forEach(function(p){var e=document.getElementById(p+i);if(e)e.innerHTML='<div class="nochart">amCharts could not be loaded (the page needs access to cdn.amcharts.com). The tables below still work.</div>'});return}
    var col=function(n){return am5.color(n)};
    // 1) donut: status of all IPs
    var r1=am5.Root.new('pie'+i);if(r1._logo)r1._logo.dispose();r1.setThemes([am5themes_Animated.new(r1)]);
    var pie=r1.container.children.push(am5percent.PieChart.new(r1,{innerRadius:am5.percent(58),layout:r1.verticalLayout}));
    var ps=pie.series.push(am5percent.PieSeries.new(r1,{valueField:'v',categoryField:'c',fillField:'fill',alignLabels:false}));
    ps.slices.template.setAll({strokeWidth:2,stroke:col(0xffffff),cursorOverStyle:'pointer',tooltipText:'{category}: {value} IPs ({valuePercentTotal.formatNumber("0.0")}%)'});
    ps.labels.template.setAll({text:'{category}',fontSize:11,radius:6});ps.ticks.template.set('visible',false);ps.labels.template.adapters.add('forceHidden',function(v,t){var d=t.dataItem;return !!(d&&d.get('valuePercentTotal')<5)});
    ps.slices.template.events.on('click',function(e){setCF(i,'',e.target.dataItem.dataContext.c)});
    c.pie.forEach(function(p){if(typeof p.fill==='number')p.fill=col(p.fill)});
    ps.data.setAll(c.pie);var lg1=pie.children.push(am5.Legend.new(r1,{centerX:am5.p50,x:am5.p50,marginTop:6}));lg1.labels.template.setAll({fontSize:11});lg1.data.setAll(ps.dataItems);
    pie.seriesContainer.children.push(am5.Label.new(r1,{text:c.pct+'%',fontSize:30,fontWeight:'700',centerX:am5.p50,centerY:am5.p50,fill:col(0x0f172a)}));
    pie.seriesContainer.children.push(am5.Label.new(r1,{text:'fully OK',fontSize:11,centerX:am5.p50,centerY:am5.p50,dy:24,fill:col(0x64748b)}));
    // 2) stacked columns: status per hierarchy
    var r2=am5.Root.new('bar'+i);if(r2._logo)r2._logo.dispose();r2.setThemes([am5themes_Animated.new(r2)]);
    var ch=r2.container.children.push(am5xy.XYChart.new(r2,{layout:r2.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none'}));
    var xa=ch.xAxes.push(am5xy.CategoryAxis.new(r2,{categoryField:'h',renderer:am5xy.AxisRendererX.new(r2,{minGridDistance:18}),tooltip:am5.Tooltip.new(r2,{})}));
    xa.get('renderer').labels.template.setAll({rotation:-40,centerY:am5.p50,centerX:am5.p100,fontSize:11});
    xa.get('renderer').grid.template.set('visible',false);
    var ya=ch.yAxes.push(am5xy.ValueAxis.new(r2,{renderer:am5xy.AxisRendererY.new(r2,{}),min:0}));
    xa.data.setAll(c.hier);
    CATS.forEach(function(k){
      var s=ch.series.push(am5xy.ColumnSeries.new(r2,{name:k[0],xAxis:xa,yAxis:ya,valueYField:k[0],categoryXField:'h',stacked:true,fill:col(k[1]),stroke:col(k[1])}));
      s.columns.template.setAll({tooltipText:'{name} - {categoryX}: {valueY}',cursorOverStyle:'pointer',width:am5.percent(72),cornerRadiusTL:2,cornerRadiusTR:2});
      s.columns.template.events.on('click',function(e){setCF(i,e.target.dataItem.dataContext.h,k[0])});
      s.data.setAll(c.hier);
    });
    ch.set('cursor',am5xy.XYCursor.new(r2,{}));
    var lg=ch.children.push(am5.Legend.new(r2,{centerX:am5.p50,x:am5.p50}));lg.data.setAll(ch.series.values);
    // 3) clustered columns: % of IPs per hierarchy that pass each check
    var r3=am5.Root.new('chk'+i);if(r3._logo)r3._logo.dispose();r3.setThemes([am5themes_Animated.new(r3)]);
    var c3=r3.container.children.push(am5xy.XYChart.new(r3,{layout:r3.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none'}));
    var x3=c3.xAxes.push(am5xy.CategoryAxis.new(r3,{categoryField:'h',renderer:am5xy.AxisRendererX.new(r3,{minGridDistance:18,cellStartLocation:0.1,cellEndLocation:0.9}),tooltip:am5.Tooltip.new(r3,{})}));
    x3.get('renderer').labels.template.setAll({rotation:-40,centerY:am5.p50,centerX:am5.p100,fontSize:11});
    x3.get('renderer').grid.template.set('visible',false);
    var y3=c3.yAxes.push(am5xy.ValueAxis.new(r3,{renderer:am5xy.AxisRendererY.new(r3,{}),min:0,max:100,strictMinMax:true}));
    x3.data.setAll(c.hier);
    [['r1','IP BOM released',0x2563eb],['r2','Listed in hier BOM with revision >= IP BOM',0x10b981],['r3','All BOM files OK',0x7c3aed]].forEach(function(k){
      var s=c3.series.push(am5xy.ColumnSeries.new(r3,{name:k[1],xAxis:x3,yAxis:y3,valueYField:k[0],categoryXField:'h',fill:col(k[2]),stroke:col(k[2])}));
      s.columns.template.setAll({tooltipText:'{name} - {categoryX}: {valueY}%',cursorOverStyle:'pointer',cornerRadiusTL:2,cornerRadiusTR:2});
      s.columns.template.events.on('click',function(e){setCF(i,e.target.dataItem.dataContext.h,'')});
      s.data.setAll(c.hier);
    });
    c3.set('cursor',am5xy.XYCursor.new(r3,{}));
    var l3=c3.children.push(am5.Legend.new(r3,{centerX:am5.p50,x:am5.p50}));l3.data.setAll(c3.series.values);
  });
}
/* table tools above every table: Copy (to paste into Excel), Excel, CSV, Print, Image (PNG, copied to the clipboard when the browser allows, else downloaded).
   They take ALL the rows that pass the filters / search (not only the page shown), without the filter row and the Select column. */
function tbText(c){return c.textContent.split(String.fromCharCode(160)).join(' ').replace(/\\s+/g,' ').split(' ;').join('; ').trim()}
function tbRows(t){
  var skip=-1,hd=[].slice.call(t.tHead.rows[0].cells),keep=function(x,i){return i!==skip};
  hd.forEach(function(c,i){if(c.textContent.trim()==='Select')skip=i});
  var out=[hd.map(tbText).filter(keep)];
  var trs=(USE_DT&&DT[t.id])?DT[t.id].rows({search:'applied',order:'applied'}).nodes().toArray():[].slice.call(t.tBodies[0].rows).filter(function(r){return r.style.display!=='none'});
  trs.forEach(function(r){out.push([].slice.call(r.cells).map(tbText).filter(keep))});
  return out;
}
function tbHtml(rows){return '<table><thead><tr>'+rows[0].map(function(v){return '<th>'+esc(v)+'</th>'}).join('')+'</tr></thead><tbody>'+rows.slice(1).map(function(r){return '<tr>'+r.map(function(v){return '<td>'+esc(v)+'</td>'}).join('')+'</tr>'}).join('')+'</tbody></table>'}
function tbSave(name,mime,text){var u=URL.createObjectURL(new Blob([text],{type:mime})),l=document.createElement('a');l.href=u;l.download=name;document.body.appendChild(l);l.click();l.remove()}
function tbAdd(card,getT,getW,name){
  if(!card||card.querySelector('.tbtools'))return;
  var d=document.createElement('div');d.className='tbtools';
  d.innerHTML='<button type="button" data-a="copy">Copy</button><button type="button" data-a="xls">Excel</button><button type="button" data-a="csv">CSV</button><button type="button" data-a="print">Print</button><button type="button" data-a="img">Image</button><span class="tbmsg"></span>';
  card.insertBefore(d,card.firstChild);
  d.onclick=function(e){
    var b=e.target.closest('button');if(!b)return;
    var a1=b.getAttribute('data-a'),t=getT(),m=d.querySelector('.tbmsg'),say=function(s){m.textContent=s;setTimeout(function(){m.textContent=''},4000)};
    if(!t){say('no table');return}
    var fn=name+'_'+new Date().toISOString().slice(0,10),bom=String.fromCharCode(0xFEFF),nl=String.fromCharCode(13,10);
    if(a1==='img'){
      if(!window.html2canvas){say('html2canvas could not be loaded (cdn.jsdelivr.net)');return}
      say('making the image ...');
      html2canvas(getW()||t,{backgroundColor:'#ffffff',scale:2,ignoreElements:function(el){return el.classList&&el.classList.contains('tbtools')}}).then(function(cv){
        cv.toBlob(function(bl){
          var dl=function(){tbSave(fn+'.png','image/png',bl);say('image downloaded')};
          if(navigator.clipboard&&window.ClipboardItem){navigator.clipboard.write([new ClipboardItem({'image/png':bl})]).then(function(){say('image copied: paste it into Teams / mail / PowerPoint')},dl)}else dl();
        })
      });
      return;
    }
    var rows=tbRows(t);
    if(a1==='copy'){
      var tsv=rows.map(function(r){return r.join(String.fromCharCode(9))}).join(String.fromCharCode(10));
      var fb=function(){var x=document.createElement('textarea');x.value=tsv;document.body.appendChild(x);x.select();try{document.execCommand('copy');say('copied '+(rows.length-1)+' rows')}catch(er){say('copy not allowed by the browser')}x.remove()};
      if(navigator.clipboard&&navigator.clipboard.writeText)navigator.clipboard.writeText(tsv).then(function(){say('copied '+(rows.length-1)+' rows')},fb);else fb();
    }else if(a1==='csv')tbSave(fn+'.csv','text/csv;charset=utf-8',bom+rows.map(function(r){return r.map(function(v){return '"'+String(v).split('"').join('""')+'"'}).join(',')}).join(nl));
    else if(a1==='xls')tbSave(fn+'.xls','application/vnd.ms-excel',bom+'<html><head><meta charset="utf-8"></head><body>'+tbHtml(rows)+'</body></html>');
    else if(a1==='print'){
      var w=window.open('','_blank');if(!w){say('the browser blocked the print window');return}
      w.document.write('<html><head><title>'+esc(fn)+'</title><style>table{border-collapse:collapse;font:12px Arial}td,th{border:1px solid #999;padding:3px 6px;vertical-align:top}th{background:#e5e7eb}</style></head><body><h3>'+esc(fn)+'</h3>'+tbHtml(rows)+'</body></html>');
      w.document.close();w.focus();w.print();
    }
  };
}
/* Table / Chart switch above a table (hierarchy table, SOCTAG overview): the chart is built the first time it is shown, a chart in a hidden box has no size */
var CH2=__CH2__,PAL=[0x2563eb,0x10b981,0xf59e0b,0x7c3aed,0xdb2777,0x0ea5e9,0x84cc16,0xf97316,0x14b8a6,0xa855f7],VIEWS={},HBR={},SCR={};
function noAm(){return !window.am5||!window.am5xy}
function noChart(id){var e=document.getElementById(id);if(e)e.innerHTML='<div class="nochart">amCharts could not be loaded (the page needs access to cdn.amcharts.com). The table still works.</div>'}
document.addEventListener('click',function(e){
  var s=e.target.closest&&e.target.closest('.seg a[data-m]');if(!s)return;
  e.preventDefault();
  var g=s.parentNode,m=s.getAttribute('data-m'),t=document.getElementById(g.getAttribute('data-t')),c=document.getElementById(g.getAttribute('data-c')),k=g.getAttribute('data-k'),i=+g.getAttribute('data-i');
  [].forEach.call(g.querySelectorAll('a'),function(x){x.className=x===s?'on':''});
  if(t)t.style.display=m==='t'?'':'none';
  if(c)c.style.display=m==='c'?'':'none';
  if(m==='c'&&!VIEWS[k+i]){VIEWS[k+i]=1;if(k==='hb')hbChart(i);else scChart(i)}
});
document.addEventListener('change',function(e){var n=e.target&&e.target.name;if(n&&String(n).indexOf('hbm')===0)hbChart(+String(n).substr(3))});
/* chart of the table Hierarchy BOM <-> IP BOMs: every numeric column per hierarchy (side by side, the legend shows / hides a column), or the IP kinds stacked (IP + common IP + dummy IP = IPs) */
function hbChart(i){
  var c=CH2[i],id='cols'+i,box=document.getElementById(id);
  if(noAm()){noChart(id);return}
  if(HBR[i]){HBR[i].dispose();HBR[i]=null}
  var rd=document.querySelector('input[name="hbm'+i+'"]:checked'),stk=true,col=function(n){return am5.color(n)};
  var GR={k:['ip','com','dum'],r:['tkt','notkt','noip','rej','nosoc','badsoc']},grp=GR[rd?rd.value:'k'];      /* columns of the table that belong together are stacked: kinds (= IPs), release state, issues */
  if(!grp)grp=c.cols.map(function(q){return q[0]}).filter(function(q){return /^s[0-9]/.test(q)||q==='dft'});      /* issues = the IP status classes (first problem of every IP: they add up to the IPs with a problem) + DFT spec updated */
  var r=am5.Root.new(id);if(r._logo)r._logo.dispose();HBR[i]=r;r.setThemes([am5themes_Animated.new(r)]);
  var cs=c.cols.filter(function(k){return grp.indexOf(k[0])>=0});
  box.style.height=Math.max(380,c.hier.length*39+90)+'px';      /* horizontal bars: the chart grows with the number of hierarchies, so the bars stay thick */
  var ch=r.container.children.push(am5xy.XYChart.new(r,{layout:r.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none'}));
  var ya=ch.yAxes.push(am5xy.CategoryAxis.new(r,{categoryField:'h',renderer:am5xy.AxisRendererY.new(r,{inversed:true,minGridDistance:10,cellStartLocation:0.1,cellEndLocation:0.9}),tooltip:am5.Tooltip.new(r,{})}));
  ya.get('renderer').labels.template.setAll({fontSize:12});ya.get('renderer').grid.template.set('visible',false);
  var xa=ch.xAxes.push(am5xy.ValueAxis.new(r,{renderer:am5xy.AxisRendererX.new(r,{}),min:0}));
  ch.set('cursor',am5xy.XYCursor.new(r,{behavior:'none'}));
  ya.data.setAll(c.hier);
  cs.forEach(function(k){
    var s=ch.series.push(am5xy.ColumnSeries.new(r,{name:k[1],xAxis:xa,yAxis:ya,valueXField:k[0],categoryYField:'h',stacked:stk,fill:col(k[2]),stroke:col(k[2])}));
    s.columns.template.setAll({tooltipText:'{name} - {categoryY}: {valueX}',height:am5.percent(92),cornerRadiusTR:8,cornerRadiusBR:8,cursorOverStyle:'pointer',strokeOpacity:0});
    s.columns.template.events.on('click',function(e){listPanel('h'+i+':'+e.target.dataItem.dataContext.h+':'+k[0])});
    s.bullets.push(function(){var lb=am5.Label.new(r,{fontSize:10,fontWeight:'700',centerY:am5.p50,dx:stk?-6:5,centerX:stk?am5.p100:0,fill:col(stk?0xffffff:0x334155),text:''});
      lb.adapters.add('text',function(t,tg){var di=tg.dataItem,v=di&&di.get('valueX');return v?String(v):''});
      return am5.Bullet.new(r,{locationX:1,sprite:lb})});
    s.data.setAll(c.hier);
    s._off=!stk&&!k[3];
  });
  var lg=ch.children.push(am5.Legend.new(r,{centerX:am5.p50,x:am5.p50,marginTop:6}));lg.data.setAll(ch.series.values);
  ch.series.values.forEach(function(s){if(s._off)s.hide(0)});
}
/* SOCTAG overview: c = CH2[i].sc = {tags (oldest first), hs (hierarchies), attrs (Yes/No items), rows {ALL | hierarchy: {tag: {n IP releases, ips, f first, l last, a {item: count}}}}, rev {tag: {ALL | hierarchy: {d, pr, hr, ini}}}} */
function scAttrHead(n){return /addition/i.test(n)?n:n+' update'}
function scRev(c,k,t){return (c.rev[t]||{})[k]}
function scKinds(k){      /* small badges: D = design update, C = collateral, B = it contains a bug fix */
  var m={D:['Design update','#dbeafe','#1e40af'],B:['contains a bug fix','#ffe4e6','#9f1239'],C:['Collateral','#ede9fe','#5b21b6']};
  return String(k||'').split('').map(function(x){var q=m[x];return q?'<span title="'+q[0]+'" style="display:inline-block;min-width:16px;text-align:center;background:'+q[1]+';color:'+q[2]+';border-radius:5px;font-size:10px;font-weight:800;margin-right:3px;padding:0 3px">'+x+'</span>':''}).join('');
}
function scRevL(u,n,ini){return n==null?'-':(u?'<a href="'+esc(u+'?p='+n)+'" target="_blank">r'+n+'</a>':'r'+n)+(ini?'*':'')}
function scRng(u,v,f,l){if(!v||v[f]==null)return '-';var s=scRevL(u,v[f],v.ini),L=v[l];return (L!=null&&L!=v[f])?'<span style="white-space:nowrap" title="first -> last recorded revision with this SOCTAG accepted">'+s+' &rarr; '+scRevL(u,L,false)+'</span>':s}      /* first (when the SOCTAG was first accepted) -> last revision still accepting it */
function scTable(i){
  var c=CH2[i].sc,sel=document.querySelector('select.scsel[data-i="'+i+'"]'),k=sel?sel.value:'ALL',rows=c.rows[k]||{},all=k==='ALL';
  var tags=c.tags.slice().reverse().filter(function(t){return rows[t]});
  var cnt=function(e,m,mb){var v=(e.c||{})[m],f=(e.c||{})[mb];return v?'<td><b>'+v+'</b>'+(f?' <span class="meta">('+f+' with bug fix)</span>':'')+'</td>':'<td class="z">-</td>'};
  var h='<table class="sct"><thead><tr><th>SOCTAG</th><th>First release</th><th>Last release</th><th>IP releases</th><th>IPs</th><th>Design updates</th><th>Collaterals</th><th>Updated items</th><th>Project BOM revision</th><th>'+(all?'Per hierarchy':'Hier BOM revision')+'</th><th>Change points</th></tr></thead><tbody>';
  tags.forEach(function(t){
    var e=rows[t],rv=scRev(c,k,t),pc;
    if(all){      /* one folded cell: a small list hierarchy / IP releases / hier BOM revision */
      var hl=c.hs.filter(function(q){return c.rows[q]&&c.rows[q][t]});
      pc='<details><summary>'+hl.length+' hierarchies</summary><table class="sct" style="margin-top:6px"><tbody>'+hl.map(function(q){var v=scRev(c,q,t);return '<tr><td>'+esc(q)+'</td><td><b>'+c.rows[q][t].n+'</b></td><td>'+scRng(c.hu[q],v,'hr','lhr')+'</td></tr>'}).join('')+'</tbody></table></details>';
    }else pc=scRng(c.hu[k],rv,'hr','lhr');
    var up=c.attrs.filter(function(n){return e.a[n]}).map(function(n){return '<span class="chip">'+esc(n)+' <b>'+e.a[n]+'</b></span>'}).join('')||'<span class="meta">-</span>';
    var cp=e.cp||[],one=function(p){return '<div>'+scKinds(p.k)+a(p.u,p.ip+' #'+p.id)+(p.d?' <span class="meta">'+esc(p.d)+'</span>':'')+': '+esc(p.s)+(p.fx?' <i>(bugs fixed: '+esc(p.fx)+')</i>':'')+'</div>'};
    var cph=cp.length?cp.slice(0,3).map(one).join('')+(cp.length>3?'<details><summary>'+(cp.length-3)+' more</summary>'+cp.slice(3).map(one).join('')+'</details>':''):'<span class="meta">none written in the tickets</span>';
    h+='<tr><td><b>'+esc(t)+'</b></td><td>'+esc(e.f||'-')+'</td><td>'+esc(e.l||'-')+'</td><td><b>'+e.n+'</b></td><td>'+e.ips+'</td>'+cnt(e,'d','db')+cnt(e,'k','kb')+'<td style="max-width:260px">'+up+'</td><td>'+scRng(c.pu,rv,'pr','lpr')+'</td><td>'+pc+'</td><td style="min-width:300px;max-width:480px">'+cph+'</td></tr>';
  });
  if(!tags.length)h+='<tr><td colspan="11">No official release ticket with a valid SOCTAG (SOCRTL_x.y.z) for '+(all?'this project':esc(k))+' yet.</td></tr>';
  document.getElementById('sctb'+i).innerHTML=h+'</tbody></table>';
  stickAuto(document.querySelector('#sctb'+i+' table'),1);
  document.getElementById('scn'+i).innerHTML='<div style="margin-top:8px"><b>Legend</b> &nbsp; '+scKinds('D')+' Design update: RTL / IO / BBOX / Port list = YES &nbsp; '+scKinds('C')+' Collateral: any other YES item (META FLOP, DRC, SDC ...) &nbsp; '+
    scKinds('B')+' contains a bug fix (a fix without a YES item counts as a design update)</div>'+
    '<div><b>IP release</b> = one closed release ticket of one IP with the SOCTAG. <b>Updated items</b> = the YES answers.</div>'+
    '<div><b>BOM revisions</b> are recorded at each run (since '+esc(c.since||'the first run')+'), <b>first &rarr; last</b> = the revision when the SOCTAG was first accepted in the BOM &rarr; the last recorded revision that still accepts it (one revision = no change since). <b>*</b> = already accepted at the first recording (the real first revision may be older); <b>-</b> = not the accepted SOCTAG now.</div>';
}
function scInit(i){
  var c=CH2[i].sc,sel=document.querySelector('select.scsel[data-i="'+i+'"]');if(!sel)return;
  sel.innerHTML='<option value="ALL">All hierarchies</option>'+c.hs.map(function(h){return '<option value="'+esc(h)+'">'+esc(h)+'</option>'}).join('');
  sel.onchange=function(){scTable(i)};scTable(i);
  tbAdd(document.querySelector('#sct'+i+' .table-card'),function(){return document.querySelector('#sctb'+i+' table')},function(){return document.getElementById('sctb'+i)},'SOCTAG_overview');
}
function scTipTxt(c,k,t,e,color){      /* the hover card of a point (HTML): title, big number, then sections with a rule between them: releases, BOM revisions, Yes answers, split per hierarchy */
  var cl=function(s){return esc(String(s==null?'':s).split('[').join(' ').split(']').join(' ').split('{').join(' ').split('}').join(' '))},all=k==='ALL',cs='#'+('000000'+color.toString(16)).slice(-6);
  var sec=function(h,b){return '<div style="border-top:1px solid #e2e8f0;margin-top:8px;padding-top:6px"><div style="font-weight:700;color:#0f172a;font-size:11px">'+h+'</div><div style="color:#475569">'+b+'</div></div>'};
  var o='<div style="min-width:250px;max-width:330px;font-family:Inter,Segoe UI,Arial,sans-serif;font-size:12px;line-height:1.5;color:#334155;white-space:normal"><div style="font-weight:800;font-size:13px;color:#0f172a">'+cl(t)+' <span style="font-weight:600;color:'+cs+'">'+(all?'all hierarchies':cl(k))+'</span></div>';
  if(!e)return o+'<div style="color:#94a3b8">no IP release</div></div>';
  o+='<div style="font-size:26px;font-weight:800;color:'+cs+';line-height:1.2">'+e.n+' <span style="font-size:12px;font-weight:500;color:#64748b">IP releases ('+e.ips+' IPs)</span></div>';
  var cn=e.c||{};
  o+=sec('Kind of release','Design updates <b>'+(cn.d||0)+'</b> ('+(cn.db||0)+' with bug fix) &middot; Collaterals <b>'+(cn.k||0)+'</b> ('+(cn.kb||0)+' with bug fix)');
  o+=sec('Releases','first '+cl(e.f||'-')+' &middot; last '+cl(e.l||'-'));
  var rv=scRev(c,k,t),rb;
  if(rv){
    rb='project BOM <b>'+(rv.pr!=null?'r'+rv.pr:'-')+(rv.ini?'*':'')+'</b>';
    if(all){var hb=c.hs.filter(function(z){var v=scRev(c,z,t);return v&&v.hr!=null}).map(function(z){return cl(z)+' r'+scRev(c,z,t).hr});if(hb.length)rb+='<br>hier BOM '+hb.join(' &middot; ')}
    else rb+='<br>hier BOM <b>'+(rv.hr!=null?'r'+rv.hr:'-')+(rv.ini?'*':'')+'</b>';
  }else rb='not recorded (not the accepted SOCTAG now)';
  o+=sec('BOM revisions',rb);
  var at=c.attrs.filter(function(n){return e.a[n]}).map(function(n){return '<span style="display:inline-block;background:#fef3c7;border:1px solid #fcd34d;color:#92400e;border-radius:999px;padding:0 8px;margin:1px 3px 1px 0;font-size:11px">'+cl(scAttrHead(n))+' <b>'+e.a[n]+'</b></span>'});
  if(at.length)o+=sec('Updated (answered YES)',at.join(''));
  var cp=(e.cp||[]).slice(0,4).map(function(p){var s=String(p.s||'');return scKinds(p.k)+cl(p.ip)+' #'+cl(p.id)+': '+cl(s.length>90?s.slice(0,90)+'...':s)});
  if(cp.length)o+=sec('Change points'+((e.cp||[]).length>4?' (4 of '+e.cp.length+')':''),cp.join('<br>'));
  if(all){var ph=c.hs.filter(function(z){return c.rows[z]&&c.rows[z][t]}).map(function(z){return cl(z)+' <b>'+c.rows[z][t].n+'</b>'});if(ph.length)o+=sec('Per hierarchy',ph.join(' &middot; '))}
  return o+'</div>';
}
function scChart(i){      /* area lines: x = SOCTAG (oldest first), y = IP releases; one line for the total and one per hierarchy, ticked / unticked above the chart; the hover shows the details */
  var c=CH2[i].sc,id='sch'+i,box=document.getElementById(id),fb=document.getElementById('scf'+i);
  if(noAm()){noChart(id);return}
  if(!c.tags.length){box.innerHTML='<div class="nochart">No official release ticket with a valid SOCTAG (SOCRTL_x.y.z) yet.</div>';return}
  if(SCR[i]){SCR[i].dispose();SCR[i]=null}
  var names=['ALL'].concat(c.hs),col=function(n){return am5.color(n)},on=names.map(function(n,j){return j<=6}),cc=names.map(function(n,j){return j===0?0x0f172a:PAL[(j-1)%PAL.length]});
  var msel=document.getElementById('scm'+i),MN={n:'IP releases',d:'IP releases with design updates',b:'IP releases with bug fixes',k:'IP releases with collaterals'};
  function mkData(){var m=msel?msel.value:'n';return c.tags.map(function(t){var o={h:t};names.forEach(function(k,j){var e=(c.rows[k]||{})[t];o['v'+j]=e?(m==='n'?e.n:((e.c||{})[m]||0)):0;o['t'+j]=scTipTxt(c,k,t,e,cc[j])});return o})}
  var data=mkData();
  var r=am5.Root.new(id);if(r._logo)r._logo.dispose();SCR[i]=r;r.setThemes([am5themes_Animated.new(r)]);
  var ch=r.container.children.push(am5xy.XYChart.new(r,{layout:r.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none'}));
  var xa=ch.xAxes.push(am5xy.CategoryAxis.new(r,{categoryField:'h',renderer:am5xy.AxisRendererX.new(r,{minGridDistance:28}),tooltip:am5.Tooltip.new(r,{})}));
  xa.get('renderer').labels.template.setAll({rotation:-40,centerY:am5.p50,centerX:am5.p100,fontSize:11});
  var ya=ch.yAxes.push(am5xy.ValueAxis.new(r,{renderer:am5xy.AxisRendererY.new(r,{}),min:0}));
  var yl=am5.Label.new(r,{rotation:-90,text:MN[msel?msel.value:'n'],y:am5.p50,centerX:am5.p50,fontSize:11});ya.children.unshift(yl);
  xa.data.setAll(data);
  var cu=am5xy.XYCursor.new(r,{behavior:'none'});ch.set('cursor',cu);
  var ss=names.map(function(k,j){
    var tt=am5.Tooltip.new(r,{getFillFromSprite:false,labelHTML:'{t'+j+'}',pointerOrientation:'horizontal'});
    tt.get('background').setAll({fill:col(0xffffff),fillOpacity:1,stroke:col(cc[j]),strokeOpacity:1,strokeWidth:2,shadowColor:col(0x0f172a),shadowBlur:14,shadowOpacity:0.25,shadowOffsetY:4});
    var SM=am5xy.SmoothedXLineSeries||am5xy.LineSeries;      /* smoothed lines; the hierarchies are STACKED areas (their sum is the height), the total is a dark line on top */
    var s=ch.series.push(SM.new(r,{name:j?k:'Total',xAxis:xa,yAxis:ya,valueYField:'v'+j,categoryXField:'h',stacked:j>0,tension:0.6,stroke:col(j?0xffffff:cc[j]),fill:col(cc[j]),tooltip:tt}));
    s.fills.template.setAll({visible:j>0,fillOpacity:0.85});
    s.strokes.template.setAll({strokeWidth:j===0?3:1.5});
    if(j===0)s.bullets.push(function(){return am5.Bullet.new(r,{sprite:am5.Circle.new(r,{radius:4,fill:col(cc[j]),stroke:col(0xffffff),strokeWidth:1})})});
    s.data.setAll(data);
    return s;
  });
  if(ss[0]&&ss[0].toFront)ss[0].toFront();
  ss.forEach(function(s,j){if(!on[j])s.hide(0)});
  function vis(){return ss.filter(function(s,j){return on[j]})}
  cu.set('snapToSeries',vis());
  fb.innerHTML=names.map(function(k,j){return '<label><input type="checkbox" data-j="'+j+'"'+(on[j]?' checked':'')+'> <span style="display:inline-block;width:10px;height:10px;border-radius:3px;background:#'+('000000'+cc[j].toString(16)).slice(-6)+'"></span> '+(j?esc(k):'<b>Total</b>')+'</label>'}).join(' ')+
    ' &nbsp; <a href="#" data-all="1">all</a> &middot; <a href="#" data-all="0">none</a>';
  function setOn(j,v){on[j]=v;if(v)ss[j].show();else ss[j].hide()}
  if(msel)msel.onchange=function(){data=mkData();yl.set('text',MN[msel.value]);xa.data.setAll(data);ss.forEach(function(s){s.data.setAll(data)})};
  fb.onchange=function(e){var x=e.target;if(!x||x.getAttribute('data-j')==null)return;setOn(+x.getAttribute('data-j'),x.checked);cu.set('snapToSeries',vis())};
  fb.onclick=function(e){var q=e.target.closest&&e.target.closest('a[data-all]');if(!q)return;e.preventDefault();var v=q.getAttribute('data-all')==='1';
    [].forEach.call(fb.querySelectorAll('input'),function(x){x.checked=v;setOn(+x.getAttribute('data-j'),v)});cu.set('snapToSeries',vis())};
}
function ipHash(){var m=/[#&]ip=([^&]+)/.exec(location.hash);if(!m)return;var t=decodeURIComponent(m[1]).toLowerCase(),ks=Object.keys(D).filter(function(k){return /^i[0-9]+:/.test(k)&&String(D[k].m||'').toLowerCase()===t});if(ks.length)ipPanel(ks[0])}      /* BOM_Summary.html#ip=<module>: opens the IP panel (link of the Chip Explorer) */
function initAll(){CH2.forEach(function(c,i){scInit(i)});initCharts();ipHash();window.addEventListener('hashchange',ipHash)}
if(window.am5&&am5.ready)am5.ready(initAll);else window.addEventListener('load',initAll);
""".replace('__D__', json.dumps(D).replace('</', '<\\/')).replace('__L__', json.dumps(L).replace('</', '<\\/')).replace('__CH2__', json.dumps(CH2).replace('</', '<\\/')).replace(
        '__CH__', json.dumps(CH).replace('</', '<\\/')).replace('__CATS__', json.dumps(BOM_CATS).replace('</', '<\\/')).replace('__REC__', json.dumps(REC).replace('</', '<\\/')).replace('__H__', json.dumps(H).replace('</', '<\\/')).replace('__HU__', json.dumps(HU).replace('</', '<\\/'))
    page = ('<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>BOM summary</title>'
            '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap" rel="stylesheet">'
            '<link rel="stylesheet" href="https://cdn.datatables.net/1.11.5/css/jquery.dataTables.min.css">'
            '<script src="https://code.jquery.com/jquery-3.5.1.min.js"></script><script src="https://cdn.datatables.net/1.11.5/js/jquery.dataTables.min.js"></script>'
            '<script src="https://cdn.jsdelivr.net/npm/html2canvas@1.4.1/dist/html2canvas.min.js"></script><script src="https://cdn.amcharts.com/lib/5/index.js"></script><script src="https://cdn.amcharts.com/lib/5/xy.js"></script>'
            '<script src="https://cdn.amcharts.com/lib/5/percent.js"></script><script src="https://cdn.amcharts.com/lib/5/themes/Animated.js"></script>'
            '<style>__CSS__</style></head><body><div class="wrap"><div class="top-nav"><a id="backButton" href="../Summary.html">&larr; Back to dashboard</a>'
            '<span><input id="f" placeholder="Filter all tables (IP, hierarchy, status, ticket ...)"> <button type="button" id="fclr">Clear all filters</button>'
            '</span></div><div id="cfb"></div>'
            '<div class="meta">Generated __TIME__ by __USER__ &mdash; IP BOM &rarr; hierarchy BOM (soc) &rarr; project BOM (soc)</div>__BODY__</div>'
            '<div id="msg"><input class="mss" placeholder="Search values..."><div class="msa"><a href="#" class="msall">Select all</a><a href="#" class="msnone">Clear</a></div><div class="msl"></div><div class="msfoot" style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px"><button type="button" class="mscn" style="border:1px solid #cbd5e1;background:#fff;border-radius:8px;padding:4px 12px;font-weight:700;cursor:pointer">Cancel</button><button type="button" class="msok" style="border:1px solid #2563eb;background:#2563eb;color:#fff;border-radius:8px;padding:4px 14px;font-weight:700;cursor:pointer">OK</button></div></div>'
            '<div id="selbar"><span class="selmsg"><b id="selcnt">0</b> BOM files ticked</span><button type="button" class="rfb" id="rfopen">&#10133; Create IP release ticket</button><a href="#" id="selclr">clear selection</a></div>'
            '<div id="pnl"><div id="ph"><span id="pt"></span><button id="px">Close &times;</button></div><div id="pb"></div></div><script>__JS__</script></body></html>')
    for k, v in (('__CSS__', css), ('__TIME__', datetime.now().strftime('%Y-%m-%d %H:%M')), ('__USER__', html_escape(username)), ('__BODY__', body), ('__JS__', js)):
        page = page.replace(k, v)
    _write_chip_status(D)                # chip_status.json: the status of every IP for the Chip Explorer page
    dest = dest or STAGE                 # normal run: staging folder (published at the end); --bom_only: the live folder
    os.makedirs(dest, exist_ok=True)
    page = with_theme(page)
    with open(os.path.join(dest, BOM_PAGE + '.tmp'), 'w', encoding='utf-8') as fh:
        fh.write(page)
    os.replace(os.path.join(dest, BOM_PAGE + '.tmp'), os.path.join(dest, BOM_PAGE))
    print(f'### {outdir}/{BOM_PAGE} written ({len(BOM_DATA)} project(s)) ###')

if args.bom_sum:
    _bom_ok = bom_sum_run(args.bom_sum)
    if args.bom_only.strip().lower() in ('yes', 'y', 'true', '1'):
        if _bom_ok:
            bom_write_page({}, outdir)
        sys.exit(0 if _bom_ok else 1)

# E.g: 23456;HVSR22.*GPU
### ISSUE_IDS: Will summarizing the tickets (Redmine description) + monitoring (HTML) ###
ISSUE_IDS = [x.strip() for x in re.split(r';',str(tickets)) if re.search(r'^\d+$',x.strip())]
ISSUE_IDS = list(set(ISSUE_IDS))
### NON_ISSUES: Will monitoring (HTML) only ###
NONE_ISSUES = [x.strip() for x in re.split(r';',str(tickets)) if (x.strip() not in ISSUE_IDS and x.strip())]
NONE_ISSUES = list(set(NONE_ISSUES))

### ALL ###
ALL = []
issue_sum_dict = {}
### Optional "Name" column of a Configuration sheet = sub-group of the sheet (big group) in the Summary page ###
cur_row_name = ''           # Name of the Configuration row being read (set by the row loop)
issue_name_dict = {}        # same keys as issue_sheet_dict -> Name of the row that registered the ticket / pattern
cur_entry_name = ''         # Name of the Configuration row whose tickets are being read right now (bug / IP release / Jira hierarchy sheets)
sheet_ticket_names = {}     # hierarchy sheets: sheet -> {ticket id: {Name, ...}} ('' = row without a Name)
sheet_name_order = {}       # hierarchy sheets: sheet -> [Name, ...] in the order of the Configuration rows

def note_ticket_name(sheet, tid):
    """Remember under which Name (Configuration row) a ticket of a hierarchy sheet was found."""
    sheet_ticket_names.setdefault(sheet, {}).setdefault(tid, set()).add(cur_entry_name)
    order = sheet_name_order.setdefault(sheet, [])
    if cur_entry_name and cur_entry_name not in order:
        order.append(cur_entry_name)

def cfg_row_name(df, idx):
    """Value of the 'Name' column (any case) of row idx of a Configuration sheet; '' when there is no such column or it is empty."""
    for c in df.columns:
        if str(c).replace('\xa0', ' ').strip().lower() == 'name':
            v = df.loc[idx, c]
            if isinstance(v, pd.Series):
                v = v.iloc[0]
            s = '' if pd.isna(v) else str(v).strip()
            return '' if s in ('-', 'nan', 'NaN', 'None') else s
    return ''

class _SheetDict(dict):
    """issue_sheet_dict: every ticket / pattern registered for a sheet also remembers the Name of its Configuration row."""
    def __setitem__(self, k, v):
        dict.__setitem__(self, k, v)
        if cur_row_name:
            issue_name_dict[k] = cur_row_name
        else:
            issue_name_dict.pop(k, None)

def name_of_entry(key):
    """Sub-group (Name) of a Summary entry; the key may be an int / numeric text ticket id or a generated entry name."""
    for k in (key, str(key)):
        if k in issue_name_dict:
            return issue_name_dict[k]
    try:
        return issue_name_dict.get(int(float(key)), '')
    except (TypeError, ValueError):
        return ''

issue_sheet_dict = _SheetDict()
issue_group_dict = {}
issue_related_id_dict = {}


### Read the redmine ticket ###
redmine = Redmine(base_redmine_url, username=username, password=password,requests={'verify': False})

#-----------------------------------------------------------------------------------------------------#
# Extract and print project IDs and names
redmine_projects_dict = {}
if not os.path.exists('redmine_project_data.json'):
    redmine_projects = redmine.project.all()
    for project in redmine_projects:
        redmine_projects_dict[project.name] = project.id
    with open('redmine_project_data.json', 'w') as json_file:
        json.dump(redmine_projects_dict,json_file,indent=4)
else:
    with open('redmine_project_data.json', 'r') as json_file:
        redmine_projects_dict = json.load(json_file) 
#-----------------------------------------------------------------------------------------------------#
# Get all users associated with the project
redmine_users_dict = {}
# Write dictionary to JSON file
if not os.path.exists('redmine_user_data.json'):
    for membership in redmine.project.get(redmine_projects_dict['[AI_acc]_R-CarAI_acc']).memberships:
        if hasattr(membership,'user'):
            user_id = membership.user.id  # Get user ID from membership
            user = redmine.user.get(user_id)  # Fetch user details to access email and name
            redmine_users_dict[str(user)] = user_id
    with open('redmine_user_data.json', 'w') as json_file:
        json.dump(redmine_users_dict, json_file, indent=4)
else:
    with open('redmine_user_data.json', 'r') as json_file:
        redmine_users_dict = json.load(json_file)
#-----------------------------------------------------------------------------------------------------#
# Get the email
redmine_email_dict = {}
if not os.path.exists('redmine_email_data.json'):
    for user_name, user_id in redmine_users_dict.items():
        user = redmine.user.get(user_id)
        user_mail = user.mail
        redmine_email_dict[user_mail] = user_id
    with open('redmine_email_data.json', 'w') as json_file:
        json.dump(redmine_email_dict, json_file, indent=4)
else:
    with open('redmine_email_data.json', 'r') as json_file:
        redmine_email_dict = json.load(json_file)
### Merge all user_name, user_emal into one dictionary ###
redmine_users_dict = redmine_users_dict | redmine_email_dict
#-----------------------------------------------------------------------------------------------------#
# Extract and print tracker IDs and names
redmine_trackers_dict = {}
if not os.path.exists('redmine_tracker_data.json'):
    for tracker in redmine.tracker.all():
        redmine_trackers_dict[tracker.name] = tracker.id
    with open('redmine_tracker_data.json', 'w') as json_file:
        json.dump(redmine_trackers_dict,json_file,indent=4)
else:
    with open('redmine_tracker_data.json', 'r') as json_file:
        redmine_trackers_dict = json.load(json_file) 
#-----------------------------------------------------------------------------------------------------#
# Extract and print tracker priorities id
if not os.path.exists('redmine_priority_data.json'):
    priorities = redmine.enumeration.filter(resource='issue_priorities')
    redmine_priority_dict = {}
    for priority in priorities:
        redmine_priority_dict[priority.name] = priority.id
    with open('redmine_priority_data.json', 'w') as json_file:
        json.dump(redmine_priority_dict,json_file,indent=4)
else:
    with open('redmine_priority_data.json', 'r') as json_file:
        redmine_priority_dict = json.load(json_file)
#-----------------------------------------------------------------------------------------------------#
# Extract status_id
if not os.path.exists('redmine_status_data.json'):
    redmine_status_dict = {}
    for status in redmine.issue_status.all():
        redmine_status_dict[status.name] = status.id
    with open('redmine_status_data.json', 'w') as json_file:
        json.dump(redmine_status_dict,json_file,indent=4)
else:
    with open('redmine_status_data.json', 'r') as json_file:
        redmine_status_dict = json.load(json_file)

#-----------------------------------------------------------------------------------------------------#
### Process the data from config excel file ###
if config_file != '' and config_sheet != '':
    sheets = config_sheet.split(';')
    filter_criteria = dict()
    ### Load the excel ###
    xff = config_file
    xf = 'tmp.xlsx'
    status_file_tmp = 'status_tmp.xlsx'
    status_file_is_updated = 0
    wb = ''
    ws = ''
    if(os.path.exists(status_file)): 
        # copy a backup file
        shutil.copy2(status_file, status_file_tmp)
        #wb = Workbook(xf)
        #ws = wb.create_sheet(module)
        wbstatus = load_workbook(status_file_tmp)
        wsstatus = wbstatus[status_sheet]
        status_df = pd.read_excel(status_file_tmp,sheet_name=status_sheet.strip())
        status_df.replace({None: "None"}, inplace=True)  # Ensures NaN is not mistakenly replaced
        # Find the row index where a column contains "ID" (header row)
        header_row_index = status_df[status_df.eq("Milestone").any(axis=1)].index[0]
        # Set the found row as header
        status_df.columns = status_df.iloc[header_row_index]  # Set new column names
        scol = 2
        srow = status_df.shape[0] + 2
    if(os.path.exists(xff)): 
        # copy a backup file
        shutil.copy2(xff, xf)
        #wb = Workbook(xf)
        #ws = wb.create_sheet(module)
        wb = load_workbook(xf)
    for sheet in sheets:
        ### Read excel dataframe ###
        sheet = sheet.strip()
        if sheet != 'Guideline':
            df = pd.read_excel(config_file,sheet_name=sheet.strip())
            ws = wb[sheet]
            col = 1
            row = 2
            for rw in df.itertuples():
                idx = rw[0]
                cur_row_name = cfg_row_name(df, idx)          # optional "Name" column: sub-group of this sheet in the Summary
                ### Write the whole row to excel
                for cell in rw[1:]:
                    if rw[1] != 'Summarize' and  rw[1] != 'Monitor' and rw[1] != 'MonitorPrj' and col == 1:
                        ws.cell(row,1).value = 'None'
                    else:
                        ws.cell(row,col).value = cell
                    col += 1
                col = 1
                row += 1
                ### None ###
                if df.loc[idx,'Action'] == 'None':
                    pass
                ### Create ###
                elif df.loc[idx,'Action'] == 'Create':
                    if pd.isna(df.loc[idx,'ID']) or df.loc[idx,'ID'] == '-':
                        if pd.notna(df.loc[idx,'ProjectName']) and df.loc[idx,'ProjectName'] != '-':
                            # Create tickets
                            new_issue = create_new_ticket(redmine=redmine,
                                            project_id=redmine_projects_dict.get(str(df.loc[idx,'ProjectName']),''),
                                            parent_issue_id=re.sub('#*','',str(df.loc[idx,'ParentID'])),
                                            tracker_id=redmine_trackers_dict.get(df.loc[idx,'Tracker'],redmine_trackers_dict['Original issue']),
                                            subject=df.loc[idx,'Subject'],
                                            description=df.loc[idx,'Description'],
                                            assignee_id=redmine_users_dict.get(df.loc[idx,'Assignee'],''),
                                            watcher_id=df.loc[idx,'Watcher'],
                                            priority_id=redmine_priority_dict.get(df.loc[idx,'Priority'],redmine_priority_dict['Normal']),
                                            start_date=convert_to_redmine_format(str(df.loc[idx,'Start Date'])),
                                            due_date=convert_to_redmine_format(str(df.loc[idx,'Due Date'])),
                                            )
                            if new_issue != 'ERROR':
                                new_issue_id = new_issue.id 
                                # Update checklist
                                for checklist in str(df.loc[idx,'Checklist']).split(';'):
                                    if checklist:
                                        if re.search(r'^\s*\[Delete\]',checklist):
                                            add_or_update_checklist(issue_id=new_issue_id,checklist_subject=checklist,delete=True)
                                        else:
                                            add_or_update_checklist(issue_id=new_issue_id,checklist_subject=checklist,delete=False)
                                ### Update the configure excel file ###
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                ws.cell(row,3).value = str(new_issue_id)
                                row += 1
                            else:
                                print('--> ERROR: Something is wrong. Skip creating this ticket')
                        else:
                            print('--> ERROR: No valid ProjectName is provided. Skip creating this ticket')
                ### Update ###           
                elif df.loc[idx,'Action'] == 'Update':
                    if pd.notna(df.loc[idx,'ID']) and df.loc[idx,'ID'] != '-':
                        update_status = update_ticket(redmine=redmine,
                            issue_id=re.sub('#*','',str(df.loc[idx,'ID'])),
                            project_id=redmine_projects_dict.get(str(df.loc[idx,'ProjectName']),''),
                            parent_issue_id=re.sub('#*','',str(df.loc[idx,'ParentID'])),
                            subject=df.loc[idx,'Subject'],
                            description=df.loc[idx,'Description'],
                            comment=df.loc[idx,'Comment'],
                            assignee_id=redmine_users_dict.get(df.loc[idx,'Assignee'],''),
                            priority_id=redmine_priority_dict.get(df.loc[idx,'Priority'],''),
                            tracker_id=redmine_trackers_dict.get(df.loc[idx,'Tracker'],''),
                            status_id=redmine_status_dict.get(df.loc[idx,'Status'],''),
                            start_date=convert_to_redmine_format(str(df.loc[idx,'Start Date'])),
                            due_date=convert_to_redmine_format(str(df.loc[idx,'Due Date'])),
                            watcher_id=df.loc[idx,'Watcher'],
                            )
                        ### Update the configure excel file ###
                        row -= 1
                        ws.cell(row,col).value = 'None'
                        row += 1
                ### Summarize -> Status to HTML + summarize all subtickets/related tickets to the description ###
                elif df.loc[idx,'Action'] == 'Summarize':
                    if pd.notna(df.loc[idx,'ID']) and df.loc[idx,'ID'] != '-' and df.loc[idx,'ID'] not in ISSUE_IDS:
                        ISSUE_IDS.append(int(float(df.loc[idx,'ID'])))
                        issue_sheet_dict[int(float(df.loc[idx,'ID']))] = sheet
                ### Monitor -> Status to HTML only ###
                elif df.loc[idx,'Action'] == 'Monitor' or df.loc[idx,'Action'] == 'Get' or df.loc[idx,'Action'] == 'Get with children' or df.loc[idx,'Action'] == 'MonitorPrj':
                    ### Monitor specific tickets having the  known ID ###
                    if pd.notna(df.loc[idx,'ID']) and df.loc[idx,'ID'] != '-' and df.loc[idx,'ID'] not in NONE_ISSUES:
                        # store LinktoID
                        if 'LinktoID' in df.columns:
                            issue_related_id_dict[int(float(df.loc[idx,'ID']))] = None
                            if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                issue_related_id_dict[int(float(df.loc[idx,'ID']))] = int(float(df.loc[idx,'LinktoID']))
                        if df.loc[idx,'Action'] == 'Monitor':
                            NONE_ISSUES.append(int(float(df.loc[idx,'ID'])))
                            issue_sheet_dict[int(float(df.loc[idx,'ID']))] = sheet
                        if df.loc[idx,'Action'] == 'MonitorPrj':
                            NONE_ISSUES.append("MonitorPrj"+str(int(float(df.loc[idx,'ID']))))
                            issue_sheet_dict[int(float(df.loc[idx,'ID']))] = sheet
                        if df.loc[idx,'Action'] == 'Get':
                            ### Write infor to excel ###
                            row -= 1
                            ws.cell(row,col).value = 'None'
                            get_ticket_to_excel(int(float(df.loc[idx,'ID'])),row,col)
                            row += 1
                            if get_related_tickets_en.lower() == 'yes':
                                related_issue_ids = get_related_tickets(redmine.issue.get(int(float(df.loc[idx,'ID']))))
                                for related_issue_id in related_issue_ids:
                                    get_ticket_to_excel(related_issue_id,row,col)
                                    row += 1
                        if df.loc[idx,'Action'] == 'Get with children':
                            ### Write infor to excel ###
                            row -= 1
                            ws.cell(row,col).value = 'None'
                            issue = redmine.issue.get(int(float(df.loc[idx,'ID'])))
                            get_ticket_to_excel(issue.id,row,col)
                            row += 1
                            if hasattr(issue,'children'):
                                for child_issue in issue.children:
                                    get_ticket_to_excel(child_issue.id,row,col)
                                    row += 1
                            if get_related_tickets_en.lower() == 'yes':
                                related_issue_ids = get_related_tickets(issue)
                                for related_issue_id in related_issue_ids:
                                    get_ticket_to_excel(related_issue_id,row,col)
                                    row += 1
                    ### Monitor tickets by filtering if we don't know the ID or want to filter by regex ###
                    else:
                        subject_pattern = df.loc[idx,'Subject']
                        assignee_pattern = df.loc[idx,'Assignee']
                        if pd.notna(df.loc[idx,'Subject']) and df.loc[idx,'Subject'] != '-':
                            filter_criteria[subject_pattern] = {
                                'project_id':  extract_values(str(df.loc[idx,'ProjectName']),redmine_projects_dict),
                                'assigned_to_id': extract_values(str(assignee_pattern)),
                                'status_id': extract_values(str(df.loc[idx,'Status']),redmine_status_dict),
                                'tracker_id': extract_values(str(df.loc[idx,'Tracker']),redmine_trackers_dict),
                                'priority_id': extract_values(str(df.loc[idx,'Priority']),redmine_priority_dict),
                                'parent_id': int(float(re.sub('#*','',str(df.loc[idx,'ParentID'])))) if pd.notna(df.loc[idx,'ParentID']) else None,
                                'subject_pattern': subject_pattern 
                            }
                            if df.loc[idx,'Action'] == 'Monitor':
                                NONE_ISSUES.append(subject_pattern)
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[subject_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[subject_pattern] = int(float(df.loc[idx,'LinktoID']))
                                issue_sheet_dict[subject_pattern] = sheet
                            if df.loc[idx,'Action'] == 'MonitorPrj':
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[subject_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[subject_pattern] = int(float(df.loc[idx,'LinktoID']))
                                NONE_ISSUES.append("MonitorPrj"+subject_pattern)
                                issue_sheet_dict[subject_pattern] = sheet
                            if df.loc[idx,'Action'] == 'Get':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[subject_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1

                            if df.loc[idx,'Action'] == 'Get with children':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[subject_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if hasattr(issue,'children'):
                                        for child_issue in issue.children:
                                            get_ticket_to_excel(child_issue.id,row,col)
                                            row += 1
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1
                        elif pd.notna(df.loc[idx,'Assignee']) and df.loc[idx,'Assignee'] != '-':
                            filter_criteria[assignee_pattern] = {
                                'project_id':  extract_values(str(df.loc[idx,'ProjectName']),redmine_projects_dict),
                                'assigned_to_id': extract_values(str(assignee_pattern)),
                                'status_id': extract_values(str(df.loc[idx,'Status']),redmine_status_dict),
                                'tracker_id': extract_values(str(df.loc[idx,'Tracker']),redmine_trackers_dict),
                                'priority_id': extract_values(str(df.loc[idx,'Priority']),redmine_priority_dict),
                                'parent_id': int(float(re.sub('#*','',str(df.loc[idx,'ParentID'])))) if pd.notna(df.loc[idx,'ParentID']) else None,
                                'subject_pattern': subject_pattern 
                            }
                            if df.loc[idx,'Action'] == 'Monitor':
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[assignee_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[assignee_pattern] = int(float(df.loc[idx,'LinktoID']))
                                NONE_ISSUES.append(assignee_pattern)
                                issue_sheet_dict[assignee_pattern] = sheet
                            if df.loc[idx,'Action'] == 'MonitorPrj':
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[assignee_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[assignee_pattern] = int(float(df.loc[idx,'LinktoID']))
                                NONE_ISSUES.append("MonitorPrj"+assignee_pattern)
                                issue_sheet_dict[assignee_pattern] = sheet
                            if df.loc[idx,'Action'] == 'Get':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[assignee_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1
                            if df.loc[idx,'Action'] == 'Get with children':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[assignee_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if hasattr(issue,'children'):
                                        for child_issue in issue.children:
                                            get_ticket_to_excel(child_issue.id,row,col)
                                            row += 1
                            
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1
                        elif pd.notna(df.loc[idx,'Tracker']) and df.loc[idx,'Tracker'] != '-':
                            tracker_pattern = re.sub(r'[\s;]+', '_', str(df.loc[idx,'Tracker'])).strip('_')
                            filter_criteria[tracker_pattern] = {
                                'project_id':  extract_values(str(df.loc[idx,'ProjectName']),redmine_projects_dict),
                                'assigned_to_id': extract_values(str(assignee_pattern)),
                                'status_id': extract_values(str(df.loc[idx,'Status']),redmine_status_dict),
                                'tracker_id': extract_values(str(df.loc[idx,'Tracker']),redmine_trackers_dict),
                                'priority_id': extract_values(str(df.loc[idx,'Priority']),redmine_priority_dict),
                                'parent_id': int(float(re.sub('#*','',str(df.loc[idx,'ParentID'])))) if pd.notna(df.loc[idx,'ParentID']) else None,
                                'subject_pattern': subject_pattern 
                            }
                            if df.loc[idx,'Action'] == 'Monitor':
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[tracker_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[tracker_pattern] = int(float(df.loc[idx,'LinktoID']))
                                NONE_ISSUES.append(tracker_pattern)
                                issue_sheet_dict[tracker_pattern] = sheet
                            if df.loc[idx,'Action'] == 'MonitorPrj':
                                # store LinktoID
                                if 'LinktoID' in df.columns:
                                    issue_related_id_dict[tracker_pattern] = None
                                    if pd.notna(df.loc[idx,'LinktoID']) and df.loc[idx,'LinktoID'] != '-':
                                        issue_related_id_dict[tracker_pattern] = int(float(df.loc[idx,'LinktoID']))
                                NONE_ISSUES.append("MonitorPrj"+tracker_pattern)
                                issue_sheet_dict[tracker_pattern] = sheet
                            if df.loc[idx,'Action'] == 'Get':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[tracker_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1
                            if df.loc[idx,'Action'] == 'Get with children':
                                row -= 1
                                ws.cell(row,col).value = 'None'
                                row += 1
                                filtered_issues = fetch_issues(filter_criteria[tracker_pattern])
                                for issue in filtered_issues:
                                    get_ticket_to_excel(issue.id,row,col)
                                    row += 1
                                    if hasattr(issue,'children'):
                                        for child_issue in issue.children:
                                            get_ticket_to_excel(child_issue.id,row,col)
                                            row += 1
                            
                                    if get_related_tickets_en.lower() == 'yes':
                                        related_issue_ids = get_related_tickets(issue)
                                        for related_issue_id in related_issue_ids:
                                            get_ticket_to_excel(related_issue_id,row,col)
                                            row += 1
                        else:
                            print('**Error: at least specify subject ID, or subject patterns or assignee patterns or Tracker for filterring')
                            exit()
    ### Save the workbook ###                
    wb.save(xf)
    shutil.copy(xf,xff)
    os.remove(xf)
    
#-----------------------------------------------------------------------------------------------------#
### Process the ISSUE_IDS ###
if ISSUE_IDS:
    for ISSUE_ID in ISSUE_IDS:
        print(f'### Processing {ISSUE_ID} ###')
        cur_entry_name = name_of_entry(ISSUE_ID)          # Name of the Configuration row
        ALL.append({'ticket':ISSUE_ID})
        issue_sum_dict[ISSUE_ID] = {'ID':'',
                                            'Subject':'',
                                            'Assignee':'',
                                            'Open':0,
                                            'Close':0,
                                            'OverDueDate':0
                                            }
        issue_sheet = issue_sheet_dict.get(ISSUE_ID,'Others')
        current_sheet = issue_sheet
        if issue_group_dict.get(issue_sheet):
            issue_group_dict[issue_sheet].append(ISSUE_ID)
        else:
            issue_group_dict[issue_sheet] = [ISSUE_ID]
        #-----------------------------------------------------------------------------------------------------#
        # Retrieve the parent issue (replace 123 with the actual issue ID)
        parent_issue = redmine.issue.get(ISSUE_ID, include='children')
        parent_project = parent_issue.project
        parent_project = redmine.project.get(parent_project.id,include='memberships')
        related_issue_list = []
        if get_related_tickets_en.lower() == 'yes':
            related_issue_ids = get_related_tickets(parent_issue)
            prefetch_issues(related_issue_ids)
            related_issue_list = [get_issue(x) for x in related_issue_ids]
        else:
            related_issue_list = []


        #-----------------------------------------------------------------------------------------------------#
        # # Start HTML content
        html_content = ''
        ### HTML for opened tickets ###
        html_content_open = html_content
        ### HTML for closed tickets ###
        html_content_close = html_content
        ### HTML for overduedate tickets ###
        html_content_overduedate = html_content
        #-----------------------------------------------------------------------------------------------------#
        # Create redmine description table information in markdown format
        markdown_table_header = '|{background: #0096FF; color: white}.ID |{background: #0096FF; color: white}.Tracker |{background: #0096FF; color: white}.Subject |{background: #0096FF; color: white}.Status|{background: #0096FF; color: white}.%Done|{background: #0096FF; color: white}.Priority|{background: #0096FF; color: white}.Assignee|{background: #0096FF; color: white}.Start Date|{background: #0096FF; color: white}.Due Date|\n'
        markdown_table = markdown_table_header
        #-----------------------------------------------------------------------------------------------------#
        #-----------------------------------------------------------------------------------------------------#
        # Update the parent issue's description
        if hasattr(parent_issue, 'description'):
            existing_description = parent_issue.description
            new_description = ''
            # Define the start and end patterns for the summary table
            summary_start_pattern = r'h2. Subticket Summary Table'
            summary_end_pattern = r'h2. End Subticket Summary Table'  
            gen_start_pattern = r'^.*\s+Generate New Tickets'
            gen_end_pattern = r'^.*\s+End Generate New Tickets'

            # Create the full regex pattern to find the section to replace
            description_lines = existing_description.splitlines()
            get_description_en = 1
            gen_ticket_en = 0
            for line in description_lines:
                if re.match(gen_end_pattern,line):
                    get_description_en = 1
                    gen_ticket_en = 0
                    # new_description = f"{new_description}\nh2. End Generate New Tickets"
                    new_description = f"{new_description}\n{line}"
                elif re.match(gen_start_pattern, line):
                    get_description_en = 1
                    gen_ticket_en = 1
                    if new_description != '':
                        new_description = f"{new_description}\n{line}"
                    else:
                        new_description = f"{line}"
                # Should be ID, Tracker, Subject, Description, Assignee, Watcher, Priority, Start Date, Due Date, Status
                elif gen_ticket_en and (pt:=re.match(rf'\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|(.*)\|',line)):
                    gen_act = pt.group(1).strip()
                    gen_id = pt.group(2).strip()
                    gen_tracker = pt.group(3).strip()
                    gen_subject = pt.group(4).strip()
                    gen_description = pt.group(5).strip()
                    gen_assignee = pt.group(6).strip()
                    gen_watcher = pt.group(7).strip()
                    gen_priority = pt.group(8).strip()
                    gen_startdate = pt.group(9).strip()
                    gen_duedate = pt.group(10).strip()
                    gen_status = pt.group(11).strip()
                    #
                    assignee_id = redmine_users_dict.get(gen_assignee,'')
                    priority_id = redmine_priority_dict.get(gen_priority,'')
                    tracker_id = redmine_trackers_dict.get(gen_tracker,'')
                    status_id = redmine_status_dict.get(gen_status,'')

                    if gen_id != 'ID':
                        gen_startdate = convert_to_redmine_format(gen_startdate)
                        gen_duedate = convert_to_redmine_format(gen_duedate)

                    if gen_id == "ID":
                        pass
                    elif re.match(rf'#\d+',str(gen_id)) and gen_act == "Create":
                        pass
                    elif gen_act == "Create":
                        # Create tickets
                        new_issue = create_new_ticket(redmine=redmine,
                                        project_id=parent_issue.project.id,
                                        parent_issue_id=parent_issue.id,
                                        subject=gen_subject,
                                        description=gen_description,
                                        assignee_id=assignee_id,
                                        priority_id=priority_id,
                                        tracker_id=tracker_id,
                                        due_date=gen_duedate,
                                        start_date=gen_startdate,
                                        watcher_id=gen_watcher,
                                        )
                        if new_issue != 'ERROR':
                            new_issue_id = new_issue.id
                            line = re.sub(f'\|{gen_act}\|{gen_id}\|',f'|{gen_act}|#{new_issue_id}|',line)
                        else:
                            print('--> ERROR: Something is wrong. Skip creating this ticket')
                    elif gen_act == "Delete": # currently is not worked as its forbiden
                        delete_ticket(redmine,re.sub('#*','',int(float(gen_id))))
                    elif gen_act == "Update":
                        update_status = update_ticket(redmine=redmine,
                                issue_id=int(float(re.sub('#*','',gen_id))),
                                parent_issue_id='',
                                subject=gen_subject,
                                description=gen_description,
                                comment='',
                                assignee_id=assignee_id,
                                priority_id=priority_id,
                                tracker_id=tracker_id,
                                status_id=status_id,
                                due_date=gen_duedate,
                                start_date=gen_startdate,
                                watcher_id=gen_watcher,
                                project_id=extract_values(str(df.loc[idx,'ProjectName']),redmine_projects_dict),
                                )
                        line = re.sub(f'\|{gen_act}\|{gen_id}\|',f'|{gen_act}->{update_status}|{gen_id}|',line)
                    #
                    new_description = f'{new_description}\n{line}'
                    
                elif re.match(summary_start_pattern, line):
                    get_description_en = 0
                    if new_description != '':
                        # new_description = f"{new_description}\nh2. Subticket Summary Table\n\n{markdown_table}\nh2. End Subticket Summary Table"
                        new_description = f"{new_description}\n{line}\n\n{markdown_table}"
                    else:
                        new_description = f"{line}\n\n{markdown_table}\n"
                elif re.match(summary_end_pattern,line):
                    get_description_en = 1
                    new_description = f"{new_description}\n{line}"
                elif get_description_en:
                    if new_description != '':
                        new_description = f'{new_description}\n{line}'
                    else:
                        new_description = f'{line}'
            if not re.search(summary_start_pattern,new_description):
                if new_description != '':
                    new_description = f"{new_description}\n\n{summary_start_pattern}\n\n{markdown_table}\n{summary_end_pattern}"
                else:
                    new_description = f"{summary_start_pattern}\n\n{markdown_table}\n{summary_end_pattern}"

        else:
            new_description = f"{summary_start_pattern}\n\n{markdown_table}\n{summary_end_pattern}"

        #-----------------------------------------------------------------------------------------------------#
        ### Summary subticket status by: ###
        ### Loop through subtickets and add them to the HTML table ###
        if hasattr(parent_issue, 'children'):
            prefetch_issues([c.id for c in parent_issue.children], 'journals' if embed_details else None)
            for subticket in parent_issue.children:
                summarize_ticket(subticket.id,'Summarize')
        else:
            summarize_ticket(parent_issue.id,'Summarize')
        ### Related tickets ###
        for related_ticket in related_issue_list:
            if related_ticket:
                summarize_ticket(related_ticket.id,'Summarize')

        ### ---------------- ###           
        ### Now replace the real status to the tables: ###
        new_description = re.sub(re.escape(markdown_table_header),markdown_table,new_description)
        
        if new_description == existing_description:
            print(f"{parent_issue.id}: description is unchanged, no need to update")
        else:
            print(f"{parent_issue.id}: description updated with the summary table.")
            parent_issue.description = new_description
            parent_issue.save()  # Save the updated issue with the new description
        #-----------------------------------------------------------------------------------------------------#
        # Write the HTML content to a file
        html_file = f'{parent_issue.id}_subticket_summary.html'
        html_file_open = f'{parent_issue.id}_open_subticket_summary.html'
        html_file_close = f'{parent_issue.id}_close_subticket_summary.html'
        html_file_overduedate = f'{parent_issue.id}_overduedate_subticket_summary.html'

        # Write the rendered HTML to a new file
        with open(html_file, 'w') as file:
            detail_data = {
                'base_redmine_url': base_redmine_url,
                'issue_id':parent_issue.id,
                'issue_subject':parent_issue.subject,
                'table':html_content
            }
            output = render_detail(issue_sheet, detail_data)
            file.write(output)
        with open(html_file_open, 'w') as file:
            detail_data = {
                'base_redmine_url': base_redmine_url,
                'issue_id':parent_issue.id,
                'issue_subject':parent_issue.subject,
                'table':html_content_open
            }
            output = render_detail(issue_sheet, detail_data)
            file.write(output)
        with open(html_file_close, 'w') as file:
            detail_data = {
                'base_redmine_url': base_redmine_url,
                'issue_id':parent_issue.id,
                'issue_subject':parent_issue.subject,
                'table':html_content_close
            }
            output = render_detail(issue_sheet, detail_data)
            file.write(output)
        with open(html_file_overduedate, 'w') as file:
            detail_data = {
                'base_redmine_url': base_redmine_url,
                'issue_id':parent_issue.id,
                'issue_subject':parent_issue.subject,
                'table':html_content_overduedate
            }
            output = render_detail(issue_sheet, detail_data)
            file.write(output)

        print(f"HTML table written to {html_file}")

#-----------------------------------------------------------------------------------------------------#
### Process the NON_ISSUES:
if NONE_ISSUES:
    ### Start HTML content ###
    html_content = dict()
    ### HTML for opened tickets ###
    html_content_open = dict()
    ### HTML for closed tickets ###
    html_content_close = dict()
    ### HTML for overduedate tickets ###
    html_content_overduedate = dict()
    for NONE_ISSUE in NONE_ISSUES:
        print(f'### Processing {NONE_ISSUE} ###')
        cur_entry_name = name_of_entry(re.sub(r'^MonitorPrj', '', str(NONE_ISSUE)))      # Name of the Configuration row
        issue_sheet = issue_sheet_dict.get(NONE_ISSUE,'Others')
        current_sheet = issue_sheet
        if re.search(r'^\d+$',str(NONE_ISSUE)):
            NONE_ISSUE_NAME_LIST = []
            NONE_ISSUE_NAME = NONE_ISSUE
            html_content[NONE_ISSUE_NAME] = ''
            html_content_open[NONE_ISSUE_NAME] = ''
            html_content_close[NONE_ISSUE_NAME] = ''
            html_content_overduedate[NONE_ISSUE_NAME] = ''
            issue_sum_dict[NONE_ISSUE_NAME] = {'ID':'',
                                                'Subject':'',
                                                'Assignee':'',
                                                'Open':0,
                                                'Close':0,
                                                'OverDueDate':0
                                                }
            NONE_ISSUE_NAME_LIST.append(NONE_ISSUE_NAME)
            summarize_ticket(NONE_ISSUE_NAME,'MonitorIssue')
            if issue_related_id_dict.get(int(float(NONE_ISSUE_NAME)),None):
                add_related_tickets(NONE_ISSUE_NAME,issue_related_id_dict.get(int(float(NONE_ISSUE_NAME)),None))
        elif re.search(r'^MonitorPrj\d+$',str(NONE_ISSUE)):
            NONE_ISSUE_NAME_LIST = []
            NONE_ISSUE_NAME = re.sub(r'MonitorPrj','',str(NONE_ISSUE))
            issue_sheet = issue_sheet_dict.get(NONE_ISSUE_NAME,'Others')
            current_sheet = issue_sheet
            html_content[NONE_ISSUE_NAME] = ''
            html_content_open[NONE_ISSUE_NAME] = ''
            html_content_close[NONE_ISSUE_NAME] = ''
            html_content_overduedate[NONE_ISSUE_NAME] = ''
            issue_sum_dict[NONE_ISSUE_NAME] = {'ID':'',
                                                'Subject':'',
                                                'Assignee':'',
                                                'Open':0,
                                                'Close':0,
                                                'OverDueDate':0
                                                }
            NONE_ISSUE_NAME_LIST.append(NONE_ISSUE_NAME)
            get_ticket_to_excelPrj(NONE_ISSUE_NAME,srow,scol)
            summarize_ticket(NONE_ISSUE_NAME,'MonitorIssue')
            if issue_related_id_dict.get(int(float(NONE_ISSUE_NAME)),None):
                add_related_tickets(NONE_ISSUE_NAME,issue_related_id_dict.get(int(float(NONE_ISSUE_NAME)),None))
            
        elif re.search(r'^MonitorPrj.*',str(NONE_ISSUE)):
            NONE_ISSUE = re.sub(r'MonitorPrj','',str(NONE_ISSUE))
            issue_sheet = issue_sheet_dict.get(NONE_ISSUE,'Others')
            current_sheet = issue_sheet
            NONE_ISSUE_NAME_LIST = []
            ### Filter issues based on the defined criteria ###
            # Build filter parameters for the query
            filtered_all_issues = fetch_issues(filter_criteria[NONE_ISSUE])
            # Iterate to process for each subject/assignee pattern
            for X in NONE_ISSUE.split(';'):
                X = X.strip()
                NONE_ISSUE_NAME = re.sub(r'[^a-zA-Z0-9]','_',str(X))
                NONE_ISSUE_NAME = re.sub(r'__*','_',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = re.sub(r'^__*','',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = re.sub(r'__*$','',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = f'{issue_sheet}_{NONE_ISSUE_NAME}'
                if name_of_entry(NONE_ISSUE):          # Name column of the Configuration row = sub-group in the Summary
                    issue_name_dict[NONE_ISSUE_NAME] = name_of_entry(NONE_ISSUE)
                html_content[NONE_ISSUE_NAME] = ''
                html_content_open[NONE_ISSUE_NAME] = ''
                html_content_close[NONE_ISSUE_NAME] = ''
                html_content_overduedate[NONE_ISSUE_NAME] = ''
                issue_sum_dict[NONE_ISSUE_NAME] = {'ID':'-',
                                                    'Subject':NONE_ISSUE_NAME,
                                                    'Assignee':'-',
                                                    'Open':0,
                                                    'Close':0,
                                                    'OverDueDate':0
                                                    }
                is_assignee_row = (not str(filter_criteria[NONE_ISSUE].get('subject_pattern')) == str(NONE_ISSUE)) and bool(filter_criteria[NONE_ISSUE].get('assigned_to_id'))
                is_tracker_row = (not str(filter_criteria[NONE_ISSUE].get('subject_pattern')) == str(NONE_ISSUE)) and not is_assignee_row
                filtered_issues = [issue for issue in filtered_all_issues if is_tracker_row or (matches_assignee_pattern(issue, X) if is_assignee_row else matches_subject_pattern(issue, X))]
                if ip_sheets and issue_sheet in ip_sheets:
                    prefetch_boms(filtered_issues)   # read the BOM files in parallel
                if embed_details:
                    prefetch_issues([i.id for i in filtered_issues], 'journals')   # journals + rendered pages in parallel
                for issue in filtered_issues:
                    get_ticket_to_excelPrj(issue.id,srow,scol)
                    summarize_ticket(issue.id,'MonitorNoneIssue')
                    if issue_related_id_dict.get(NONE_ISSUE,None):
                        add_related_tickets(issue.id,issue_related_id_dict.get(NONE_ISSUE,None))
                if NONE_ISSUE_NAME not in NONE_ISSUE_NAME_LIST:
                    NONE_ISSUE_NAME_LIST.append(NONE_ISSUE_NAME)   
        else:
            NONE_ISSUE_NAME_LIST = []
            ### Filter issues based on the defined criteria ###
            # Build filter parameters for the query
            filtered_all_issues = fetch_issues(filter_criteria[NONE_ISSUE])
            # Iterate to process for each subject/assignee pattern
            for X in NONE_ISSUE.split(';'):
                X = X.strip()
                NONE_ISSUE_NAME = re.sub(r'[^a-zA-Z0-9]','_',str(X))
                NONE_ISSUE_NAME = re.sub(r'__*','_',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = re.sub(r'^__*','',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = re.sub(r'__*$','',NONE_ISSUE_NAME)
                NONE_ISSUE_NAME = f'{issue_sheet}_{NONE_ISSUE_NAME}'
                if name_of_entry(NONE_ISSUE):          # Name column of the Configuration row = sub-group in the Summary
                    issue_name_dict[NONE_ISSUE_NAME] = name_of_entry(NONE_ISSUE)
                html_content[NONE_ISSUE_NAME] = ''
                html_content_open[NONE_ISSUE_NAME] = ''
                html_content_close[NONE_ISSUE_NAME] = ''
                html_content_overduedate[NONE_ISSUE_NAME] = ''
                issue_sum_dict[NONE_ISSUE_NAME] = {'ID':'-',
                                                    'Subject':NONE_ISSUE_NAME,
                                                    'Assignee':'-',
                                                    'Open':0,
                                                    'Close':0,
                                                    'OverDueDate':0
                                                    }
                # Subject-pattern rows match the ticket subject, assignee rows the assignee; tracker-only rows need no extra filter (fetch_issues already applied project/tracker/status)
                is_subject_row = str(filter_criteria[NONE_ISSUE].get("subject_pattern")) == str(NONE_ISSUE)
                crit = filter_criteria[NONE_ISSUE]
                if is_subject_row:
                    matcher = matches_subject_pattern
                elif crit.get('assigned_to_id'):
                    matcher = matches_assignee_pattern
                else:
                    matcher = lambda issue, pattern: True
                filtered_issues = [issue for issue in filtered_all_issues if matcher(issue, X)]
                if ip_sheets and issue_sheet in ip_sheets:
                    prefetch_boms(filtered_issues)   # read the BOM files in parallel
                if embed_details:
                    prefetch_issues([i.id for i in filtered_issues], 'journals')   # journals + rendered pages in parallel
                for issue in filtered_issues:
                    summarize_ticket(issue.id,'MonitorNoneIssue')
                    if issue_related_id_dict.get(NONE_ISSUE,None):
                        add_related_tickets(issue.id,issue_related_id_dict.get(NONE_ISSUE,None))
                if NONE_ISSUE_NAME not in NONE_ISSUE_NAME_LIST:
                    NONE_ISSUE_NAME_LIST.append(NONE_ISSUE_NAME)   
        ### 
        if issue_group_dict.get(issue_sheet):
            issue_group_dict[issue_sheet].extend(NONE_ISSUE_NAME_LIST)
        else:
            issue_group_dict[issue_sheet] = NONE_ISSUE_NAME_LIST   
        ALL.append({'ticket':NONE_ISSUE_NAME_LIST})
        # Write the HTML content to a file
        for NONE_ISSUE_NAME in NONE_ISSUE_NAME_LIST:
            html_file = f'{NONE_ISSUE_NAME}_subticket_summary.html' 
            html_file_open = f'{NONE_ISSUE_NAME}_open_subticket_summary.html' 
            html_file_close = f'{NONE_ISSUE_NAME}_close_subticket_summary.html' 
            html_file_overduedate = f'{NONE_ISSUE_NAME}_overduedate_subticket_summary.html' 

            # Write the rendered HTML to a new file
            with open(html_file, 'w') as file:
                detail_data = {
                    'issue_id':NONE_ISSUE_NAME,
                    'issue_subject':NONE_ISSUE_NAME,
                    'table':html_content[NONE_ISSUE_NAME]
                }
                output = render_detail(issue_sheet, detail_data)
                file.write(output)
            with open(html_file_open, 'w') as file:
                detail_data = {
                    'issue_id':NONE_ISSUE_NAME,
                    'issue_subject':NONE_ISSUE_NAME,
                    'table':html_content_open[NONE_ISSUE_NAME]
                }
                output = render_detail(issue_sheet, detail_data)
                file.write(output)
            with open(html_file_close, 'w') as file:
                detail_data = {
                    'issue_id':NONE_ISSUE_NAME,
                    'issue_subject':NONE_ISSUE_NAME,
                    'table':html_content_close[NONE_ISSUE_NAME]
                }
                output = render_detail(issue_sheet, detail_data)
                file.write(output)
            with open(html_file_overduedate, 'w') as file:
                detail_data = {
                    'issue_id':NONE_ISSUE_NAME,
                    'issue_subject':NONE_ISSUE_NAME,
                    'table':html_content_overduedate[NONE_ISSUE_NAME]
                }
                output = render_detail(issue_sheet, detail_data)
                file.write(output)

            print(f"HTML table written to {html_file}")



#-----------------------------------------------------------------------------------------------------#
#-----------------------------------------------------------------------------------------------------#
### Jira sheets (--jira_sum): every row of the sheet = one query = one entry of the Summary (like a Monitor row) ###
#-----------------------------------------------------------------------------------------------------#
JIRA_FIELDS = ['summary', 'status', 'priority', 'assignee', 'issuetype', 'project', 'created', 'updated', 'duedate', 'resolutiondate']

def _jira_cell(v):
    try:
        if pd.isna(v):
            return ''
    except (TypeError, ValueError):
        pass
    s = str(v).strip()
    return '' if s in ('-', 'nan', 'NaN', 'None') else s

def _jql_in(field, cell):
    """'a; b' -> field in ("a", "b"); a [Exclude] marker turns it into 'not in' (same convention as the Redmine rows)."""
    s = _jira_cell(cell)
    exclude = '[Exclude]' in s
    vals = [v.strip() for v in s.replace('[Exclude]', '').split(';') if v.strip()]
    if not vals:
        return ''
    def q(v):    # JQL functions / keywords stay unquoted, everything else is a quoted string
        return v if (v.endswith('()') or v.upper() == 'EMPTY') else '"' + v.replace('"', '\\"') + '"'
    return field + (' not in (' if exclude else ' in (') + ', '.join(q(v) for v in vals) + ')'

def jira_jql_for_row(r):
    """A JQL column wins; otherwise the query is built from ProjectName / Status / Priority / Tracker / Assignee."""
    jql = _jira_cell(r.get('jql'))
    if jql:
        return jql
    parts = [p for p in (_jql_in('project', r.get('projectname')), _jql_in('status', r.get('status')),
                         _jql_in('priority', r.get('priority')), _jql_in('issuetype', r.get('tracker')),
                         _jql_in('assignee', r.get('assignee'))) if p]
    return (' AND '.join(parts) + ' ORDER BY updated DESC') if parts else ''

def jira_issue_info(it):
    f = it.get('fields') or {}
    st = f.get('status') or {}
    cat = (st.get('statusCategory') or {}).get('key', '')
    return {'key': it.get('key', ''), 'project': (f.get('project') or {}).get('key', ''),
            'type': (f.get('issuetype') or {}).get('name', ''), 'summary': f.get('summary') or '',
            'status': st.get('name', ''), 'closed': cat == 'done',
            'done': {'new': 0, 'indeterminate': 50, 'done': 100}.get(cat, 0),   # Jira has no % done: derived from the status category
            'priority': (f.get('priority') or {}).get('name', ''),
            'assignee': (f.get('assignee') or {}).get('displayName') or 'Unassigned',
            'created': (f.get('created') or '')[:10], 'closed_on': (f.get('resolutiondate') or '')[:10] if cat == 'done' else '',
            'due': f.get('duedate') or '', 'upd': f.get('updated') or ''}

def jira_row_html(i, site):
    """Same 11 columns as the Redmine rows (Subject = Jira summary, ID = Jira key, Tracker = issue type, Start Date = created)."""
    key = html_escape(i['key'])
    pc = 'progress-low' if i['done'] < 30 else ('progress-medium' if i['done'] < 70 else 'progress-high')
    sc = 'status-closed' if i['closed'] else 'status-open'
    return (f'\n    <tr data-tid="{key}">'
            f'\n        <td>{html_escape(i["project"])}</td>'
            f'\n        <td><input type="checkbox" class="rowsel" data-tid="{key}"><a href="{html_escape(site)}/browse/{key}" target="_blank">{key}</a></td>'
            f'\n        <td>{html_escape(i["type"])}</td>'
            f'\n        <td>{html_escape(i["summary"])}</td>'
            f'\n        <td class="rv-cell" data-tid="{key}" data-upd="{html_escape(i["upd"])}"></td>'
            f'\n        <td class="{sc}">{html_escape(i["status"])}</td>'
            f'\n        <td><div class="progress-bar-container"><div class="progress-bar {pc}" style="width: {i["done"]}%;">{i["done"]}%</div></div></td>'
            f'\n        <td>{html_escape(i["priority"])}</td>'
            f'\n        <td>{html_escape(i["assignee"])}</td>'
            f'\n        <td>{html_escape(i["created"])}</td>'
            f'\n        <td>{html_escape(i["due"] or "No Due Date")}</td>'
            '\n    </tr>\n')

JIRA_SKIP_FIELDS = {'summary', 'status', 'priority', 'assignee', 'issuetype', 'project', 'created', 'updated', 'duedate',
                    'description', 'attachment', 'comment', 'worklog', 'issuelinks', 'subtasks', 'votes', 'watches', 'progress',
                    'aggregateprogress', 'timetracking', 'timespent', 'timeestimate', 'timeoriginalestimate', 'workratio',
                    'lastViewed', 'thumbnail', 'security', 'creator', 'aggregatetimespent', 'aggregatetimeestimate',
                    'aggregatetimeoriginalestimate', 'statuscategorychangedate', 'resolutiondate', 'parent'}

def jira_field_text(v):
    """A Jira field value (string, number, option object, list ...) as plain text; '' when empty."""
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'Yes' if v else 'No'
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, dict):
        for k in ('value', 'name', 'displayName', 'key'):
            if v.get(k):
                return str(v[k])
        return ''
    if isinstance(v, (list, tuple)):
        return ', '.join(t for t in (jira_field_text(x) for x in v) if t)
    return str(v)

def jira_custom_fields(f, names):
    """[[field id, display name, text], ...] of the filled fields of a Jira issue (they become selectable columns)."""
    out = []
    for fid, v in f.items():
        if fid in JIRA_SKIP_FIELDS:
            continue
        t = jira_field_text(v)
        if t and len(t) <= 400:
            out.append([fid, names.get(fid, fid), t])
    return out

def jira_hier_info(f, i, cfs):
    """Hierarchy of a Jira ticket, the same way as for IP release tickets: description table -> BOM file -> master module list.
    Fallback: any known module name (a master list NAME such as u7800hvcon00top0) found in the summary, description or fields."""
    desc = f.get('description') or ''
    info = ip_info_from_desc(desc, 'Jira', i['key'])
    if info['hiers'] == ['UNKNOWN'] and mod_hier:
        text = ' '.join([i['summary'], desc] + [c[2] for c in cfs]).lower()
        names = []
        for tok in re.findall(r'[a-z0-9_]+', text):
            if tok in mod_hier and tok not in names:
                names.append(tok)
        if names:
            hiers = sorted({mod_hier[n] for n in names})
            info['hiers'] = hiers
            info['hierarchy'] = ', '.join(hiers)
            info['tf'] = _mod_tf(names) + info['tf'][len(_mod_tf([])):]
            print(f'--> Jira #{i["key"]}: module name found in the ticket text: {hiers} <- {names}')
    return apply_subject_hier(info, i['summary'], 'Jira', i['key'])          # last choice: instance / UT / CT names in the subject

def jira_add_hier_row(sheet, it, i, det, names, today, site):
    """Hierarchy mode: put one Jira issue into the hierarchy sections of its sheet (same bookkeeping as the Redmine bug / IP sheets)."""
    f = it.get('fields') or {}
    cfs = jira_custom_fields(f, names)
    info = jira_hier_info(f, i, cfs)
    hiers = info['hiers']
    manual = manual_class.get(i['key'])             # a classification chosen by hand in the dashboard wins
    if manual:
        hiers = list(manual)
        info['hierarchy'] = ', '.join(hiers)
    pc = 'progress-low' if i['done'] < 30 else ('progress-medium' if i['done'] < 70 else 'progress-high')
    row = {'project': i['project'], 'id': i['key'], 'tracker': i['type'], 'subject': i['summary'], 'status': i['status'],
           'status_class': 'status-closed' if i['closed'] else 'status-open', 'hierarchy': info['hierarchy'],
           'done': i['done'], 'progress_class': pc, 'priority': i['priority'], 'assignee': i['assignee'],
           'start': i['created'], 'due_html': i['due'] or 'No Due Date', 'cf': cfs, 'tf': info.get('tf', []), 'note': '' if manual else (info.get('note') or ''),
           'upd': i['upd'], 'hiers': hiers, 'manual': bool(manual), 'status_id': None, 'priority_id': None,
           'assignee_id': None, 'due_iso': i['due'], 'url': f'{site}/browse/{i["key"]}'}
    if det:
        row.update(det)                              # --embed_details yes
    marker = BUG_ROW_START + json.dumps(row) + BUG_ROW_END
    overdue = (not i['closed']) and bool(i['due']) and i['due'] < today
    sheet_unique.setdefault(sheet, {})[i['key']] = (i['closed'], overdue)
    sheet_rows.setdefault(sheet, {})[i['key']] = row
    note_ticket_name(sheet, i['key'])                # Name sub-group of the Configuration row
    for hier_key in hiers:
        sect = bug_hier_dict.setdefault(sheet, {})
        if hier_key not in sect:
            sect[hier_key] = {'Total': 0, 'Open': 0, 'Close': 0, 'OverDueDate': 0, 'html': '', 'html_open': '', 'html_close': '', 'html_overduedate': ''}
        if (sheet, hier_key, i['key']) in bug_hier_seen:
            continue
        bug_hier_seen.add((sheet, hier_key, i['key']))
        hd = sect[hier_key]
        hd['Total'] += 1
        hd['html'] += marker
        if i['closed']:
            hd['Close'] += 1
            hd['html_close'] += marker
        else:
            hd['Open'] += 1
            hd['html_open'] += marker
            if overdue:
                hd['OverDueDate'] += 1
                hd['html_overduedate'] += marker

def process_jira_sheets():
    global cur_entry_name
    if not jira_sheets:
        return
    from jira_client import JiraClient
    clients = {}          # one logged-in client per Jira site (None = the login was refused): a sheet row may name its own site (JiraUrl column)

    def client_for(site):
        if site in clients:
            return clients[site]
        kw, how = jira_login(site)
        c = JiraClient(site, **kw)
        # Who does Jira think we are? A query that works in the browser but answers "field / project does not exist" means the
        # script was not logged in as you (wrong or missing token), so skip the rows instead of reading as an anonymous user.
        try:
            me = c.myself()
            print(f'### Jira login OK on {site} as {me.get("displayName") or me.get("name")} ({how}; {"Cloud" if c.is_cloud() else "Server/Data Center"}) ###')
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            print(f'--> WARNING: cannot reach {site} from this host ({type(e).__name__}): the login was not even tried')
            print('--> This is a network problem (firewall / proxy / DNS), not a wrong password. On this host try:  '
                  f'curl -m 15 -sS -o /dev/null -w "%{{http_code}}\\n" {site}/rest/api/2/serverInfo   and   env | grep -i proxy')
            c = None
        except Exception as e:
            print(f'--> WARNING: {site} did not accept the login ({how}): {e}')
            print('--> Check the login of this site: --jira_cred "' + site + '=<user>:<password>" (each Jira site has its own accounts and tokens) '
                  'and test:  curl -s -u "user:password" ' + site + '/rest/api/2/myself')
            c = None
        clients[site] = c
        return c

    today = date.today().isoformat()
    for sheet in jira_sheets:
        hier = sheet in jira_hier_sheets          # hierarchy mode (like the IP release sheets) or one entry per query row
        safe_sheet = re.sub(r'[^a-zA-Z0-9]+', '_', sheet).strip('_')
        df = pd.read_excel(config_file, sheet_name=sheet)
        cols = {str(c).strip().lower(): c for c in df.columns}
        for n, (_, row) in enumerate(df.iterrows(), start=1):
            r = {k: row[c] for k, c in cols.items()}
            if _jira_cell(r.get('action')).lower() == 'none':
                continue
            cur_entry_name = _jira_cell(r.get('name'))          # Name column: sub-group of the sheet
            jql = jira_jql_for_row(r)
            if not jql:
                print(f'--> WARNING: {sheet} row {n}: no JQL and no ProjectName/Status/Priority/Tracker/Assignee filter: skipped')
                continue
            site = _jira_cell(r.get('jiraurl') or r.get('jira_url') or r.get('jira url')) or jira_url     # JiraUrl column, else --jira_url
            if site and not re.match(r'^https?://', site, re.I):
                site = 'https://' + site
            site = site.rstrip('/')
            if not site:
                print(f'--> WARNING: {sheet} row {n}: no JiraUrl in the row and no --jira_url: skipped')
                continue
            client = client_for(site)
            if client is None:
                print(f'--> {sheet} row {n}: skipped (no login on {site})')
                continue
            try:
                if hier:     # every field (custom fields too): they become columns and help to find the module of the ticket
                    issues = client.search(jql, ['*navigable'], limit=args.jira_limit, expand='names')
                else:
                    issues = client.search(jql, JIRA_FIELDS, limit=args.jira_limit)
            except Exception as e:
                print(f'--> WARNING: {sheet} row {n}: Jira query failed ({e}); JQL: {jql}')
                if 'does not exist' in str(e):   # Jira hides what this login may not see: show what it CAN see
                    try:
                        projs = client._req('GET', '/rest/api/2/project')
                        keys = sorted(p.get('key', '') for p in projs)
                        print(f'--> This login sees {len(keys)} Jira projects: {", ".join(keys[:60])}{" ..." if len(keys) > 60 else ""}')
                        print('--> A project / field that is missing from this list is not visible to the account used by the script '
                              '(wrong account, or the project lives on another Jira site).')
                    except Exception as e2:
                        print(f'--> (could not list the visible projects: {e2})')
                continue
            if len(issues) >= args.jira_limit:
                print(f'--> WARNING: {sheet} row {n}: stopped at the limit of {args.jira_limit} issues'
                      f'{" (Jira has " + str(client.total) + ")" if getattr(client, "total", None) else ""}: '
                      'narrow the JQL (for example add "AND updated >= -90d") or raise --jira_limit')
            patterns = [p.strip() for p in _jira_cell(r.get('subject')).split(';') if p.strip()]
            if patterns:      # Subject = regexp on the Jira summary, like the Redmine rows
                issues = [it for it in issues
                          if any(re.search(p, (it.get('fields') or {}).get('summary') or '', re.IGNORECASE) for p in patterns)]
            details = {}
            if embed_details and issues:      # --embed_details yes: description + comments + history of every issue go into the page
                from jira_client import issue_details
                def _fetch_details(it):
                    try:
                        return it['key'], issue_details(client.issue(it['key']), site)
                    except Exception as e:
                        print(f'--> WARNING: cannot read the details of {it.get("key")} ({e})')
                        return it.get('key'), None
                with ThreadPoolExecutor(max_workers=max(1, fetch_workers)) as ex:
                    for k, dd in ex.map(_fetch_details, issues):
                        if dd:
                            details[k] = dd
                print(f'### Jira {sheet} row {n}: details embedded for {len(details)} of {len(issues)} issues')
            title = _jira_cell(r.get('name')) or _jira_cell(r.get('subject')) or jql[:60]
            entry = f'{safe_sheet}_{n}_' + (re.sub(r'[^a-zA-Z0-9]+', '_', title).strip('_')[:40] or 'query')
            buckets = {'': '', '_open': '', '_close': '', '_overduedate': ''}
            counts = {'Open': 0, 'Close': 0, 'OverDueDate': 0}
            for it in issues:
                i = jira_issue_info(it)
                ticket_registry[i['key']] = {'provider': 'jira', 'subject': i['summary'], 'status': i['status'],
                                             'priority': i['priority'], 'assignee': i['assignee'], 'due': i['due'],
                                             'status_id': None, 'priority_id': None, 'assignee_id': None, 'cf': {}, 'cfn': {},
                                             'jira_url': site}          # the side panel / helper server use the site of each ticket
                index_ticket(i['key'], sheet=sheet, subject=i['summary'], status=i['status'], closed=bool(i['closed']), assignee=i['assignee'] or '',
                             due=i['due'] or '', project=i.get('project', ''), url=f'{site}/browse/{i["key"]}', priority=i.get('priority') or '', tracker=i.get('type') or '',
                             created=i.get('created') or '', closed_on=i.get('closed_on') or '')
                if i['key'] in details:        # --embed_details yes
                    ticket_registry[i['key']].update(details[i['key']])
                    ticket_registry[i['key']]['loaded'] = True
                if hier:
                    jira_add_hier_row(sheet, it, i, details.get(i['key']), client.names, today, site)
                    continue
                html = jira_row_html(i, site)
                buckets[''] += html
                if i['closed']:
                    counts['Close'] += 1
                    buckets['_close'] += html
                else:
                    counts['Open'] += 1
                    buckets['_open'] += html
                    if i['due'] and i['due'] < today:
                        counts['OverDueDate'] += 1
                        buckets['_overduedate'] += html
            if hier:
                print(f'### Jira {sheet} row {n}: {len(issues)} issues classified by hierarchy for: {jql}')
                continue
            for suffix, tbl in buckets.items():
                with open(f'{entry}{suffix}_subticket_summary.html', 'w') as file:
                    file.write(render_detail(sheet, {'issue_id': entry,
                                                     'issue_subject': f'{title} ({len(issues)} Jira issues)',
                                                     'table': tbl}))
            issue_sum_dict[entry] = {'ID': '-',
                                     'Subject': f'<a href="{outdir}/{entry}_subticket_summary.html" class="ticket-link">{html_escape(title)}</a>',
                                     'Assignee': '-', 'Open': counts['Open'], 'Close': counts['Close'],
                                     'OverDueDate': counts['OverDueDate']}
            issue_group_dict.setdefault(sheet, []).append(entry)
            if _jira_cell(r.get('name')):
                issue_name_dict[entry] = _jira_cell(r.get('name'))        # Name column = sub-group of the sheet in the Summary
            print(f'### Jira {sheet} row {n}: {len(issues)} issues for: {jql}')

process_jira_sheets()

# ---- --3ds_sum: requirement specifications of the 3DEXPERIENCE system (3DS) -> HTML pages ----
DS3_REQ = ('RequAutomotive_TS_UM_Req', 'RequAutomotive_Req', 'Requirement', 'RequReqIF_Requirement', 'RequFuSa_System_Level_Req', 'RequMultiTestReq_A',
           'RequAutomotive_RFQ_Req', 'RequAutomotive_RFQ', 'RequFusa_HSRS_Req', 'RequDRBFM_DFMEA')
DS3_CMT = ('Comment', 'RequReqIF_Comment', 'RequAutomotive_RFQ_CMT')
DS3_CHAP = ('Chapter', 'RequReqIF_Chapter', 'RequAutomotive_RFQ_Chap', 'RequMultiTestChap_A')

def _ds3_json(resp):
    """The JSON of a 3DS answer after the HTTP status check (an answer that is not JSON is printed, it is usually a login or error page)."""
    resp.raise_for_status()
    try:
        return json.loads(resp.text, strict=False)
    except ValueError:
        print(f'--> 3DS: HTTP {resp.status_code} but the answer is not JSON: {resp.text[:300]}')
        raise

def _ds3_member(js):
    """'member' of a modeler answer: a dict, or the first element of a list."""
    m = js.get('member') if isinstance(js, dict) else None
    if isinstance(m, list):
        if not m:
            raise ValueError('empty member list')
        return m[0]
    if isinstance(m, dict):
        return m
    raise ValueError("no 'member' in the answer")

DS3_SNAP_FILE = 'ds3_snapshot.json'      # data folder: {object id: {'date', 'items': {item id: {t, k, n, ti, h, tx, p, sec, who, mod}}}}: what every item looked like at the last run
DS3_CHG_FILE = 'ds3_changes.json'        # data folder: {object id: [change entries, newest first, 3000 at most]}

def _ds3_plain(h):
    """Plain text of an HTML content (for the comparison of two versions)."""
    import html as _hm
    t = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', str(h or ''), flags=re.S | re.I)
    t = re.sub(r'<br\s*/?>|</p>|</div>|</li>|</tr>', ' ', t, flags=re.I)
    return re.sub(r'\s+', ' ', _hm.unescape(re.sub(r'<[^>]+>', ' ', t))).strip()

def _ds3_text_sig(h):
    """Normalized plain text plus image signatures (src + alt) of HTML content, ignoring HTML tags/style/whitespace."""
    import hashlib
    import html as _hm
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    pt = _ds3_plain(h)
    drop_q = {'ticket', 'jsessionid', 'eno_csrf_token', 'csrf', 'csrf_token', 't', '_', 'lt', 'ts', 'timestamp'}
    imgs = []
    for tag in re.findall(r'<img\b[^>]*>', str(h or ''), flags=re.I):
        ms = re.search(r'''\bsrc\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', tag, flags=re.I)
        src = _hm.unescape((ms.group(1) or ms.group(2) or ms.group(3) or '').strip()) if ms else ''
        if src.lower().startswith('data:'):
            norm_src = 'data:' + hashlib.md5(src.encode('utf-8')).hexdigest()[:12]
        elif src:
            sp = urlsplit(src)
            if sp.query:
                q = [(k, v) for k, v in parse_qsl(sp.query, keep_blank_values=True) if k.lower() not in drop_q]
                norm_src = urlunsplit((sp.scheme, sp.netloc, sp.path, urlencode(q), sp.fragment))
            else:
                norm_src = src
        else:
            norm_src = ''
        ma = re.search(r'''\balt\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))''', tag, flags=re.I)
        alt = re.sub(r'\s+', ' ', _hm.unescape((ma.group(1) or ma.group(2) or ma.group(3) or '').strip())).lower() if ma else ''
        imgs.append(f'{norm_src}|{alt}' if alt else norm_src)
    return (pt + '\n__IMG__:' + '|'.join(imgs)) if imgs else pt

def _ds3_meta(*dicts):
    """Facts about WHO / WHEN that the 3DS answer holds. The key names are not known in advance: every key that looks like modified / owner / originator / creator / author /
    revision / state and has a short value is kept (--3ds_dump yes prints the keys of the first answers, so the names can be checked)."""
    out = {}
    skip = ('contentdata', 'title', 'name', 'child name', 'child id', 'type', 'level')
    for d in dicts:
        if not isinstance(d, dict):
            continue
        for k, v in d.items():
            kl = str(k).lower()
            if kl in skip or not isinstance(v, (str, int, float)) or isinstance(v, bool):
                continue
            sv = str(v).strip()
            if sv and len(sv) <= 120 and any(w in kl for w in ('modif', 'owner', 'originat', 'creat', 'author', 'revision', 'state', 'updated', 'maturity')) or kl == 'current':
                out.setdefault(str(k), sv)
    return out

def _ds3_who(meta):
    """The person of an item: modifier first, else owner / originator / author / creator."""
    for w in ('modifier', 'modifiedby', 'lastmodifiedby', 'modifieduser', 'owner', 'originator', 'author', 'creator', 'createdby'):
        for k, v in meta.items():
            if w in re.sub(r'[\s_-]+', '', k.lower()):
                return v
    return ''

def _ds3_rev(meta):
    """The revision of a 3DS item (key 'revision' in the dsreq answer; any key with 'revision' in its name otherwise)."""
    for k, v in sorted(meta.items(), key=lambda kv: (re.sub(r'[\s_-]+', '', kv[0].lower()) != 'revision', kv[0])):
        if 'revision' in k.lower() and 'index' not in k.lower():
            return v[:20]
    return ''

def _ds3_mat(meta):
    """The maturity of a 3DS item: a key named maturity / maturity state, else the lifecycle state ('state' in the dsreq answer: IN_WORK, FROZEN, RELEASED ...)."""
    keys = sorted(meta, key=lambda k: (0 if 'maturity' in k.lower() else 1 if re.sub(r'[\s_-]+', '', k.lower()) in ('state', 'current', 'currentstate') else 2, k))
    for k in keys:
        kl = re.sub(r'[\s_-]+', '', k.lower())
        if 'maturity' in kl or kl in ('state', 'current', 'currentstate'):
            v = str(meta[k]).strip()
            return v.replace('_', ' ').title() if v.isupper() else v[:30]     # IN_WORK -> In Work
    return ''

def _ds3_when(meta):
    for k, v in meta.items():
        kl = k.lower()
        if ('modif' in kl or 'updated' in kl) and any(w in kl for w in ('date', 'time', 'on', 'modified', 'updated')) and not any(w in kl for w in ('by', 'user', 'owner', 'person')):
            return v[:19]
    return ''

_DS3_FUNC_WORDS = frozenset({
    'shall', 'must', 'should', 'may', 'might', 'can', 'could', 'will', 'would', 'need', 'needs',
    'required', 'optional', 'mandatory', 'recommended', 'prohibited', 'forbidden', 'allowed', 'permitted',
    'not', 'no', 'non', 'none', 'never', 'neither', 'nor', 'without', 'except', 'unless', 'excluding', 'exclude',
    'disable', 'disabled', 'enable', 'enabled', 'true', 'false', 'yes', 'on', 'off',
    'high', 'low', 'active', 'inactive', 'assert', 'asserted', 'deassert', 'deasserted',
    'set', 'clear', 'cleared', 'reset', 'valid', 'invalid', 'zero', 'one',
    'and', 'or', 'xor', 'nand', 'if', 'else', 'when', 'while', 'until',
    'only', 'all', 'any', 'every', 'each', 'both', 'either', 'some', 'same', 'different',
    'equal', 'equals', 'less', 'more', 'greater', 'smaller', 'larger', 'higher', 'lower',
    'least', 'most', 'min', 'max', 'minimum', 'maximum', 'above', 'below', 'under', 'over',
    'between', 'within', 'outside', 'exceed', 'exceeds', 'up', 'down',
    'before', 'after', 'during', 'first', 'last', 'next', 'previous', 'prior',
    'simultaneously', 'concurrently', 'sequentially',
    'read', 'write', 'input', 'output', 'master', 'slave', 'source', 'destination', 'host', 'device',
})

_DS3_EDITORIAL_WORDS = frozenset({
    'a', 'an', 'the', 'this', 'that', 'these', 'those', 'such', 'its', 'their',
    'is', 'are', 'was', 'were', 'be', 'been', 'being', 'has', 'have', 'had', 'do', 'does', 'did',
    'of', 'in', 'for', 'with', 'by', 'as', 'about', 'regarding', 'concerning', 'via', 'namely',
    'which', 'who', 'whom', 'whose', 'there', 'here', 'it', 'they', 'them',
    'also', 'just', 'please', 'respectively', 'following', 'shown', 'described', 'mentioned', 'listed',
})

_DS3_PROSE_LEAD = '"\'\u201c\u201d\u2018\u2019`'
_DS3_PROSE_TRAIL = '.,;:?"\'\u201c\u201d\u2018\u2019`'
_DS3_PROT_CHARS = set('=<>!&|^~+*/%[]{}()\\@#$_\'"-')

def _ds3_strip_prose_punct(tok):
    """Strip harmless leading/trailing prose punctuation while keeping operators, brackets, and '!'."""
    return tok.lstrip(_DS3_PROSE_LEAD).rstrip(_DS3_PROSE_TRAIL)

def _ds3_is_protected(tok):
    """True when a token looks numeric, technical, symbolic, CamelCase/ALL_CAPS, or a requirement/logic keyword."""
    s = _ds3_strip_prose_punct(tok)
    if not s:
        return False
    if any(c.isdigit() for c in s):
        return True
    if any(c in _DS3_PROT_CHARS for c in s):
        return True
    if len(s) >= 2 and s.isupper():
        return True
    if any(c.isupper() for c in s[1:]):
        return True
    if s.lower() in _DS3_FUNC_WORDS:
        return True
    return False

def _ds3_minor_word_pair(a, b):
    """True for identical words, editorial word swaps, simple inflections, or minor spelling fixes."""
    import difflib
    if a == b:
        return True
    if a in _DS3_EDITORIAL_WORDS and b in _DS3_EDITORIAL_WORDS:
        return True
    for x, y in ((a, b), (b, a)):
        if y in (x + 's', x + 'es', x + 'd', x + 'ed', x + 'ing'):
            return True
        if x.endswith('y') and y in (x[:-1] + 'ies', x[:-1] + 'ied'):
            return True
        if x.endswith('e') and y == x[:-1] + 'ing':
            return True
    if re.fullmatch(r'[a-z]+', a) and re.fullmatch(r'[a-z]+', b):
        if len(a) >= 5 and len(b) >= 5 and a[0] == b[0] and abs(len(a) - len(b)) <= 2:
            if difflib.SequenceMatcher(None, a, b).ratio() >= 0.82:
                return True
    return False

def _ds3_classify_content(old_tx, new_tx, same_sig=False):
    """Classify a 3DS content change as 'formatting', 'editorial' (minor English/punctuation), or 'functional' (conservative default)."""
    import difflib
    if same_sig:
        return 'formatting'
    wa, wb = old_tx.split(), new_tx.split()
    if wa == wb:
        return 'functional'
    sa = [_ds3_strip_prose_punct(w) for w in wa]
    sb = [_ds3_strip_prose_punct(w) for w in wb]
    na = [x.lower() for x in sa]
    nb = [x.lower() for x in sb]
    changed_words = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, na, nb, autojunk=False).get_opcodes():
        if tag == 'equal':
            for x, y in zip(sa[i1:i2], sb[j1:j2]):
                if x != y and (_ds3_is_protected(x) or _ds3_is_protected(y)):
                    return 'functional'
            continue
        del_s, ins_s = sa[i1:i2], sb[j1:j2]
        del_n, ins_n = na[i1:i2], nb[j1:j2]
        changed_words += max(len(del_n), len(ins_n))
        if any(_ds3_is_protected(t) for t in del_s) or any(_ds3_is_protected(t) for t in ins_s):
            return 'functional'
        da = [t for t in del_n if t]
        db = [t for t in ins_n if t]
        if tag in ('delete', 'insert'):
            toks = da if tag == 'delete' else db
            if not all(t in _DS3_EDITORIAL_WORDS for t in toks):
                return 'functional'
        elif tag == 'replace':
            if all(t in _DS3_EDITORIAL_WORDS for t in da) and all(t in _DS3_EDITORIAL_WORDS for t in db):
                continue
            if ''.join(da) == ''.join(db) and all(re.fullmatch(r'[a-z]+', t) for t in da + db):
                continue
            ra = [t for t in da if t not in _DS3_EDITORIAL_WORDS]
            rb = [t for t in db if t not in _DS3_EDITORIAL_WORDS]
            if not ra and not rb:
                continue
            if ''.join(ra) == ''.join(rb) and all(re.fullmatch(r'[a-z]+', t) for t in ra + rb):
                continue
            if len(ra) == len(rb) and all(_ds3_minor_word_pair(x, y) for x, y in zip(ra, rb)):
                continue
            return 'functional'
    if changed_words > 25 or (changed_words > 6 and changed_words > 0.35 * max(len(wa), len(wb), 1)):
        return 'functional'
    return 'editorial'

def _ds3_textdiff(a, b, ctype='functional'):
    """One line about the change of a content: how many words came / went, and the first change (the comparison uses the first 12000 characters)."""
    import difflib
    if ctype == 'formatting':
        return 'content formatting changed (no text/image change)'
    wa, wb = a.split(), b.split()
    if wa == wb:
        return 'content changed (a picture or text after the first 12000 characters)'
    add = rem = 0
    exc = ''
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if tag == 'equal':
            continue
        rem += i2 - i1
        add += j2 - j1
        if not exc:
            exc = '"' + ' '.join(wa[i1:i2])[:90] + '" -> "' + ' '.join(wb[j1:j2])[:90] + '"'
    pfx = 'minor/editorial content change' if ctype == 'editorial' else 'content changed'
    return f'{pfx} (+{add} / -{rem} words): {exc}'

def _ds3_diff(old, new, spec, oid, today):
    """The changes between two snapshots of one specification: Added / Removed / Updated (title, name, type or content) / Moved (another chapter).
    An item is the same item when it has 1) the same id, else 2) the same name, else 3) the same title (the same rule as the ticket of an item on the change page):
    an item whose id changed in 3DS is ONE "Updated" change (id changed: a -> b), not Removed + Added. Name / title pair only when exactly ONE old and ONE new item
    without a partner have it (repeated titles such as "Overview" are never paired)."""
    out = []

    def ent(kind, cid, r, what):
        return {'d': today, 'spec': spec, 'oid': oid, 'k': kind, 'id': cid, 'type': r.get('t', ''), 'sec': r.get('sec', ''), 'name': r.get('n', ''), 'title': r.get('ti', ''),
                'what': what, 'who': r.get('who', ''), 'when': r.get('mod', ''), 'ik': r.get('k', ''), 'rev': r.get('rev', ''), 'mat': r.get('mat', '')}
    pair = {c: c for c in new if c in old}                     # old id -> new id of the same item
    for fld in ('n', 'ti'):                                    # the items left without a partner: by name, then by title
        lo = [c for c in old if c not in pair]
        ln = [c for c in new if c not in pair.values()]
        def groups(ids, src):
            g = {}
            for c in ids:
                v = _ds3_tk_norm(src[c].get(fld))
                if v:
                    g.setdefault(v, []).append(c)
            return g
        go, gn = groups(lo, old), groups(ln, new)
        for v, os_ in go.items():
            if len(os_) == 1 and len(gn.get(v, [])) == 1:
                pair[os_[0]] = gn[v][0]
    back = {n: o for o, n in pair.items()}                     # new id -> old id
    for cid, r in new.items():
        o = old.get(back[cid]) if cid in back else None
        if o is None:
            out.append(ent('Added', cid, r, 'new ' + {'chap': 'chapter', 'req': 'requirement', 'cmt': 'comment'}.get(r.get('k'), 'item')))
            continue
        what = []
        if back[cid] != cid:
            what.append('id changed: %s -> %s (same %s)' % (back[cid], cid, 'name' if _ds3_tk_norm(o.get('n')) and _ds3_tk_norm(o.get('n')) == _ds3_tk_norm(r.get('n')) else 'title'))
        if o.get('ti') != r.get('ti'):
            what.append('title: "%s" -> "%s"' % (str(o.get('ti', ''))[:80], str(r.get('ti', ''))[:80]))
        if o.get('n') != r.get('n'):
            what.append('name: "%s" -> "%s"' % (o.get('n', ''), r.get('n', '')))
        if o.get('t') != r.get('t'):
            what.append('type: %s -> %s' % (o.get('t', ''), r.get('t', '')))
        ctype = ''
        if o.get('h') != r.get('h'):
            old_tx, new_tx = o.get('tx', ''), r.get('tx', '')
            same_sig = ('th' in o and 'th' in r and o.get('th') == r.get('th'))
            if 'th' not in o and len(old_tx) == 3000 and new_tx.startswith(old_tx):
                # Migration edge case: old snapshot truncated at 3000 chars, first 3000 chars identical
                ctype = 'functional'
                what.append('content changed (formatting, a picture, or text after the first 3000 characters)')
            else:
                ctype = _ds3_classify_content(old_tx, new_tx, same_sig=same_sig)
                what.append(_ds3_textdiff(old_tx, new_tx, ctype=ctype))
        for fk, label in (('rev', 'revision'), ('mat', 'maturity')):      # only when the old snapshot knew it (older snapshots have no revision / maturity)
            if fk in o and (o.get(fk) or r.get(fk)) and o.get(fk) != r.get(fk):
                what.append('%s: %s -> %s' % (label, o.get(fk) or '-', r.get(fk) or '-'))
        moved = pair.get(o.get('p'), o.get('p')) != r.get('p')          # the parent chapter compared through the pairs too (its id may have changed as well)
        if moved:
            what.append('moved to another chapter')
        if what:
            out.append(ent('Moved' if (moved and len(what) == 1) else 'Updated', cid, r, '; '.join(what)))
            if o.get('h') != r.get('h'):
                out[-1]['cc'] = True                           # the CONTENT of the item changed
                out[-1]['ct'] = ctype                          # 'functional' | 'editorial' | 'formatting' (only 'functional' reopens closed tickets)
            if back[cid] != cid:
                out[-1]['prev'] = back[cid]                    # the id this item had before: its older changes belong to the same row of the change page
    for cid, o in old.items():
        if cid not in pair:
            out.append(ent('Removed', cid, o, 'removed ' + {'chap': 'chapter', 'req': 'requirement', 'cmt': 'comment'}.get(o.get('k'), 'item')))
    return out

DS3_PAGE = '3DS_Changes.html'      # written to output/, linked from the group of the 3DS sheet
DS3_TK_FILE = 'ds3_tickets.json'   # data folder, written by redmine_dashboard_server.py: the Redmine ticket of each 3DS item (created / linked on the 3DS change page)
DS3_HIST_FILE = 'ds3_history.json'   # data folder: {date: {specification: [requirements, with a ticket, changes in no ticket, overdue tickets, changes]}} (trend of the 3DS page)

def _ds3_tk_norm(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip().lower()

def _ds3_ckey(e):
    """The key of ONE change (marked in ds3_tickets.json when the change is in the ticket of its item)."""
    import hashlib
    return '%s|%s|%s|%s' % (e['d'], e['k'], e['id'], hashlib.md5(str(e.get('what', '')).encode('utf-8')).hexdigest()[:8])

def _ds3_tk_links():
    try:
        with open(DS3_TK_FILE, encoding='utf-8') as fh:
            return [x for x in ((json.load(fh) or {}).get('links') or {}).values() if isinstance(x, dict)]
    except Exception:
        return []

DS3_ENDED = {'aborted', 'stopped', 'suspended', 'rejected', 'duplicated', 'cancelled', 'canceled'}      # ended but NOT closed: never overdue, never reopened (same as the server)

def _ds3_state(name, status_id, closed_ids):
    """open / closed / ended of a status: ended = DS3_ENDED (aborted, stopped, suspended ...), closed = a Redmine "is closed" status that is not ended, else open."""
    n = str(name or '').strip().lower()
    if n in DS3_ENDED:
        return 'ended'
    if status_id in closed_ids or (not closed_ids and n in ('closed', 'approved&closed')):
        return 'closed'
    return 'open'

def _ds3_closed_ids():
    try:
        r = requests.get(f"{base_redmine_url.rstrip('/')}/issue_statuses.json", auth=(username, password), verify=False, timeout=60)
        return {s.get('id') for s in r.json().get('issue_statuses', []) if s.get('is_closed')} if r.status_code == 200 else set()
    except Exception:
        return set()

def _ds3_statuses(tids):
    """{ticket id: {subject, status, status_id, priority_id, assignee_id, due, cf, cfn, state, overdue}} of the tickets of the 3DS items (read with the account of
    this script, 100 per request): the Status column (overdue = open and the due date is past) and the data of the shared edit panel. Same as ds3_infos of the server."""
    out, tids = {}, sorted({str(t) for t in tids if str(t).isdigit()}, key=int)
    closed_ids = _ds3_closed_ids() if tids else set()
    today = date.today().isoformat()
    for i in range(0, len(tids), 100):
        try:
            r = requests.get(f"{base_redmine_url.rstrip('/')}/issues.json", params={'issue_id': ','.join(tids[i:i + 100]), 'status_id': '*', 'limit': 100},
                             auth=(username, password), verify=False, timeout=60)
            if r.status_code == 200:
                for x in r.json().get('issues', []):
                    st = x.get('status') or {}
                    state = _ds3_state(st.get('name'), st.get('id'), closed_ids)
                    due = x.get('due_date') or ''
                    cfs = [c for c in (x.get('custom_fields') or []) if c.get('id') is not None]
                    out[str(x['id'])] = {'subject': x.get('subject', ''), 'status': st.get('name', ''), 'status_id': st.get('id'), 'priority_id': (x.get('priority') or {}).get('id'),
                                         'assignee_id': (x.get('assigned_to') or {}).get('id'), 'assignee': (x.get('assigned_to') or {}).get('name', ''), 'due': due,
                                         'cf': {str(c['id']): ', '.join(map(str, c['value'])) if isinstance(c.get('value'), list) else str(c.get('value') or '') for c in cfs},
                                         'cfn': {str(c['id']): str(c.get('name', '')) for c in cfs},
                                         'state': state, 'overdue': bool(state == 'open' and due and due < today)}
            else:
                print(f'--> WARNING: 3DS page: the status of the tickets could not be read (HTTP {r.status_code})')
        except Exception as e:
            print(f'--> WARNING: 3DS page: the status of the tickets could not be read ({e})')
    return out

def _ds3_stat_html(i):
    """The status of one ticket in the Status column (same as tkStatHtml of the page): open / closed / ended colour; an open ticket past its due date says overdue."""
    if not i:
        return '<span class="sb">?</span>'
    od = ' &middot; overdue (%s)' % html_escape(i.get('due', '')) if i.get('overdue') else ''
    return '<span class="sb sb-%s%s" title="%s">%s%s</span>' % (i.get('state', 'open'), ' sb-od' if od else '', html_escape(i.get('state', '')), html_escape(i.get('status', '') or '?'), od)

def _ds3_reopen_bullet(e):
    return f"* {e['d']} {e['k']}: {e.get('what', '')} ({e.get('name', '')} {e.get('title', '')}, {e.get('spec', '')})"

def _ds3_reopen_sig(e):
    return f"{e.get('what', '')} ({e.get('name', '')} {e.get('title', '')}, {e.get('spec', '')})"

def _ds3_reopen(new_entries):
    """--3ds_reopen yes (default): a requirement whose CONTENT changed in THIS run -> EVERY open or closed ticket of the item gets a journal note listing
    the content changes; a closed ticket is also reopened using --3ds_reopen_status ONLY when there is a functional change (verified against Redmine
    so the note never claims a status change that the workflow dropped). Minor/editorial and formatting-only changes add a note without changing status.
    Ended tickets (aborted, stopped, suspended ...) are not touched. Duplicates are blocked by ds3_tickets.json keys AND existing Redmine journals."""
    if not new_entries or str(args.ds3_reopen).strip().lower() in ('no', 'n', 'false', '0'):
        return
    links = _ds3_tk_links()
    by_item = {}                                                  # (spec, item id) -> (its tickets, its new content changes)
    for e in new_entries:
        if not e.get('cc') or (e.get('ik') or ('chap' if e.get('type') in DS3_CHAP else 'cmt' if e.get('type') in DS3_CMT else 'req')) != 'req':
            continue
        tks = _ds3_tk_find(links, e['oid'], [e['id']] + ([e['prev']] if e.get('prev') else []), e.get('name'), e.get('title'))
        if tks:
            by_item.setdefault((e['oid'], e['id']), (tks, []))[1].append(e)
    if not by_item:
        return
    base, auth = base_redmine_url.rstrip('/'), (username, password)
    try:
        sts = requests.get(f'{base}/issue_statuses.json', auth=auth, verify=False, timeout=60).json().get('issue_statuses', [])
    except Exception as e:
        print(f'--> WARNING: 3DS: the Redmine statuses could not be read ({e}): no ticket is changed')
        return
    closed = {s.get('id') for s in sts if s.get('is_closed')}
    by_name = {str(s.get('name', '')).strip().lower(): (s.get('id'), str(s.get('name', '')).strip()) for s in sts if s.get('id') is not None}
    raw_cands = [x.strip() for x in str(getattr(args, 'ds3_reopen_status', 'Feedback,In progress,Assigned,New') or '').split(',') if x.strip()]
    reopen_cands = []
    seen_cid = set()
    for nm in raw_cands:
        hit = by_name.get(nm.lower())
        if hit and hit[0] not in seen_cid and _ds3_state(hit[1], hit[0], closed) == 'open':
            reopen_cands.append(hit)
            seen_cid.add(hit[0])
    if not reopen_cands:
        print('--> WARNING: 3DS: no open status matched --3ds_reopen_status: closed tickets will stay closed (notes are still added)')
    done = {}                                                     # ticket -> the change keys already in it (never posted twice)
    for x in links:
        if x.get('tid') and x.get('src') != 'none':
            done.setdefault(str(x['tid']), set()).update(x.get('noted') or [])
    noted = {}
    tinfo = {}                                                    # ticket -> full issue dict (status, tracker, allowed_statuses, journals)
    for tks, es in by_item.values():
        for t in tks:
            tid = str(t['tid'])
            if tid not in tinfo:
                try:
                    r = requests.get(f'{base}/issues/{tid}.json?include=allowed_statuses,journals', auth=auth, verify=False, timeout=60)
                    tinfo[tid] = (r.json().get('issue') or {}) if r.status_code == 200 else None
                    if r.status_code != 200:
                        print(f'--> WARNING: 3DS: ticket #{tid} cannot be read (HTTP {r.status_code})')
                except Exception as e:
                    tinfo[tid] = None
                    print(f'--> WARNING: 3DS: ticket #{tid}: {e}')
    per_tid = {}                                                  # ticket -> the content changes not in it yet; open AND closed tickets, never ended ones
    for tks, es in by_item.values():
        for t in tks:
            tid = str(t['tid'])
            iss = tinfo.get(tid)
            s = (iss.get('status') or {}) if isinstance(iss, dict) else None
            if not s or _ds3_state(s.get('name'), s.get('id'), closed) == 'ended':      # ended (aborted, stopped, suspended ...) / unreadable: not touched, no note
                continue
            existing_notes = '\n'.join(str(j.get('notes') or '') for j in (iss.get('journals') or []))
            lst = per_tid.setdefault(tid, [])
            for x in es:
                if x not in lst and _ds3_ckey(x) not in done.get(tid, ()) and _ds3_post_key(x['oid'], x) not in done.get(tid, ()) and _ds3_reopen_bullet(x) not in existing_notes:
                    lst.append(x)

    def _read_status(tid):
        try:
            rr = requests.get(f'{base}/issues/{tid}.json', auth=auth, verify=False, timeout=60)
            if rr.status_code == 200:
                return (rr.json().get('issue') or {}).get('status') or {}
        except Exception:
            pass
        return {}

    wf_cache = {}                                                 # (tracker_id, old_status_id) -> (cand_id, cand_name) or None
    for tid, es in per_tid.items():
        if not es:
            continue
        iss = tinfo[tid]
        st = iss.get('status') or {}
        old_sid, old_name = st.get('id'), st.get('name', 'Closed')
        tr_id = (iss.get('tracker') or {}).get('id')
        is_closed = (_ds3_state(old_name, old_sid, closed) == 'closed')
        func_es = [e for e in es if e.get('ct', 'functional') == 'functional']
        want_reopen = is_closed and bool(func_es)
        bullets = [_ds3_reopen_bullet(e) for e in es]

        def _make_note(header):
            return '\n'.join([header, ''] + bullets)

        def _mark(items):
            ks = []
            for e in items:
                ks.append(_ds3_ckey(e))
                ks.append(_ds3_post_key(e['oid'], e))
            noted.setdefault(tid, []).extend(ks)

        def _put(body):
            return requests.put(f'{base}/issues/{tid}.json', auth=auth, verify=False, timeout=60, json={'issue': body})

        try:
            if not want_reopen:
                if is_closed:
                    hdr = f'*Minor/editorial content change of the 3DS requirement of this ticket (non-functional — status stayed {old_name}):*'
                elif not func_es:
                    hdr = '*Minor/editorial content change of the 3DS requirement of this ticket (non-functional — the status is not changed):*'
                else:
                    hdr = '*The content of the 3DS requirement of this ticket changed (the status is not changed):*'
                p = _put({'notes': _make_note(hdr)})
                if p.status_code in (200, 204):
                    print(f'### 3DS: ticket #{tid} ({old_name}): note added ({len(es)} content change(s), status unchanged) ###')
                    _mark(es)
                else:
                    print(f'--> WARNING: 3DS: ticket #{tid} did not take the note (HTTP {p.status_code}: {p.text[:200]})')
                continue

            allowed = iss.get('allowed_statuses')
            if isinstance(allowed, list):                         # Path 1: Redmine returned allowed_statuses for this ticket
                allowed_ids = {s.get('id') for s in allowed if isinstance(s, dict) and s.get('id') is not None}
                pick = next((c for c in reopen_cands if c[0] in allowed_ids), None)
                if pick:
                    cid, cname = pick
                    hdr = f'*The content of the 3DS requirement of this ticket changed after the ticket was closed: the dashboard set the status from {old_name} to {cname}.*'
                    p = _put({'notes': _make_note(hdr), 'status_id': cid})
                    if p.status_code in (200, 204):
                        actual = _read_status(tid)
                        if actual.get('id') == cid:
                            print(f'### 3DS: ticket #{tid} was {old_name}, set to {cname} with a note ({len(es)} content change(s)) ###')
                        else:
                            print(f'--> WARNING: 3DS: ticket #{tid} accepted PUT (HTTP {p.status_code}) for {old_name} -> {cname} but status stayed {actual.get("name", "?")}')
                        _mark(es)
                    else:
                        print(f'--> WARNING: 3DS: ticket #{tid} could not be set to {cname} (HTTP {p.status_code}: {p.text[:200]})')
                else:
                    allow_names = ', '.join(str(s.get('name', '')) for s in allowed if isinstance(s, dict) and s.get('name')) or 'none'
                    print(f'--> WARNING: 3DS: ticket #{tid} ({old_name}) workflow allows [{allow_names}]; none matches --3ds_reopen_status — posting note only')
                    hdr = f'*The content of the 3DS requirement of this ticket changed after the ticket was closed (status stayed {old_name} because the tracker workflow did not allow reopening — please reopen and review):*'
                    p = _put({'notes': _make_note(hdr)})
                    if p.status_code in (200, 204):
                        _mark(es)
                    else:
                        print(f'--> WARNING: 3DS: ticket #{tid} did not take the note (HTTP {p.status_code}: {p.text[:200]})')
                continue

            # Path 2: older Redmine without allowed_statuses — use workflow cache or probe without notes (no stray journal entries)
            wf_key = (tr_id, old_sid)
            if wf_key in wf_cache and wf_cache[wf_key] is not None:
                cid, cname = wf_cache[wf_key]
                hdr = f'*The content of the 3DS requirement of this ticket changed after the ticket was closed: the dashboard set the status from {old_name} to {cname}.*'
                p = _put({'notes': _make_note(hdr), 'status_id': cid})
                if p.status_code in (200, 204):
                    _mark(es)
                    actual = _read_status(tid)
                    if actual.get('id') == cid:
                        print(f'### 3DS: ticket #{tid} was {old_name}, set to {cname} with a note ({len(es)} content change(s)) ###')
                        continue
                    print(f'--> WARNING: 3DS: ticket #{tid} cached reopen {old_name} -> {cname} did not apply (status stayed {actual.get("name", "?")}); trying other candidates')
                    picked = None
                    for c2_id, c2_name in reopen_cands:
                        if c2_id == cid:
                            continue
                        pp = _put({'status_id': c2_id})
                        if pp.status_code in (200, 204) and _read_status(tid).get('id') == c2_id:
                            picked = (c2_id, c2_name)
                            break
                    wf_cache[wf_key] = picked
                    if picked:
                        print(f'### 3DS: ticket #{tid} was {old_name}, set to {picked[1]} (note already posted) ###')
                    else:
                        print(f'--> WARNING: 3DS: ticket #{tid} stayed {actual.get("name", old_name)} (no candidate status allowed by workflow)')
                else:
                    print(f'--> WARNING: 3DS: ticket #{tid} could not be set to {cname} (HTTP {p.status_code}: {p.text[:200]})')
                continue

            picked = None
            if wf_key not in wf_cache:
                for cid, cname in reopen_cands:
                    pp = _put({'status_id': cid})
                    if pp.status_code in (200, 204) and _read_status(tid).get('id') == cid:
                        picked = (cid, cname)
                        break
                wf_cache[wf_key] = picked
            if picked:
                cid, cname = picked
                hdr = f'*The content of the 3DS requirement of this ticket changed after the ticket was closed: the dashboard set the status from {old_name} to {cname}.*'
                p = _put({'notes': _make_note(hdr)})
                if p.status_code in (200, 204):
                    print(f'### 3DS: ticket #{tid} was {old_name}, set to {cname} with a note ({len(es)} content change(s)) ###')
                    _mark(es)
                else:
                    print(f'--> WARNING: 3DS: ticket #{tid} was set to {cname} but did not take the note (HTTP {p.status_code}: {p.text[:200]})')
            else:
                print(f'--> WARNING: 3DS: ticket #{tid} ({old_name}) could not be reopened to any of {[c[1] for c in reopen_cands]} — posting note only')
                hdr = f'*The content of the 3DS requirement of this ticket changed after the ticket was closed (status stayed {old_name} because the tracker workflow did not allow reopening — please reopen and review):*'
                p = _put({'notes': _make_note(hdr)})
                if p.status_code in (200, 204):
                    _mark(es)
                else:
                    print(f'--> WARNING: 3DS: ticket #{tid} did not take the note (HTTP {p.status_code}: {p.text[:200]})')
        except Exception as e:
            print(f'--> WARNING: 3DS: ticket #{tid}: {e}')
    if noted:                                                     # mark the changes as "in the ticket" (the file is shared with the dashboard server: read again just before writing)
        try:
            with open(DS3_TK_FILE, encoding='utf-8') as fh:
                d = json.load(fh)
            for x in (d.get('links') or {}).values():
                if isinstance(x, dict) and x.get('src') != 'none' and str(x.get('tid')) in noted:
                    x['noted'] = list(dict.fromkeys((x.get('noted') or []) + noted[str(x.get('tid'))]))[-3000:]
            with open(DS3_TK_FILE + '.tmp', 'w', encoding='utf-8') as fh:
                json.dump(d, fh, indent=1, sort_keys=True, ensure_ascii=False)
            os.replace(DS3_TK_FILE + '.tmp', DS3_TK_FILE)
        except Exception as e:
            print(f'--> WARNING: 3DS: the changes put in the tickets could not be marked in {DS3_TK_FILE} ({e})')

def _ds3_tk_find(links, oid, iid, name, title):
    """The TICKETS of a 3DS item (a list, newest last; one per ECR#), inside one specification - the same rule as ds3_find of the server and tkFindIt of the page:
    the links with one of the ids of the item (iid may be a list: every id the item had), else the same name, else the same title. src "none" = a "not this ticket"
    marker of its own item (no ticket number = no ticket by name / title at all)."""
    same = [x for x in links if str(x.get('oid')) == str(oid)]
    iids = [str(i) for i in (iid if isinstance(iid, (list, tuple, set)) else [iid])]
    has = lambda x: str(x.get('id')) in iids or any(str(i) in iids for i in (x.get('ids') or []))
    marks = [x for x in same if x.get('src') == 'none' and has(x)]
    excl_all = any(not x.get('tid') for x in marks)
    excl = {str(x.get('tid')) for x in marks if x.get('tid')}
    real = [x for x in same if x.get('tid') and x.get('src') != 'none' and str(x.get('tid')) not in excl]
    res = [x for x in real if has(x)]
    if not res and not excl_all:
        for key, val in (('name', name), ('title', title)):
            v = _ds3_tk_norm(val)
            res = [x for x in real if v and _ds3_tk_norm(x.get(key)) == v]
            if res:
                break
    out = {}
    for x in sorted(res, key=lambda x: str(x.get('at', ''))):
        out[str(x.get('tid'))] = x
    return list(out.values())

def _ds3_ecr_of(link):
    """The ECR# of a ticket link: given when the ticket was created, else the [ECR...] of its subject."""
    v = str(link.get('ecr') or '')
    if not v:
        m = re.search(r'\[\s*(ECR[^\]]*)\]', str(link.get('subject') or ''), re.I)
        v = m.group(1) if m else ''
    v = re.sub(r'^ECR[#_\s-]*', '', v.strip().upper())
    return ('ECR' + (v.zfill(4) if v.isdigit() else v)) if v else ''

DS3_SPEC_TK_FILE = 'ds3_spec_tickets.json'   # data folder: {"pending": {ticket: {object id: [changes not posted yet]}}, "posted": {ticket: [keys of the changes already in its journal]}}
DS3_NOTE_MAX = 200                           # rows of the table of one journal note (the rest: "N more" + the link to the change page)
DS3_POSTED_MAX = 5000                        # keys kept per ticket in "posted"
DS3_SPEC_STATS = {}      # object id -> the numbers of a specification for its line in the Summary (filled by ds3_write_changes_page)
DS3_PAGE_OF = {}      # object id -> its change page; rows of the 3DS sheet with the same Name share ONE page (no Name: the row has its own), filled by process_3ds_sheets
DS3_NAME_PAGE = {}    # Name (lower case, stripped) -> page file name 3DS_Changes_<Name>.html
DS3_GROUP = {}      # 3DS sheet -> [(entry, object id, heading, html file, ticket)] (filled by process_3ds_sheets)
DS3_SPEC_TK = {}                             # specification heading -> its ticket (column Ticket of the 3DS sheet), shown on the change page and the content page


def _ds3_post_key(oid, e):
    """identity of ONE 3DS change for the spec ticket notes: specification, item, kind, what changed and WHEN 3DS says it was modified (not the day the run found it),
    so the same change found again by a later run (a snapshot that was not saved, two runs at once ...) is never posted twice. Without a 3DS time: the day it was found."""
    import hashlib
    return '%s|%s|%s|%s|%s' % (oid, e.get('id', ''), e.get('k', ''), hashlib.md5(str(e.get('what', '')).encode('utf-8')).hexdigest()[:10], e.get('when') or e.get('d', ''))


def _ds3_cell(s, n=300):
    """a Textile table cell: no | (it splits the cell), one line, at most n characters."""
    s = re.sub(r'\s+', ' ', str(s or '')).replace('|', '/').strip()
    return (s[:n - 3] + '...') if len(s) > n else (s or '-')


def _ds3_spec_notes(spec_tk):
    """Column "Ticket" of the 3DS sheet: the changes of a specification found in this run -> ONE journal note in its ticket (Redmine account of this script):
    a summary line, the table |Kind|Name|Title|Chapter|What changed|Who|When| and the link to the change page. spec_tk = [(ticket, object id, heading, changes of this run)].
    A note that cannot be written is kept in ds3_spec_tickets.json and posted with the changes of the next run. --3ds_ticket_write dry = previews only."""
    if not spec_tk:
        return
    dry = str(args.ds3_ticket_write or 'yes').strip().lower() != 'yes'
    try:
        with open(DS3_SPEC_TK_FILE, encoding='utf-8') as fh:
            st = json.load(fh) or {}
    except (OSError, ValueError):
        st = {}
    pend = st.setdefault('pending', {})
    posted = st.setdefault('posted', {})                          # ticket -> keys of the changes already in its journal: never posted twice
    dash = (args.dashboard_url or '').rstrip('/')
    by_tk = {}                                                    # ticket -> [(object id, heading, changes)]: a ticket named on several rows gets one note
    seen = {}                                                     # ticket -> keys posted before + keys put in this note
    n_dup = 0
    for tid, oid, heading, es in spec_tk:
        old = (pend.get(tid) or {}).get(oid) or [] if not dry else []
        sk = seen.setdefault(tid, set(posted.get(tid) or []))
        allc = []
        for e in old + list(es):
            k = _ds3_post_key(oid, e)
            if k in sk:
                n_dup += 1
                continue
            sk.add(k)
            allc.append(e)
        if allc:
            by_tk.setdefault(tid, []).append((oid, heading, allc))
    if n_dup:
        print(f'### 3DS: {n_dup} change(s) already in the journal of their specification ticket: not posted again ###')
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
    from urllib.parse import quote as _q
    for tid, specs_ in by_tk.items():
        parts = []
        for oid, heading, es in specs_:
            cnt = {k: sum(1 for e in es if e.get('k') == k) for k in ('Added', 'Updated', 'Moved', 'Removed')}
            url = f'{dash}/{outdir}/{DS3_PAGE_OF.get(oid, DS3_PAGE)}' if dash else ''
            head = (f'h3. 3DS changes of {heading} ({stamp})\n\n*{len(es)} change{"s" if len(es) != 1 else ""}*: '
                    + ', '.join(f'{v} {k.lower()}' for k, v in cnt.items() if v)
                    + (f' - "see them on the change page":{url} ' if url else '') + f' (3DS object {oid})')
            rows = ['|_. Kind |_. Name |_. Title |_. Chapter |_. What changed |_. Who |_. When |']
            col = {'Added': '#dcfce7', 'Updated': '#fef3c7', 'Moved': '#e2e8f0', 'Removed': '#fee2e2'}
            for e in sorted(es, key=lambda e: (str(e.get('sec') or ''), str(e.get('name') or '')))[:DS3_NOTE_MAX]:
                k = e.get('k', '')
                rows.append('|{background:%s;}. %s |%s |%s |%s |%s |%s |%s |' % (col.get(k, '#ffffff'), k, _ds3_cell(e.get('name'), 60), _ds3_cell(e.get('title'), 120),
                                                                              _ds3_cell(e.get('sec'), 20), _ds3_cell(e.get('what')), _ds3_cell(e.get('who'), 40), _ds3_cell(e.get('when') or e.get('d'), 20)))
            more = len(es) - DS3_NOTE_MAX
            parts.append(head + '\n\n' + '\n'.join(rows) + ('\n\n_%d more change(s): see the change page._' % more if more > 0 else ''))
        note = '\n\n'.join(parts)
        if dry:
            try:
                os.makedirs(STAGE, exist_ok=True)
                with open(os.path.join(STAGE, f'3DS_ticket_{tid}.textile.txt'), 'w', encoding='utf-8') as fh:
                    fh.write(note)
            except OSError:
                pass
            print(f'### --3ds_ticket_write dry: 3DS changes for #{tid} not posted (preview: {outdir}/3DS_ticket_{tid}.textile.txt) ###')
            continue
        try:
            redmine.issue.update(int(tid), notes=note)
            pend.pop(tid, None)
            posted[tid] = ((posted.get(tid) or []) + [_ds3_post_key(oid, e) for oid, heading, es in specs_ for e in es])[-DS3_POSTED_MAX:]
            print(f'### 3DS: journal note added to #{tid} ({sum(len(x[2]) for x in specs_)} changes of {", ".join(x[1] for x in specs_)}) ###')
        except Exception as e:
            pend[tid] = {oid: es[-3000:] for oid, heading, es in specs_}          # posted with the changes of the next run
            print(f'--> WARNING: 3DS: the changes could not be added to ticket #{tid} ({e}): kept, they are posted at the next run')
    if not dry:
        try:
            with open(DS3_SPEC_TK_FILE + '.tmp', 'w', encoding='utf-8') as fh:
                json.dump(st, fh, separators=(',', ':'))
            os.replace(DS3_SPEC_TK_FILE + '.tmp', DS3_SPEC_TK_FILE)
        except OSError as e:
            print(f'--> WARNING: cannot save {DS3_SPEC_TK_FILE} ({e})')



def ds3_write_changes_page(entries, specs, stats):
    """output/3DS_Changes.html: the change tracking of the 3DS specifications as a dashboard page: cards, charts (amCharts) and a scrolling table with the multi-select column filters of the
    other dashboard tables, search, Copy / CSV / Excel / Print. entries = change dicts (newest first); specs = {object id: (heading, html file)}."""
    def lk(u, t):
        return '<a href="%s" target="_blank">%s</a>' % (html_escape(u, quote=True), html_escape(str(t)))
    kinds = ['Added', 'Updated', 'Moved', 'Removed']
    kcls = {'Added': 'ok', 'Updated': 'warn', 'Moved': 'plain', 'Removed': 'bad'}
    colors = {'Added': '#16a34a', 'Updated': '#f59e0b', 'Moved': '#64748b', 'Removed': '#e11d48'}
    heads = ['Last change', 'Specification', 'Type', 'Section', 'Name', 'Title', 'Revision', 'Maturity', 'Change', 'What changed', 'Changes', 'Who', 'Ticket', 'ECR#', 'Status', 'Open']
    body = ''
    tk_links = _ds3_tk_links()                                            # the page reads the live list from the server when it can
    snap = (stats or {}).get('snap') or {}
    # ONE row per 3DS item: all its changes (newest first) are its history in the panel. An item whose id changed keeps its older changes ('prev' of the change that found it)
    alias = {(e['oid'], e['prev']): e['id'] for e in entries if e.get('prev')}

    def root(oid, iid):
        seen = set()
        while (oid, iid) in alias and iid not in seen:
            seen.add(iid)
            iid = alias[(oid, iid)]
        return iid
    groups, order = {}, []
    for e in entries:                                                     # newest first: the first change of a group describes the item
        gk = (e['oid'], root(e['oid'], e['id']))
        if gk not in groups:
            groups[gk] = []
            order.append(gk)
        groups[gk].append(e)
    ITEMS = []
    for gk in order:
        es, e0 = groups[gk], groups[gk][0]
        sp = specs.get(e0['oid'], (e0['spec'], ''))
        cur = ((snap.get(e0['oid']) or {}).get('items') or {}).get(gk[1]) or {}      # what the item looks like now (revision / maturity of this run)
        ik = cur.get('k') or e0.get('ik') or ('chap' if e0.get('type') in DS3_CHAP else 'cmt' if e0.get('type') in DS3_CMT else 'req')
        ITEMS.append({'oid': e0['oid'], 'id': gk[1], 'ids': sorted({x['id'] for x in es} | {x['prev'] for x in es if x.get('prev')}), 'name': e0.get('name', ''), 'title': e0.get('title', ''),
                      'spec': sp[0], 'type': e0.get('type', ''), 'ik': ik, 'sec': e0.get('sec', ''), 'fn': sp[1] if e0['k'] != 'Removed' else '',
                      'rev': cur.get('rev', e0.get('rev', '')), 'mat': cur.get('mat', e0.get('mat', '')),
                      'ch': [{'d': x['d'], 'k': x['k'], 'what': x.get('what', ''), 'who': x.get('who', ''), 'when': x.get('when', ''), 'rev': x.get('rev', ''), 'mat': x.get('mat', ''),
                              'ct': x.get('ct', ''), 'key': _ds3_ckey(x)} for x in es]})
    seen_ids = {(it['oid'], i) for it in ITEMS for i in it['ids']}
    for oid_, (head_, fn_) in specs.items():      # every other item of the specification (no change recorded) = UNCHANGED: the whole picture of the 3DS target
        for iid, cur in (((snap.get(oid_) or {}).get('items')) or {}).items():
            if (oid_, iid) in seen_ids:
                continue
            ITEMS.append({'oid': oid_, 'id': iid, 'ids': [iid], 'name': cur.get('n', ''), 'title': cur.get('ti', ''), 'spec': head_, 'type': cur.get('t', ''), 'ik': cur.get('k') or 'req',
                          'sec': cur.get('sec', ''), 'fn': fn_, 'rev': cur.get('rev', ''), 'mat': cur.get('mat', ''), 'who': cur.get('who', ''), 'ch': []})
    tl_of = [[] if it['ik'] != 'req' else _ds3_tk_find(tk_links, it['oid'], it['ids'], it['name'], it['title']) for it in ITEMS]      # only a requirement needs a ticket (comments and chapters: n/a); one ticket per ECR#
    st_of = _ds3_statuses([t['tid'] for tl in tl_of for t in tl])
    na = '<span class="na" title="only a requirement needs a ticket">n/a</span>'
    for n, it in enumerate(ITEMS):
        e0, tl = (it['ch'][0] if it['ch'] else {'d': '-', 'k': '', 'what': '', 'who': it.get('who', '')}), tl_of[n]
        kinds_of = {}
        for x in it['ch']:
            kinds_of[x['k']] = kinds_of.get(x['k'], 0) + 1
        link = lk('%s#item_%s' % (it['fn'], it['id']), 'open') if it['fn'] else '-'
        if it['ik'] != 'req':
            tcell = ecell = scell = na
        else:
            tcell = ' '.join('<a class="tk" href="%s/issues/%s" target="_blank">#%s</a>' % (html_escape(base_redmine_url, quote=True), html_escape(str(t['tid'])), html_escape(str(t['tid']))) for t in tl)
            ecell = html_escape(', '.join(_ds3_ecr_of(t) or '?' for t in tl))
            scell = ' '.join(_ds3_stat_html(st_of.get(str(t['tid']))) for t in tl)
        _ct = e0.get('ct', '')
        _ct_b = ('<span class="bd bd-minor" title="Non-functional English/punctuation change (note added without reopening closed tickets)">Editorial</span>' if _ct == 'editorial' else
                 '<span class="bd bd-minor" title="HTML/formatting change only (note added without reopening closed tickets)">Formatting</span>' if _ct == 'formatting' else '')
        cells = [html_escape(e0['d']), html_escape(it['spec']), html_escape(it['type'] or '-'), html_escape(it['sec'] or '-'), html_escape(it['name'] or '-'), html_escape(it['title'] or '-'),
                 html_escape(it['rev'] or '-'), html_escape(it['mat'] or '-'), ('<span class="bd bd-%s">%s</span>' % (kcls[e0['k']], e0['k']) if e0['k'] else '<span class="bd bd-same">UNCHANGED</span>'), _ct_b + html_escape(e0['what'] or '-'),
                 '<span title="%s">%d</span>' % (html_escape(', '.join('%d %s' % (v, k) for k, v in kinds_of.items())), len(it['ch'])), html_escape(e0['who'] or '-'), tcell, ecell, scell, link]
        body += '<tr data-ik="%d">' % n + ''.join('<td>%s</td>' % c for c in cells) + '</tr>'
    weeks, by_spec = {}, {}
    today = date.today()
    mon0 = today - timedelta(days=today.weekday())
    wk_keys = [(mon0 - timedelta(weeks=i)).isoformat() for i in range(11, -1, -1)]
    for k in wk_keys:
        weeks[k] = {'w': 'W%d' % date.fromisoformat(k).isocalendar()[1], **{x: 0 for x in kinds}}
    for e in entries:
        sp = specs.get(e['oid'], (e['spec'], ''))
        s = by_spec.setdefault(sp[0], {'h': sp[0], **{x: 0 for x in kinds}})
        s[e['k']] += 1
        try:
            d0 = date.fromisoformat(e['d'])
            wk = (d0 - timedelta(days=d0.weekday())).isoformat()
            if wk in weeks:
                weeks[wk][e['k']] += 1
        except ValueError:
            pass
    cnt = {k: sum(1 for e in entries if e['k'] == k) for k in kinds}
    wk_ago = (today - timedelta(days=7)).isoformat()
    n7 = sum(1 for e in entries if e['d'] >= wk_ago)
    CH = {'pie': [{'c': k, 'v': cnt[k], 'fill': int(colors[k][1:], 16)} for k in kinds if cnt[k]], 'weeks': [weeks[k] for k in wk_keys], 'spec': sorted(by_spec.values(), key=lambda h: (-sum(h[x] for x in kinds), h['h'])),
          'cats': [[k, colors[k]] for k in kinds], 'wks': [[k, weeks[k]['w']] for k in wk_keys]}      # wks: [monday, 'W12'] of the last 12 weeks (charts of the page)
    n_tk = sum(1 for tl in tl_of if tl)
    n_od = len({str(t['tid']) for tl in tl_of for t in tl if (st_of.get(str(t['tid'])) or {}).get('overdue')})
    n_need = sum(1 for n, it in enumerate(ITEMS) if it['ik'] == 'req' and not tl_of[n] and not (it['ch'] and it['ch'][0]['k'] == 'Removed'))
    # ---- trend of the navy hero card: one point per day and specification [requirements, with a ticket, changes in no ticket, overdue tickets, changes]
    #      (the same counting as chData() of the page); ds3_history.json in the data folder, 400 days at most ----
    day = {}
    for n, it in enumerate(ITEMS):
        p = day.setdefault(it['spec'], [0, 0, 0, set(), 0])
        p[4] += len(it['ch'])
        if it['ik'] != 'req':
            continue
        tl = tl_of[n]
        if tl or not (it['ch'] and it['ch'][0]['k'] == 'Removed'):
            p[0] += 1
            p[1] += 1 if tl else 0
        p[2] += sum(1 for c in it['ch'] if not any(c.get('key') in (l.get('noted') or []) for l in tl))
        p[3].update(str(t['tid']) for t in tl if (st_of.get(str(t['tid'])) or {}).get('overdue'))
    ds3_hist = {}
    try:
        with open(DS3_HIST_FILE, encoding='utf-8') as fh:
            ds3_hist = json.load(fh) or {}
    except (OSError, ValueError):
        pass
    ds3_hist.setdefault(today.isoformat(), {}).update({s: [p[0], p[1], p[2], len(p[3]), p[4]] for s, p in day.items()})
    for d0 in sorted(ds3_hist)[:-400]:
        del ds3_hist[d0]
    try:
        with open(DS3_HIST_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump(ds3_hist, fh, ensure_ascii=False, separators=(',', ':'))
        os.replace(DS3_HIST_FILE + '.tmp', DS3_HIST_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {DS3_HIST_FILE} ({e}): the trend of the 3DS page is not kept')
    _hs = {v[0] for v in specs.values()}
    hist_js = [{'d': d0, 's': {k_: v_ for k_, v_ in ds3_hist[d0].items() if k_ in _hs}} for d0 in sorted(ds3_hist)]
    n_chap = sum(1 for it in ITEMS if it['ik'] == 'chap')
    n_pend = sum(p[2] for p in day.values())                    # changes of requirements in no ticket note (= the orange dots, the "not noted" of the navy card)
    cards = ('<div class="cards"><div title="requirements, comments and chapters with at least one change">Items changed<b>%d</b><small>%s</small></div><div>Changes recorded<b>%d</b></div><div>In the last 7 days<b class="warn">%d</b></div><div>Added<b class="good">%d</b></div><div>Updated<b class="warn">%d</b></div>'
             '<div>Moved<b>%d</b></div><div>Removed<b class="bad">%d</b></div>'
             '<div title="requirements with at least one linked ticket">Requirements with a ticket<b class="good">%d</b></div>'
             '<div title="requirements still in the specification with no linked ticket (comments, chapters and removed items need none)">Requirements without ticket<b class="warn">%d</b></div>'
             '<div title="changes of requirements not added to a ticket as a note yet (orange dots), also when the requirement has a ticket">Changes not noted in a ticket<b class="warn">%d</b></div>'
             '<div>Overdue tickets<b class="bad">%d</b></div></div>'
             '<div class="meta" style="margin-top:8px"><b>Only a requirement needs a ticket</b>; comments and chapters show n/a and are not counted. '
             'A requirement <b>has a ticket</b> when a ticket is linked to it (with + without = the requirements of the navy card). '
             'A <b>change is noted</b> when it was added to its ticket as a note (by the script or with "Add ... as a note"); a requirement can have a ticket and still have changes not noted (orange dots).</div>') % (
        sum(1 for it in ITEMS if it['ch']), '', len(entries), n7, cnt['Added'], cnt['Updated'], cnt['Moved'], cnt['Removed'], n_tk, n_need, n_pend, n_od)
    n_live = [it for it in ITEMS if not (it['ch'] and it['ch'][0]['k'] == 'Removed')]
    ty_n = {k: sum(1 for it in n_live if it['ik'] == k) for k in ('req', 'cmt', 'chap')}
    cards = cards.replace('<div class="cards">', '<div class="cards"><div title="all requirements, comments and chapters of the specifications">Items in total<b>%d</b></div><div>Requirements<b>%d</b></div>'
                          '<div>Comments<b>%d</b></div><div>Chapters<b>%d</b></div><div title="items with no recorded change">Unchanged<b class="good">%d</b></div>' % (
                              len(n_live), ty_n['req'], ty_n['cmt'], ty_n['chap'], sum(1 for it in ITEMS if not it['ch'])), 1)
    # the numbers of each specification for its line in the Summary (progress = requirements / comments whose tickets are all closed)
    # (DS3_SPEC_STATS is cleared by the caller: the page writer runs once per specification)
    for n, it in enumerate(ITEMS):
        s = DS3_SPEC_STATS.setdefault(it['oid'], {'items': 0, 'req': 0, 'cmt': 0, 'chap': 0, 'chg_items': 0, 'chg': 0, 'chg7': 0, 'with_tk': 0, 'done': 0, 'no_tk': 0, 'pend': 0, 'tk': {}})
        gone = bool(it['ch']) and it['ch'][0]['k'] == 'Removed'
        s['chg'] += len(it['ch'])
        s['chg7'] += sum(1 for c in it['ch'] if c['d'] >= wk_ago)
        s['chg_items'] += 1 if it['ch'] else 0
        tl = tl_of[n]
        sts = [st_of.get(str(t['tid'])) or {} for t in tl]
        for t, x in zip(tl, sts):
            if x:
                s['tk'][str(t['tid'])] = x
        if gone and not tl:
            continue
        s['items'] += 1
        s[it['ik'] if it['ik'] in ('req', 'cmt', 'chap') else 'req'] += 1
        if it['ik'] == 'req':
            s['pend'] += sum(1 for c in it['ch'] if not any(c.get('key') in (l.get('noted') or []) for l in tl))
            if tl:
                s['with_tk'] += 1
                live_ = [x for x in sts if x]
                if live_ and all(x.get('state') in ('closed', 'ended') for x in live_):
                    s['done'] += 1
            elif not gone:
                s['no_tk'] += 1
    # ---- compact cards: six aligned numbers (progress, requirements, with / without ticket, changes of the week, overdue tickets); the counts come from DS3_SPEC_STATS, like the Summary lines ----
    _st = [DS3_SPEC_STATS.get(o_) or {} for o_ in specs]
    _sp_req = sum(x.get('req', 0) for x in _st)
    _sp_tk = sum(x.get('with_tk', 0) for x in _st)
    _sp_done = sum(x.get('done', 0) for x in _st)
    _sp_no = sum(x.get('no_tk', 0) for x in _st)
    _pct = round(100.0 * (_sp_tk + _sp_done) / (2 * _sp_req)) if _sp_req else 0

    def _card(lbl, val, sub='', cls='', tip=''):
        return ('<div' + (' title="' + html_escape(tip, quote=True) + '"' if tip else '') + '>' + lbl + '<b' + (' class="' + cls + '"' if cls else '') + '>' + str(val) + '</b>' +
                ('<small>' + sub + '</small>' if sub else '') + '</div>')
    cards = ('<style>.cards{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:10px}.cards div{min-height:78px}@media(max-width:1100px){.cards{grid-template-columns:repeat(3,minmax(0,1fr))}}</style><div class="cards">' +
             _card('Progress', str(_pct) + '%', str(_sp_tk) + ' with a ticket, ' + str(_sp_done) + ' closed', 'good' if _pct >= 80 else 'warn' if _pct >= 50 else 'bad',
                   'progress = (requirements with a ticket + requirements whose tickets are closed or ended) / (2 x requirements)') +
             _card('Requirements', _sp_req, 'of ' + str(len(n_live)) + ' items (' + str(ty_n['cmt']) + ' comments, ' + str(ty_n['chap']) + ' chapters)', '', 'only a requirement needs a ticket') +
             _card('With a ticket', _sp_tk, 'of ' + str(_sp_req) + ' requirements', 'good', 'requirements with at least one linked ticket') +
             _card('Without a ticket', _sp_no, 'still need one', 'warn' if _sp_no else 'good', 'requirements still in the specification with no linked ticket') +
             _card('Changes, last 7 days', n7, str(len(entries)) + ' recorded, ' + str(n_pend) + ' not noted', 'warn' if n7 else '', 'not noted = changes of requirements not yet added to a ticket as a note (orange dots)') +
             _card('Overdue tickets', n_od, '', 'bad' if n_od else 'good', 'open tickets past their due date') + '</div>' +
             '<div class="meta" style="margin-top:8px"><b>Only a requirement needs a ticket</b>; comments and chapters show n/a. Progress counts 50% for a requirement with a ticket and 100% when its ticket is closed '
             '(Aborted / Stopped count as closed). A change is noted when it was added to its ticket as a note; an orange dot = not noted yet.</div>')
    css = """
:root{--primary:#2563eb;--primary-light:#eff6ff;--s900:#0f172a;--s800:#1e293b;--s700:#334155;--s500:#64748b;--s200:#e2e8f0;--s100:#f1f5f9;--s50:#f8fafc;--r:14px}
*{box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;background:#f1f5f9;color:var(--s800);margin:0;padding:24px 20px}
.wrap{max-width:1700px;margin:0 auto}
.top-nav{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;flex-wrap:wrap;gap:12px}
#backButton{display:inline-flex;align-items:center;gap:8px;background:#fff;color:var(--s700);border:1px solid var(--s200);border-radius:10px;padding:9px 16px;font-size:.88rem;font-weight:600;text-decoration:none}
.header-card{background:rgba(255,255,255,.95);border:1px solid var(--s200);border-radius:var(--r);padding:20px 24px;margin:0 0 12px;box-shadow:0 4px 18px rgba(15,23,42,.05)}
.header-card h1{font-size:1.35rem;margin:0 0 6px;color:var(--s900)}.meta{color:var(--s500);font-size:.85rem;line-height:1.6}
.cards{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}.cards div{background:var(--s50);border:1px solid var(--s200);border-radius:10px;padding:8px 14px;font-size:.78rem;color:var(--s500);font-weight:600}
.cards b{display:block;font-size:1.4rem;color:var(--s900)}.cards b.good{color:#16a34a}.cards b.warn{color:#d97706}.cards b.bad{color:#e11d48}
.cards small{display:block;font-size:.68rem;font-weight:500;color:var(--s500);margin-top:1px}.cards div[title]{cursor:help}
a[title*="amCharts"],a[href*="amcharts.com"]{display:none!important}
.charts{display:grid;grid-template-columns:minmax(280px,1fr) minmax(420px,2fr) minmax(300px,1fr);gap:14px;margin:12px 0}
.chart-card{background:rgba(255,255,255,.98);border:1px solid var(--s200);border-radius:var(--r);padding:12px 14px;box-shadow:0 4px 20px rgba(15,23,42,.05)}
.chart-card h3{margin:0 0 6px;font-size:.9rem;color:var(--s900)}.chart{width:100%;height:300px}.nochart{padding:40px 10px;color:var(--s500);text-align:center}
.table-card{background:rgba(255,255,255,.98);border:1px solid var(--s200);border-radius:var(--r);padding:12px 16px;box-shadow:0 4px 20px rgba(15,23,42,.05)}
.t{width:100%;border-collapse:separate;border-spacing:0;font-size:.82rem}
.t th{background:var(--s800);color:#fff;font-size:.72rem;text-transform:uppercase;letter-spacing:.04em;padding:10px;text-align:left}
.t td{padding:8px 10px;border-bottom:1px solid var(--s200);color:var(--s700);vertical-align:top}
.t a{color:var(--primary);text-decoration:none;font-weight:600}.t a:hover{text-decoration:underline}
.bd{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.74rem;font-weight:700;white-space:nowrap}
.bd-ok{background:#dcfce7;color:#166534;border:1px solid #86efac}.bd-warn{background:#fef3c7;color:#92400e;border:1px solid #fcd34d}.bd-bad{background:#ffe4e6;color:#9f1239;border:1px solid #fda4af}.bd-plain{background:#f1f5f9;color:#475569;border:1px solid #cbd5e1}.bd-same{background:#ecfdf5;color:#047857;border:1px solid #6ee7b7}.bd-minor{background:#f0f9ff;color:#0369a1;border:1px solid #bae6fd;margin-right:5px}
.dataTables_wrapper{font-size:.82rem;color:var(--s700)}
.dataTables_wrapper .dataTables_filter input,.dataTables_wrapper .dataTables_length select{border:1.5px solid var(--s200);border-radius:8px;padding:5px 9px;background:#fff}
.dt-buttons{margin-bottom:8px}.dt-button{border:1px solid var(--s200) !important;background:#fff !important;border-radius:8px !important;padding:4px 12px !important;font-weight:600 !important;color:var(--s700) !important}
.t thead tr.flt th{background:#f1f5f9;padding:6px 8px;text-transform:none;font-weight:500}
.msb{width:100%;min-width:80px;text-align:left;padding:4px 22px 4px 8px;border:1.5px solid var(--s200);border-radius:6px;background:#fff;font-size:.76rem;color:var(--s700);cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.msb.on{border-color:var(--primary);background-color:var(--primary-light);color:var(--primary);font-weight:600}
#msg{display:none;position:fixed;z-index:200;width:300px;background:#fff;border:1px solid var(--s200);border-radius:10px;box-shadow:0 10px 30px rgba(15,23,42,.2);padding:10px}
#msg .mss{width:100%;padding:6px 9px;border:1.5px solid var(--s200);border-radius:8px;font-size:.82rem}
#msg .msa{display:flex;gap:14px;margin:8px 2px 2px;font-size:.78rem}#msg .msa a{color:var(--primary);font-weight:600;text-decoration:none}
#msg .msl{max-height:260px;overflow-y:auto;margin-top:4px}#msg .msl label{display:flex;gap:7px;align-items:center;padding:4px;border-radius:6px;font-size:.8rem;cursor:pointer}
#msg .msl label .n{margin-left:auto;color:var(--s500);font-size:.74rem}
#fclr{border:1px solid var(--s200);background:#fff;border-radius:10px;padding:9px 14px;font-weight:600;color:var(--s700);cursor:pointer}
.fcbtn{display:inline-block;background:var(--primary);color:#fff !important;border-radius:10px;padding:8px 16px;font-weight:700;text-decoration:none;font-size:.9rem}.fcbtn:hover{background:#1d4ed8}
#fc a{color:var(--primary);font-weight:600;text-decoration:none}
@media(max-width:1100px){.charts{grid-template-columns:1fr}}
/* ticket of a 3DS item: column + panel (create / link / note need redmine_dashboard_server.py) */
#chg tbody tr{cursor:pointer}#chg tbody tr.tksel td{background:var(--primary-light)!important}
.tkdot{display:inline-block;width:8px;height:8px;border-radius:50%;background:#f59e0b;margin-left:6px;vertical-align:middle}
body.tklive .tkadd::after{content:'+ ticket';color:var(--s500);font-size:.74rem;border:1px dashed #cbd5e1;border-radius:6px;padding:1px 6px}
#tkp{position:fixed;top:0;right:0;height:100vh;width:min(640px,94vw);background:#fff;box-shadow:-8px 0 30px rgba(15,23,42,.18);transform:translateX(105%);transition:transform .25s ease;z-index:1000;display:flex;flex-direction:column}
#tkp.open{transform:translateX(0)}
#tkph{padding:14px 18px;border-bottom:1px solid var(--s200);display:flex;gap:10px;align-items:flex-start}#tkph h3{flex:1;margin:0;font-size:1rem;color:var(--s900);overflow-wrap:anywhere}
#tkph a{font-size:.8rem;white-space:nowrap;color:var(--primary);font-weight:600;text-decoration:none}
#tkpx{border:none;background:var(--s100);border-radius:8px;width:32px;height:32px;cursor:pointer;font-size:1.1rem}
#tkpb{padding:14px 18px 40px;overflow-y:auto;flex:1;font-size:.86rem}#tkpb h4{font-size:.74rem;text-transform:uppercase;letter-spacing:.06em;color:var(--s500);margin:18px 0 8px}
.tki{background:var(--s50);border:1px solid var(--s200);border-radius:10px;padding:10px 12px;margin-bottom:8px}
.na{color:#94a3b8;font-size:.76rem}
.sb{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.74rem;font-weight:700;white-space:nowrap;background:#f1f5f9;color:#475569;margin:1px 2px 1px 0}
.sb-open{background:#dbeafe;color:#1d4ed8}.sb-closed{background:#d1fae5;color:#047857}.sb-ended{background:#e2e8f0;color:#64748b}.sb-od{background:#ffe4e6;color:#be123c;border:1px solid #fda4af}
.tkc{border:1px solid var(--s200);border-left:4px solid var(--primary);border-radius:10px;padding:10px 12px;margin:0 0 10px}.tkc .tkdd summary,.tknew summary{cursor:pointer;font-weight:700;color:var(--s700);margin:6px 0}
.tkhist{max-height:300px;overflow:auto;border:1px solid var(--s200);border-radius:10px}.tkhist .t{font-size:.78rem}.tkhist .t th{position:sticky;top:0}
.tkf{display:flex;flex-direction:column;gap:8px}.tkg{display:grid;grid-template-columns:1fr 1fr;gap:8px}#tksub{background:var(--s50)}.tkf label{display:flex;flex-direction:column;gap:3px;font-size:.75rem;font-weight:600;color:var(--s500)}
.tkf input,.tkf select,.tkf textarea,#tknote{font:inherit;font-size:.84rem;padding:6px 8px;border:1px solid var(--s200);border-radius:8px;background:#fff;color:var(--s800);width:100%}
#tkpb button{border:1px solid var(--s200);background:#fff;border-radius:8px;padding:6px 14px;font-weight:700;color:var(--s700);cursor:pointer}
#tkpb button.pri{background:var(--primary);border-color:var(--primary);color:#fff}#tkpb button:disabled{opacity:.6;cursor:wait}
.tka{display:flex;gap:8px;align-items:flex-start;flex-wrap:wrap;margin:8px 0}.tka details{flex:1 1 100%}.tka summary{cursor:pointer;font-weight:700;color:var(--s800);margin-bottom:6px}
.tkn{color:#166534;font-weight:700}.tkerr{background:#ffe4e6;color:#9f1239;border-radius:8px;padding:8px 10px;margin:8px 0}.tkok{background:#dcfce7;color:#166534;border-radius:8px;padding:8px 10px;margin:8px 0}
.tkj{border-top:1px solid var(--s100);padding:8px 0}.tkj .meta{font-size:.76rem}.tkw{overflow-wrap:anywhere}.tkw table{border-collapse:collapse}.tkw td,.tkw th{border:1px solid var(--s200);padding:3px 6px}
"""
    js = """
var CH=__CH__,FC=__FC__,SPT=__SPT__,HS=-1,DT=null,SEL=[],TXT=[],MS={i:null};
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function plain(h){var d=document.createElement('div');d.innerHTML=h;return d.textContent.trim()}
function rx(s){return s.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&')}
function msCount(i){
  var o={};
  for(var r=0;r<TXT.length;r++){
    var ok=true;
    for(var j=0;j<SEL.length;j++){if(j===i)continue;var s=SEL[j];if(s&&s.n&&!s.v[TXT[r][j]]){ok=false;break}}
    if(ok){var v=TXT[r][i];o[v]=(o[v]||0)+1}
  }
  return o;
}
function msLabel(i){
  var s=SEL[i],b=document.querySelector('tr.flt button[data-c="'+i+'"]'),k=Object.keys(s.v);if(!b)return;
  b.textContent=!k.length?'All':(k.length===1?(k[0]||'(empty)'):k.length+' selected');b.className='msb'+(k.length?' on':'');b.title=k.join(', ');
}
function msApply(i){
  var s=SEL[i],k=Object.keys(s.v);s.n=k.length;
  DT.column(i).search(k.length?'^\\\\s*('+k.map(function(v){return rx(v).replace(/ /g,'\\\\s+')}).join('|')+')\\\\s*$':'',true,false).draw();
  msLabel(i);
}
function msRender(){
  var i=MS.i,g=document.getElementById('msg'),q=g.querySelector('.mss').value.toLowerCase(),o=msCount(i),s=SEL[i];
  Object.keys(s.v).forEach(function(k){if(!(k in o))o[k]=0});
  var keys=Object.keys(o).sort().filter(function(k){return !q||k.toLowerCase().indexOf(q)>=0});
  g.querySelector('.msl').innerHTML=keys.slice(0,600).map(function(k){return '<label><input type="checkbox" value="'+esc(k)+'"'+(s.v[k]?' checked':'')+'> <span>'+esc(k||'(empty)')+'</span><span class="n">'+o[k]+'</span></label>'}).join('')+(keys.length?'':'<div class="meta">no value</div>');
}
/* the list works like Excel: type a value and / or tick values, then press OK (nothing is filtered before); Cancel / Esc / a click outside drops what was ticked */
var MSBK=null;
function msCur(){return SEL[MS.i]}
function msKeep(){MSBK=JSON.stringify(msCur().v)}
function msCancel(){var g=document.getElementById('msg');if(MSBK!==null){msCur().v=JSON.parse(MSBK)}MSBK=null;g.style.display='none'}
function msOk(){var g=document.getElementById('msg'),s=msCur();
  if(!Object.keys(s.v).length&&g.querySelector('.mss').value.trim())g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});      /* a typed value and nothing ticked: all the values found */
  MSBK=null;msApply(MS.i);g.style.display='none'}
function msOpen(i,btn){
  var g=document.getElementById('msg');
  var same=(g.style.display==='block'&&MS.i===i);
  msCancel();
  if(same)return;
  MS.i=i;msKeep();g.querySelector('.mss').value='';msRender();
  var r=btn.getBoundingClientRect();g.style.display='block';
  g.style.left=Math.max(6,Math.min(r.left,window.innerWidth-g.offsetWidth-8))+'px';g.style.top=(r.bottom+4)+'px';g.querySelector('.mss').focus();
}
function setKind(v){var i=0,hs=document.querySelectorAll('#chg thead tr:first-child th');for(var k=0;k<hs.length;k++)if(hs[k].textContent.trim()==='Change')i=k;
  SEL[i]={v:{},n:0};if(v)SEL[i].v[v]=1;msApply(i);window.scrollTo({top:document.getElementById('chg').getBoundingClientRect().top+window.pageYOffset-60,behavior:'smooth'})}
function initTable(){
  var t=document.getElementById('chg'),rows=[].slice.call(t.tBodies[0].rows),n=t.tHead.rows[0].cells.length;
  TXT=rows.map(function(r){return [].map.call(r.cells,function(c){return c.textContent.split(String.fromCharCode(10)).join(' ').trim()})});
  for(var i=0;i<n;i++)SEL[i]={v:{},n:0};
  var ex=function(d){return plain(String(d).split('<br>').join('; '))};
  DT=jQuery(t).DataTable({paging:true,searching:true,ordering:true,info:true,autoWidth:false,pageLength:25,scrollX:true,scrollY:'62vh',scrollCollapse:true,order:[],lengthMenu:[[10,25,50,-1],[10,25,50,'All']],
    dom:'Blfrtip',buttons:[{extend:'copyHtml5',text:'Copy',exportOptions:{format:{body:ex}}},{extend:'csvHtml5',text:'CSV',exportOptions:{format:{body:ex}}},{extend:'excelHtml5',text:'Excel',exportOptions:{format:{body:ex}}},{extend:'print',text:'Print',exportOptions:{format:{body:ex}}}]});
  var hd=jQuery(DT.table().header()),fr=jQuery('<tr class="flt"></tr>');
  for(var i=0;i<n;i++)(function(i){
    var th=jQuery('<th></th>'),vals={};TXT.forEach(function(r){vals[r[i]]=1});
    if(Object.keys(vals).length>=2&&Object.keys(vals).length<=3000){var b=jQuery('<button type="button" class="msb" data-c="'+i+'">All</button>');b.on('click',function(e){e.stopPropagation();msOpen(i,this)});th.append(b)}
    fr.append(th);
  })(i);
  hd.append(fr);DT.columns.adjust();
  var g=document.getElementById('msg');
  g.addEventListener('click',function(e){e.stopPropagation()});
  g.querySelector('.mss').oninput=msRender;
  g.addEventListener('change',function(e){var c=e.target;if(!c||c.type!=='checkbox')return;var s=SEL[MS.i];if(c.checked)s.v[c.value]=1;else delete s.v[c.value]});
  g.querySelector('.msall').onclick=function(e){e.preventDefault();var s=SEL[MS.i];g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});msRender()};
  g.querySelector('.msnone').onclick=function(e){e.preventDefault();SEL[MS.i].v={};msRender()};
  g.querySelector('.msok').onclick=function(e){e.preventDefault();msOk()};
  g.querySelector('.mscn').onclick=function(e){e.preventDefault();msCancel()};
  g.querySelector('.mss').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();msOk()}});
  document.addEventListener('click',function(){msCancel()});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')msCancel()});
  document.getElementById('fclr').onclick=function(){DT.search('').columns().search('');for(var i=0;i<SEL.length;i++){SEL[i]={v:{},n:0};msLabel(i)}DT.draw()};
  document.getElementById('f').oninput=function(){DT.search(this.value).draw()};
  [].forEach.call(document.querySelectorAll('#chg thead tr:first-child th'),function(h,k){if(h.textContent.trim()==='Specification')HS=k});
  DT.on('draw',fcFromFilter);
  applyHash();fcFromFilter();window.addEventListener('hashchange',applyHash);
  tkInit();
}
function fcFromFilter(){var k=HS>=0&&SEL[HS]?Object.keys(SEL[HS].v):[];showFc(k.length===1?k[0]:'')}
function showFc(n){      /* the link to the full content page: of the specification the table is filtered to, else of all */
  var e=document.getElementById('fc');if(!e)return;
  var tk=function(k){var t=SPT[k];return t?'<a class="fcbtn" href="'+esc(t[1])+'" target="_blank" title="the changes of this specification are added to the journal of this ticket">Ticket #'+esc(t[0])+' &#8599;</a>':''};      /* column Ticket of the 3DS sheet */
  if(n&&FC[n]){e.innerHTML='<a class="fcbtn" href="'+esc(FC[n])+'">Open the full content of <b>'+esc(n)+'</b> &rarr;</a> '+tk(n);return}
  e.innerHTML='Full content pages: '+Object.keys(FC).map(function(k){return '<a href="'+esc(FC[k])+'">'+esc(k)+'</a>'+(SPT[k]?' (<a href="'+esc(SPT[k][1])+'" target="_blank" title="ticket of this specification">#'+esc(SPT[k][0])+'</a>)':'')}).join(' &middot; ');
}
function applyHash(){      /* the link of a specification in the Summary opens this page with #spec=<name>: the table is filtered to it */
  if(!DT||location.hash.indexOf('#spec=')!==0)return;
  var v=decodeURIComponent(location.hash.substr(6)),hs=document.querySelectorAll('#chg thead tr:first-child th'),i=-1;
  for(var k=0;k<hs.length;k++)if(hs[k].textContent.trim()==='Specification')i=k;
  if(i<0)return;
  SEL[i]={v:{},n:0};SEL[i].v[v]=1;msApply(i);
}
/* ---- ONE row per 3DS item: ITEMS[i] = the item and ALL its changes (newest first, the history of the panel).
   The Redmine tickets of an item - one per ECR#, so an item can have several - are found by one of its ids, else the same name, else the same title (inside one
   specification); chapters have no ticket. The links are kept by redmine_dashboard_server.py (ds3_tickets.json, shared by everyone); opened from a file the page
   shows the links / statuses of the last run. ---- */
var ITEMS=__ITEMS__,TK=__TK__,ST=__ST__,HIST=__HIST__,RMB=__RMB__,LIVE=false,TKC=-1,ECC=-1,STC=-1,TKM=null,TKR=null;
function tkNorm(s){return String(s||'').replace(/\\s+/g,' ').trim().toLowerCase()}
function tkIds(it){return it.ids&&it.ids.length?it.ids:[it.id]}
function tkHasId(x,ids){return ids.some(function(id){return String(x.id)===String(id)||(x.ids||[]).map(String).indexOf(String(id))>=0})}
function tkTks(it){      /* the tickets of the item, oldest first (same rule as the server and the summary script) */
  if(!it||it.ik!=='req')return [];
  var same=TK.filter(function(x){return String(x.oid)===String(it.oid)}),ids=tkIds(it),k;
  var marks=same.filter(function(x){return x.src==='none'&&tkHasId(x,ids)}),exAll=marks.some(function(x){return !x.tid}),ex={};
  marks.forEach(function(x){if(x.tid)ex[String(x.tid)]=1});
  var real=same.filter(function(x){return x.tid&&x.src!=='none'&&!ex[String(x.tid)]}),res=real.filter(function(x){return tkHasId(x,ids)});
  if(!res.length&&!exAll){var by=[['name',it.name],['title',it.title]];
    for(k=0;k<by.length;k++){var v=tkNorm(by[k][1]);res=v?real.filter(function(x){return tkNorm(x[by[k][0]])===v}):[];if(res.length)break}}
  var out=[],pos={};
  res.slice().sort(function(a,b){var x=String(a.at||''),y=String(b.at||'');return x<y?-1:x>y?1:0}).forEach(function(x){var t=String(x.tid);if(t in pos)out[pos[t]]=x;else{pos[t]=out.length;out.push(x)}});
  return out}
function tkEcrOf(l){var v=String(l.ecr||'');if(!v){var m=/\\[\\s*(ECR[^\\]]*)\\]/i.exec(l.subject||'');v=m?m[1]:''}return tkEcr(v)}
function tkIt(tr){return ITEMS[+tr.dataset.ik]}
function tkRows(){return DT?DT.rows().nodes().toArray():[].slice.call(document.querySelectorAll('#chg tbody tr'))}
function tkIn(c,l){return (l.noted||[]).indexOf(c.key)>=0}
function tkPending(it,tks){return it.ch.filter(function(c){return !tks.some(function(l){return tkIn(c,l)})})}      /* the changes that are in NO ticket of the item */
var NA='<span class="na" title="only a requirement needs a ticket">n/a</span>';
function tkCell(it){if(it.ik!=='req')return NA;var tks=tkTks(it);if(!tks.length)return '<span class="tkadd"></span>';var n=tkPending(it,tks).length;
  return tks.map(function(l){return '<a class="tk" href="'+esc(RMB+'/issues/'+l.tid)+'" target="_blank" title="'+esc((tkEcrOf(l)||'')+' '+(l.subject||''))+'">#'+esc(l.tid)+'</a>'}).join(' ')+
    (LIVE&&n?'<span class="tkdot" title="'+n+' change(s) in no ticket yet: click the row"></span>':'')}
function tkTkTxt(it){return it.ik!=='req'?'n/a':tkTks(it).map(function(l){return '#'+l.tid}).join(' ')}
function tkEcrTxt(it){return it.ik!=='req'?'n/a':tkTks(it).map(function(l){return tkEcrOf(l)||'?'}).join(', ')}
function tkSI(tid){return ST[String(tid)]||null}      /* {status, state: open|closed|ended, overdue, due ...} of a ticket */
function tkStat1(tid){var i=tkSI(tid);return i?(i.status||'?')+(i.overdue?' (overdue)':''):'?'}
function tkStatTxt(it){return it.ik!=='req'?'n/a':tkTks(it).map(function(l){return tkStat1(l.tid)}).join(', ')}
function tkStatHtml1(tid){var i=tkSI(tid);if(!i)return '<span class="sb">?</span>';      /* same as _ds3_stat_html of the script: open tickets past their due date are overdue; aborted / stopped / suspended = ended (not closed) */
  return '<span class="sb sb-'+esc(i.state||'open')+(i.overdue?' sb-od':'')+'" title="'+esc(i.state||'')+'">'+esc(i.status||'?')+(i.overdue?' &middot; overdue ('+esc(i.due||'')+')':'')+'</span>'}
function tkStatHtml(it){return it.ik!=='req'?NA:tkTks(it).map(function(l){return tkStatHtml1(l.tid)}).join(' ')}
function tkAll(){if(!DT||TKC<0)return;
  tkRows().forEach(function(tr){var ix=DT.row(tr).index(),it=tkIt(tr),ch=it.ik!=='req';
    DT.cell(ix,TKC).data(tkCell(it));
    if(ECC>=0)DT.cell(ix,ECC).data(ch?NA:esc(tkEcrTxt(it)));
    if(STC>=0)DT.cell(ix,STC).data(tkStatHtml(it));
    if(TXT[ix]){TXT[ix][TKC]=tkTkTxt(it);if(ECC>=0)TXT[ix][ECC]=tkEcrTxt(it);if(STC>=0)TXT[ix][STC]=tkStatTxt(it)}});
  DT.draw(false);if(TKON)tkChart()}      /* live statuses: the chart follows (it is first drawn by initCharts) */
function tkReload(done){
  fetch('/api/ds3/tickets',{headers:{'X-Requested-By':'dashboard'}}).then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.json()})
   .then(function(j){TK=j.links||[];if(j.status)ST=j.status;if(j.base)RMB=j.base;LIVE=true;document.body.classList.add('tklive');tkAll();if(done)done()})
   .catch(function(){if(done&&LIVE)done()})}
function tkUrl(it){return it.fn?new URL(it.fn+'#item_'+encodeURIComponent(it.id),location.href).href:''}
function tkCellT(s){return String(s==null?'':s).replace(/[\\r\\n]+/g,' ').replace(/\\|/g,'/').trim()||'-'}
/* ---- description of a new ticket = the content of the 3DS requirement (read from its full content page, as Textile) + the mandatory Progress part ---- */
var TKDOC={};
function tkTx(n){
  if(n.nodeType===3)return n.nodeValue.replace(/\\s+/g,' ');
  if(n.nodeType!==1)return '';
  var t=n.tagName.toLowerCase(),inner=function(){return [].map.call(n.childNodes,tkTx).join('')},s;
  if(t==='br')return '\\n';
  if(t==='img'||t==='script'||t==='style')return '';          /* the pictures need the 3DS login: not copied */
  if(t==='b'||t==='strong'){s=inner().trim();return s?' *'+s+'* ':''}
  if(t==='i'||t==='em'){s=inner().trim();return s?' _'+s+'_ ':''}
  if(t==='li')return '\\n* '+inner().trim();
  if(t==='table')return '\\n\\n'+[].map.call(n.querySelectorAll('tr'),function(r){return '|'+[].map.call(r.children,function(c){return ' '+tkCellT(tkTx(c))+' '}).join('|')+'|'}).join('\\n')+'\\n\\n';
  if(/^(p|div|h[1-6]|ul|ol|tr|pre|blockquote)$/.test(t))return '\\n'+inner()+'\\n';
  return inner()}
function tkTxt(node){return tkTx(node).split('\\n').map(function(l){return l.replace(/ +/g,' ').trim()}).join('\\n').replace(/\\n{3,}/g,'\\n\\n').trim()}
function tkContent(it,cb){      /* the text of the item in output/<full content page>#item_<id> ('' for a removed item / no page) */
  if(!it.fn){cb('');return}
  var go=function(doc){var el=doc&&doc.getElementById('item_'+it.id),rq=el&&(el.querySelector('.rq')||el.querySelector('h1,h2,h3,h4,h5,h6'));cb(rq?tkTxt(rq):'')};
  if(TKDOC[it.fn]){go(TKDOC[it.fn]);return}
  fetch(it.fn).then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.text()})
   .then(function(t){TKDOC[it.fn]=new DOMParser().parseFromString(t,'text/html');go(TKDOC[it.fn])}).catch(function(){cb('')})}
function lsG(k){try{return localStorage.getItem(k)||''}catch(e){return ''}}
function lsS(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function tkTags(){var m={};try{m=JSON.parse(lsG('ds3Tags')||'{}')||{}}catch(e){}return m}
function tkTpl(it){var mem=tkTags(),L=[];      /* the headers and [tags] are mandatory; Map2TS_number = the requirement id (Name column), the other values = what you typed last time */
  ((TKM&&TKM.template)||[]).forEach(function(s){L.push(s.head,'');(s.tags||[]).forEach(function(t){L.push('['+t+']: '+(t==='Map2TS_number'?(it.name||'-'):(mem[t]||'')))});if((s.tags||[]).length)L.push('')});
  return L.join('\\n')}
function tkDesc(it,content){var u=tkUrl(it);
  return 'h2. 3DS requirement\\n\\n*'+(it.name||it.id)+'* '+(it.title||'')+' ('+it.spec+(it.sec?', section '+it.sec:'')+(it.rev?', revision '+it.rev:'')+(it.mat?', '+it.mat:'')+')'+(u?' - "open in the dashboard":'+u:'')+'\\n\\n'+
    (content||'(no content found for this item in the full content page)')+'\\n\\n'+tkTpl(it)}
function tkMissing(desc){var miss=[];      /* same check as the server */
  ((TKM&&TKM.template)||[]).forEach(function(s){var lines=desc.split(/\\r?\\n/).map(function(l){return l.trim()});
    if(lines.indexOf(s.head)<0)miss.push(s.head);
    (s.tags||[]).forEach(function(t){if(!lines.some(function(l){return l.indexOf('['+t+']')===0&&/^[^:]*\\]\\s*:/.test(l)}))miss.push('['+t+']')})});
  return miss}
function tkEcr(v){v=String(v||'').trim().toUpperCase().replace(/^ECR[#_ -]*/,'');return v?'ECR'+(/^[0-9]+$/.test(v)&&v.length<4?('0000'+v).slice(-4):v):''}
function tkV(id){var e=document.getElementById(id);return e?(e.value||'').trim():''}
function tkSubj(){var ip=tkV('tkip');return '['+tkV('tkpl')+']['+ip+'][02_01_Doc]_TS >> '+tkV('tkms')+' >> '+ip+' >> ['+tkEcr(tkV('tkecr'))+'] '+tkV('tkti')}
function tkSubjShow(){var s=document.getElementById('tksub');if(s)s.value=tkSubj().slice(0,255)}
function tkNote(it,chs){var u=tkUrl(it),L=['*3DS change'+(chs.length>1?'s':'')+' of this item found by the dashboard:*',''];
  chs.slice().reverse().forEach(function(c){L.push('* '+c.d+' '+c.k+': '+(c.what||'')+(c.rev?' (revision '+c.rev+')':'')+(c.who?' - who: '+c.who:''))});
  L.push('','Item: '+(it.name||'')+' '+(it.title||'')+(it.sec?' (section '+it.sec+')':'')+(u?' - "open in the dashboard":'+u:''));
  return L.join('\\n')}
function tkMsg(h){var m=document.getElementById('tkmsg');if(m)m.innerHTML=h}
function tkPost(body,okText){
  var btns=document.querySelectorAll('#tkpb button');[].forEach.call(btns,function(b){b.disabled=true});tkMsg('<div class="meta">working ...</div>');
  var it=tkIt(TKR);body.oid=it.oid;body.id=it.id;body.ids=tkIds(it);body.name=it.name;body.title=it.title;body.spec=it.spec;
  fetch('/api/ds3/ticket',{method:'POST',headers:{'Content-Type':'application/json','X-Requested-By':'dashboard'},body:JSON.stringify(body)})
   .then(function(r){return r.json().then(function(j){return {ok:r.ok,st:r.status,j:j}})})
   .then(function(x){
     if(x.ok&&x.j.ok){tkReload(function(){tkOpen(TKR);tkMsg('<div class="tkok">'+okText(x.j)+'</div>')});return}
     if(x.st===409&&x.j.link){tkReload(function(){tkOpen(TKR);tkMsg('<div class="tkerr">'+esc(x.j.error)+' (shown now; nothing was created)</div>')});return}
     [].forEach.call(btns,function(b){b.disabled=false});tkMsg('<div class="tkerr">'+esc((x.j&&x.j.error)||('HTTP '+x.st))+'</div>')})
   .catch(function(e){[].forEach.call(btns,function(b){b.disabled=false});tkMsg('<div class="tkerr">Cannot reach the dashboard server ('+esc(e.message)+')</div>')})}
function tkProjects(){var j=TKM,p=document.getElementById('tkpj');if(!j||!p)return;
  var q=(document.getElementById('tkpq').value||'').toLowerCase(),cur=p.value||lsG('ds3Project')||String(j.default_project||'');
  p.innerHTML='<option value="">-- choose the project --</option>'+j.projects.filter(function(x){return !q||(x.name+' '+x.identifier).toLowerCase().indexOf(q)>=0}).map(function(x){return '<option value="'+esc(x.identifier||x.id)+'">'+esc(x.name)+'</option>'}).join('');
  for(var i=0;i<p.options.length;i++)if(cur&&(p.options[i].value===cur||p.options[i].text===cur))p.selectedIndex=i;
  tkMembers()}
function tkMembers(){var p=document.getElementById('tkpj'),s=document.getElementById('tkas');if(!p||!s)return;var pv=p.value;
  var head='<option value="">-- not assigned --</option>';if(!pv){s.innerHTML=head;return}
  TKM.mem=TKM.mem||{};
  var fill=function(j){var cur=lsG('ds3Assignee'+pv);s.innerHTML=head+(j.members||[]).map(function(m){return '<option value="'+m.id+'">'+esc(m.name+(m.group?' (group)':''))+'</option>'}).join('');
    for(var i=0;i<s.options.length;i++)if(cur&&s.options[i].value===cur)s.selectedIndex=i};
  if(TKM.mem[pv]){fill(TKM.mem[pv]);return}
  s.innerHTML='<option value="">loading ...</option>';
  fetch('/api/ip_release/members?project='+encodeURIComponent(pv),{headers:{'X-Requested-By':'dashboard'}}).then(function(r){return r.json()})
   .then(function(j){TKM.mem[pv]=j||{};fill(j||{})}).catch(function(){fill({})})}
function tkPl(){var p=document.getElementById('tkpj'),e=document.getElementById('tkpl');if(!p||!e)return;      /* the project name in the subject: your last one for this project, else the Redmine name */
  e.value=p.value?(lsG('ds3PL'+p.value)||(p.selectedIndex>0?p.options[p.selectedIndex].text:'')):e.value;tkSubjShow()}
function tkFormInit(tr,focus){var it=tkIt(tr),ta=document.getElementById('tkdesc');
  document.getElementById('tkip').value=lsG('ds3IP');document.getElementById('tkms').value=lsG('ds3MS');document.getElementById('tkti').value=it.title||'';
  ta.value='reading the content of the requirement ...';ta.disabled=true;
  if(focus==='link')document.getElementById('tkid').focus();
  var go=function(){var j=TKM,t=document.getElementById('tktr');if(!t)return;
    t.innerHTML='<option value="">-- choose the tracker --</option>'+j.trackers.map(function(x){return '<option value="'+x.id+'">'+esc(x.name)+'</option>'}).join('');
    var dt=lsG('ds3Tracker')||String(j.default_tracker||'');for(var k=0;k<t.options.length;k++)if(dt&&(t.options[k].value===dt||t.options[k].text===dt))t.selectedIndex=k;
    document.getElementById('tkmsl').innerHTML=(j.milestones||[]).map(function(m){return '<option value="'+esc(m)+'">'}).join('');
    tkProjects();tkPl();
    tkContent(it,function(c){if(TKR!==tr)return;ta.value=tkDesc(it,c);ta.disabled=false})};
  if(TKM){go();return}
  fetch('/api/ds3/meta',{headers:{'X-Requested-By':'dashboard'}}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j})})
   .then(function(j){TKM=j;go()}).catch(function(e){tkMsg('<div class="tkerr">The project / tracker lists could not be loaded ('+esc(e.message)+')</div>')})}
function tkLoad(tid){var e=document.getElementById('tkdet_'+tid);
  fetch('/api/issue/'+encodeURIComponent(tid),{headers:{'X-Requested-By':'dashboard'}}).then(function(r){return r.json().then(function(j){if(!r.ok)throw new Error(j.error||('HTTP '+r.status));return j})})
   .then(function(j){e=document.getElementById('tkdet_'+tid);if(!e)return;
     if(j.status){var si=tkSI(tid);if(si&&si.status!==j.status){si.status=j.status;var s=document.getElementById('tkst_'+tid);if(s)s.innerHTML=tkStatHtml1(tid)}}
     var h='<h4>Description</h4><div class="tkw tki">'+(j.desc_html||('<div style="white-space:pre-wrap">'+esc(j.desc||'(empty)')+'</div>'))+'</div>';
     var js=(j.journals||[]).slice().reverse();
     h+='<h4>Ticket history ('+js.length+')</h4>'+js.slice(0,40).map(function(x){return '<div class="tkj"><div class="meta"><b>'+esc(x.user)+'</b> &middot; '+esc(x.date)+'</div>'+
       ((x.changes||[]).length?'<div class="meta">'+x.changes.map(function(c){return esc(c.name)+': '+esc(c.old||'-')+' &rarr; '+esc(c.new||'-')}).join('<br>')+'</div>':'')+
       (x.notes?'<div class="tkw">'+(x.notes_html||('<div style="white-space:pre-wrap">'+esc(x.notes)+'</div>'))+'</div>':'')+'</div>'}).join('')+(js.length>40?'<div class="meta">'+(js.length-40)+' older entries: open the ticket in Redmine</div>':'');
     e.className='';e.innerHTML=h})
   .catch(function(x){if(e)e.innerHTML='<div class="tkerr">The ticket could not be read ('+esc(x.message)+')</div>'})}
var KC={Added:'ok',Updated:'warn',Moved:'plain',Removed:'bad'};
function tkHist(it,tks){      /* the change history of the item (like the history tables of the BOM page), newest first; with tickets: which ticket has the change */
  return '<h4>Change history ('+it.ch.length+')</h4><div class="tkhist"><table class="t"><thead><tr><th>Date</th><th>Change</th><th>What changed</th><th>Rev</th><th>Maturity</th><th>Who</th>'+(tks.length?'<th>In ticket</th>':'')+'</tr></thead><tbody>'+
    it.ch.map(function(c){var inT=tks.filter(function(l){return tkIn(c,l)});
      var ctB=c.ct==='editorial'?'<span class="bd bd-minor" title="Non-functional English/punctuation change (note added without reopening closed tickets)">Editorial</span>':c.ct==='formatting'?'<span class="bd bd-minor" title="HTML/formatting change only (note added without reopening closed tickets)">Formatting</span>':'';
      return '<tr><td>'+esc(c.d)+'</td><td><span class="bd bd-'+(KC[c.k]||'plain')+'">'+esc(c.k)+'</span></td><td>'+ctB+esc(c.what||'-')+'</td><td>'+esc(c.rev||'-')+'</td><td>'+esc(c.mat||'-')+'</td><td>'+esc(c.who||'-')+(c.when?'<div class="meta">'+esc(c.when)+'</div>':'')+'</td>'+
      (tks.length?'<td>'+(inT.length?inT.map(function(l){return '<span class="tkn">&#10003; #'+esc(l.tid)+'</span>'}).join(' '):'<span class="tkdot" title="in no ticket yet"></span>')+'</td>':'')+'</tr>'}).join('')+'</tbody></table></div>'}
function tkCard(it,l,pend){      /* one ticket of the item: ECR#, status, add the pending changes as a note, unlink, the ticket itself */
  var via=tkHasId(l,tkIds(it))?'':' &middot; reused: same '+(tkNorm(l.name)&&tkNorm(l.name)===tkNorm(it.name)?'name':'title')+' as item '+esc(l.name||l.id),t=esc(l.tid);
  return '<div class="tkc"><div><a href="'+esc(RMB+'/issues/'+l.tid)+'" target="_blank"><b>#'+t+'</b></a> <span class="bd bd-plain">'+esc(tkEcrOf(l)||'no ECR#')+'</span> <span id="tkst_'+t+'">'+tkStatHtml1(l.tid)+'</span> '+esc(l.subject||'')+
    (LIVE?' <button type="button" class="pri" data-act="edit" data-tid="'+t+'" title="Status, assignee, due date, fields, notes, attachments, watchers, checklist ... (the same panel as the other pages)">Edit</button>':'')+'</div>'+
    '<div class="meta">'+(l.src==='manual'?'linked by hand':'created by the dashboard')+' by '+esc(l.by||'?')+' on '+esc(l.at||'?')+via+'</div>'+
    (LIVE?'<div class="tka">'+(pend.length?'<details><summary>Add the '+pend.length+' change'+(pend.length>1?'s':'')+' in no ticket to #'+t+' as a note</summary><textarea class="tknote" data-tid="'+t+'" rows="6"></textarea><div style="margin-top:6px"><button type="button" class="pri" data-act="note" data-tid="'+t+'">Add the note to #'+t+'</button></div></details>':'')+
      '<button type="button" data-act="unlink" data-tid="'+t+'" title="The item loses the link to this ticket (the ticket itself is not changed)">Unlink</button></div>'+
      '<details class="tkdd" open><summary>Ticket content</summary><div id="tkdet_'+t+'" class="meta">loading ...</div></details>':'')+'</div>'}
function tkForm(more){return '<h4>'+(more?'Link one more ticket':'Link an existing ticket')+'</h4><div class="tka"><input id="tkid" placeholder="#12345" style="width:140px;font:inherit;padding:6px 8px;border:1px solid #e2e8f0;border-radius:8px"><button type="button" id="tklk">Link</button></div>'+
  '<details class="tknew"'+(more?'':' open')+'><summary>'+(more?'Create a ticket for another ECR#':'... or create a ticket')+'</summary><div class="tkf"><label>Project <input id="tkpq" placeholder="filter the projects ..."><select id="tkpj"></select></label><label>Tracker <select id="tktr"></select></label>'+
  '<label>Assignee <select id="tkas"><option value="">-- not assigned --</option></select></label>'+
  '<div class="tkg"><label>Project (in the subject) <input id="tkpl" placeholder="e.g. SHURA"></label><label>IP name <input id="tkip" placeholder="e.g. GPU"></label>'+
  '<label>Milestone <input id="tkms" list="tkmsl" placeholder="e.g. DF1"><datalist id="tkmsl"></datalist></label><label>ECR# <input id="tkecr" placeholder="ECR0001"></label></div>'+
  '<label>Title <input id="tkti"></label><label>Subject (made from the fields above) <input id="tksub" readonly></label>'+
  '<label>Description (Textile: the content of the 3DS requirement, then the Progress part; keep its headers and [tags]) <textarea id="tkdesc" rows="18"></textarea></label>'+
  '<div><button type="button" class="pri" id="tkgo">Create the ticket</button></div></div></details>'}
function tkOpen(tr,focus){if(!tr)return;TKR=tr;
  tkRows().forEach(function(r){r.classList.remove('tksel')});tr.classList.add('tksel');
  var it=tkIt(tr),tks=tkTks(it),b=document.getElementById('tkpb'),lk=document.getElementById('tkpl'),u=tkUrl(it);
  var info='<div class="tki"><b>'+esc(it.spec)+'</b><br>'+esc(it.type||'-')+' '+esc(it.sec)+' &middot; <b>'+esc(it.name)+'</b><br>'+esc(it.title)+
    '<div class="meta">Revision: <b>'+esc(it.rev||'-')+'</b> &middot; Maturity: <b>'+esc(it.mat||'-')+'</b></div>'+(u?'<a href="'+esc(u)+'" target="_blank">open the item in the full content</a>':'<span class="meta">removed from 3DS</span>')+'</div>';
  var srv='<div class="meta">Open this page from the dashboard server (redmine_dashboard_server.py) to see the tickets here and to create / link tickets.</div>';
  lk.style.display='none';
  if(it.ik!=='req'){
    document.getElementById('tkpt').textContent=(it.ik==='chap'?'Chapter ':'Comment ')+(it.sec||'')+' '+(it.title||'');
    b.innerHTML=info+'<div class="meta">Only a requirement needs a ticket (comments and chapters: n/a).</div>'+tkHist(it,[]);
  }else{
    var pend=tkPending(it,tks);
    document.getElementById('tkpt').textContent=tks.length?(it.name||it.title||'')+'  '+tks.map(function(l){return '#'+l.tid}).join(' '):'No ticket for this 3DS item yet';
    if(tks.length===1){lk.href=RMB+'/issues/'+tks[0].tid;lk.style.display=''}
    b.innerHTML=info+'<div id="tkmsg"></div>'+
      (tks.length?'<h4>Tickets ('+tks.length+')'+(pend.length?'':' &middot; <span class="tkn">&#10003; every change is in a ticket</span>')+'</h4>'+tks.map(function(l){return tkCard(it,l,pend)}).join(''):'')+
      tkHist(it,tks)+(LIVE?tkForm(tks.length>0):srv);
    if(LIVE){[].forEach.call(b.querySelectorAll('textarea.tknote'),function(ta){ta.value=tkNote(it,pend)});tks.forEach(function(l){tkLoad(l.tid)});tkFormInit(tr,focus)}
  }
  var p=document.getElementById('tkp');p.classList.add('open');p.setAttribute('aria-hidden','false');b.scrollTop=0}
function tkClose(){var p=document.getElementById('tkp');p.classList.remove('open');p.setAttribute('aria-hidden','true');tkRows().forEach(function(r){r.classList.remove('tksel')});TKR=null}
function tkDP(){var p=document.getElementById('detailPanel');return !!(p&&p.classList.contains('open'))}
function tkEdit(tid){      /* the edit panel of the other pages (templates/partials/ticket_panel.html) */
  if(typeof openDetail!=='function'||typeof ticketStory==='undefined'){alert('The edit panel is not in this page (templates/partials/ticket_panel.html was not found when the page was made): use Open in Redmine.');return}
  var k=String(tid),i=tkSI(k)||{},s=ticketStory[k];
  if(!s){s=ticketStory[k]={cf:{},cfn:{}}}      /* a ticket linked after the page was made */
  ['subject','status_id','priority_id','assignee_id','due'].forEach(function(f){if(i[f]!==undefined&&i[f]!==null)s[f]=i[f]});
  if(i.cf)s.cf=i.cf;if(i.cfn)s.cfn=i.cfn;if(!s.subject){var l=tkTks(tkIt(TKR)).filter(function(x){return String(x.tid)===k})[0];s.subject=(l&&l.subject)||''}
  s.loaded=false;openDetail(k)}
function tkInit(){
  [].forEach.call(document.querySelectorAll('#chg thead tr:first-child th'),function(h,k){var t=h.textContent.trim();if(t==='Ticket')TKC=k;else if(t==='ECR#')ECC=k;else if(t==='Status')STC=k});
  jQuery('#chg tbody').on('click','tr',function(e){if(jQuery(e.target).closest('a,button,input,select,textarea').length||!this.dataset||this.dataset.ik===undefined)return;tkOpen(this,jQuery(e.target).closest('.tkadd').length?'link':'')});
  document.getElementById('tkpx').onclick=tkClose;
  jQuery.fn.dataTable.ext.search.push(function(st,d,ix){if(!TKF||!st.nTable||st.nTable.id!=='chg')return true;var tr=st.aoData[ix]&&st.aoData[ix].nTr;return !!tr&&tkCats(tkIt(tr)).indexOf(TKF)>=0});
  var fc=document.getElementById('fclr'),fc0=fc.onclick;fc.onclick=function(ev){TKF='';tkFl();if(fc0)fc0.call(this,ev)};
  document.addEventListener('click',function(e){if(e.target&&e.target.id==='tkfx'){e.preventDefault();TKF='';tkFl();DT.draw()}});tkFl();
  document.addEventListener('keydown',function(e){if(e.key==='Escape'&&TKR&&!tkDP())tkClose()});      /* Esc closes the shared edit panel first (it is above), then this one */
  var dp=document.getElementById('detailPanel');
  if(dp&&window.MutationObserver)new MutationObserver(function(){var o=dp.classList.contains('open');if(dp._o&&!o)tkReload(function(){if(TKR)tkOpen(TKR)});dp._o=o})      /* edited: read the status / due date again */
    .observe(dp,{attributes:true,attributeFilter:['class']});
  var pb=document.getElementById('tkpb');
  pb.addEventListener('input',function(e){var i=e.target.id;if(i==='tkpq'){tkProjects();tkPl()}else if(/^tk(pl|ip|ms|ecr|ti)$/.test(i))tkSubjShow()});
  pb.addEventListener('change',function(e){var t=e.target;if(t.id==='tkpj'){lsS('ds3Project',t.value);tkMembers();tkPl()}else if(t.id==='tktr')lsS('ds3Tracker',t.value);else if(t.id==='tkas'){var p=document.getElementById('tkpj');if(p&&p.value)lsS('ds3Assignee'+p.value,t.value)}});
  pb.addEventListener('keydown',function(e){if(e.target.id==='tkid'&&e.key==='Enter'){e.preventDefault();document.getElementById('tklk').click()}});
  pb.addEventListener('click',function(e){var t=e.target.closest('button');if(!t||!TKR)return;var it=tkIt(TKR),tks=tkTks(it),act=t.getAttribute('data-act'),tid=t.getAttribute('data-tid');
    if(t.id==='tklk'){var v=(document.getElementById('tkid').value||'').replace(/[^0-9]/g,'');if(!v){tkMsg('<div class="tkerr">Type the ticket number, e.g. #12345</div>');return}
      tkPost({action:'link',tid:v},function(j){return 'Linked to #'+esc(j.link.tid)+' '+esc(j.link.subject||'')})}
    else if(t.id==='tkgo'){var p=document.getElementById('tkpj'),tr=document.getElementById('tktr'),ds=document.getElementById('tkdesc');
      if(!p.value||!tr.value){tkMsg('<div class="tkerr">Choose the project and the tracker.</div>');return}
      var need=[['tkpl','the project of the subject'],['tkip','the IP name'],['tkms','the milestone'],['tkecr','the ECR#'],['tkti','the title']].filter(function(x){return !tkV(x[0])}).map(function(x){return x[1]});
      if(need.length){tkMsg('<div class="tkerr">Fill '+esc(need.join(', '))+'.</div>');return}
      var ecr=tkEcr(tkV('tkecr')),dup=tks.filter(function(l){return tkEcrOf(l)===ecr});
      if(dup.length){tkMsg('<div class="tkerr">This item has a ticket for '+esc(ecr)+' already: #'+esc(dup[0].tid)+'</div>');return}
      if(ds.disabled){tkMsg('<div class="tkerr">The content of the requirement is still being read: wait a moment.</div>');return}
      var miss=tkMissing(ds.value);if(miss.length){tkMsg('<div class="tkerr">The description lacks the mandatory part: '+esc(miss.join(', '))+'</div>');return}
      var desc=ds.value,ipv=tkV('tkip'),msv=tkV('tkms'),plv=tkV('tkpl'),pv=p.value;
      tkPost({action:'create',project:p.value,tracker_id:+tr.value,assigned_to_id:document.getElementById('tkas').value,subject:tkSubj().slice(0,255),description:desc,ecr:ecr,
        keys:tkPending(it,tks).map(function(c){return c.key})},function(j){
          var m=tkTags();desc.split(/\\r?\\n/).forEach(function(l){var x=/^\\s*\\[([A-Za-z0-9_]+)\\]\\s*:\\s*(.*)$/.exec(l);if(x&&x[1]!=='Map2TS_number')m[x[1]]=x[2].trim()});      /* offered next time */
          lsS('ds3Tags',JSON.stringify(m));lsS('ds3IP',ipv);lsS('ds3MS',msv);lsS('ds3PL'+pv,plv);
          return 'Created <a href="'+esc(j.url)+'" target="_blank">#'+esc(j.link.tid)+'</a> for '+esc(ecr)})}
    else if(act==='edit')tkEdit(tid);
    else if(act==='note'){var ta=pb.querySelector('textarea.tknote[data-tid="'+tid+'"]'),n=ta?ta.value:'';if(!n.trim()){tkMsg('<div class="tkerr">The note is empty.</div>');return}
      tkPost({action:'note',tid:tid,notes:n,keys:tkPending(it,tks).map(function(c){return c.key})},function(j){return 'The changes were added to #'+esc(j.link.tid)})}
    else if(act==='unlink'){if(!confirm('Remove the link between this 3DS item and ticket #'+tid+'? The ticket itself is not changed.'))return;
      tkPost({action:'unlink',tid:tid},function(j){return 'Ticket #'+esc(j.removed)+' is no longer linked to this item'})}});
  tkReload();
}
/* ---- charts in the look of the main dashboard (navy hero, rounded cards, navy / blue / teal palette); changes AND tickets in the same charts (two bars per week /
   per specification: left = the changes by kind, right = the tickets by state). Built from ITEMS / TK / ST, so they follow the live statuses of the server. ---- */
var KCOL=[['Added','#16256b'],['Updated','#2f6fdc'],['Moved','#26b5cf'],['Removed','#8b5cf6']];
var TKCAT=[['Open','#7cc4f5'],['Overdue','#ef5b6b'],['Closed','#22b07d'],['Ended','#94a3b8'],['Status unknown','#cbd5e1'],['No ticket','#f5a524']],TKF='',TKON=false,RTS=[];
function tkCat1(tid){var i=tkSI(tid);return !i?'Status unknown':i.overdue?'Overdue':i.state==='closed'?'Closed':i.state==='ended'?'Ended':'Open'}
function tkCats(it){if(it.ik!=='req')return [];var tks=tkTks(it);      /* chapters: none; a removed requirement without ticket needs none */
  if(!tks.length)return (it.ch.length&&it.ch[0].k==='Removed')?[]:['No ticket'];
  return tks.map(function(l){return tkCat1(l.tid)})}
function amRoot(id){var r=am5.Root.new(id);if(r._logo)r._logo.dispose();var t=am5.Theme.new(r);
  t.rule('Label').setAll({fill:am5.color(0x6b7794),fontSize:11});t.rule('Grid').setAll({stroke:am5.color(0xdbe3f1),strokeOpacity:1});
  r.setThemes([am5themes_Animated.new(r),t]);RTS.push(r);return r}
function noCh(id,t){var e=document.getElementById(id);if(e)e.innerHTML='<div class="nochart">'+esc(t)+'</div>'}
/* two bars per category: g1 = the changes stacked by kind, g2 = the tickets stacked by state; g = [[field, name, colour], ...] */
function dual(id,data,cat,g1,g2,rot,click){
  var r=amRoot(id),ch=r.container.children.push(am5xy.XYChart.new(r,{layout:r.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none',paddingLeft:0}));
  var xr=am5xy.AxisRendererX.new(r,{minGridDistance:18,cellStartLocation:0.14,cellEndLocation:0.86});
  var xa=ch.xAxes.push(am5xy.CategoryAxis.new(r,{categoryField:cat,renderer:xr}));xr.grid.template.set('visible',false);
  if(rot)xr.labels.template.setAll({rotation:rot,centerY:am5.p50,centerX:am5.p100});
  var ya=ch.yAxes.push(am5xy.ValueAxis.new(r,{renderer:am5xy.AxisRendererY.new(r,{}),min:0,maxPrecision:0}));xa.data.setAll(data);
  [g1,g2].forEach(function(g,gi){g.forEach(function(k,j){
    var s=ch.series.push(am5xy.ColumnSeries.new(r,{name:(gi?'Tickets: ':'Changes: ')+k[1],xAxis:xa,yAxis:ya,valueYField:k[0],categoryXField:cat,stacked:j>0,fill:am5.color(k[2]),stroke:am5.color(k[2])}));
    s.columns.template.setAll({tooltipText:'{name} - {categoryX}: {valueY}',width:am5.percent(92),strokeOpacity:0,cornerRadiusTL:j===g.length-1?6:0,cornerRadiusTR:j===g.length-1?6:0});
    if(click){s.columns.template.set('cursorOverStyle','pointer');s.columns.template.events.on('click',function(e){click(gi,k,e.target.dataItem.dataContext)})}
    s.data.setAll(data)})});
  var lg=ch.children.push(am5.Legend.new(r,{centerX:am5.p50,x:am5.p50,marginTop:8}));lg.markers.template.setAll({width:11,height:11});
  lg.markerRectangles.template.setAll({cornerRadiusTL:6,cornerRadiusTR:6,cornerRadiusBL:6,cornerRadiusBR:6});lg.labels.template.setAll({fontSize:11,fontWeight:'600',fill:am5.color(0x2c3860)});
  lg.data.setAll(ch.series.values);return ch}
/* donut in the look of "Tickets by status" of the main page: rows = [[name, value, colour]] */
function donut(id,rows,center,sub,click){rows=rows.filter(function(x){return x[1]});if(!rows.length){noCh(id,'Nothing to show yet.');return}
  var r=amRoot(id),pie=r.container.children.push(am5percent.PieChart.new(r,{innerRadius:am5.percent(64),layout:r.horizontalLayout}));
  var ps=pie.series.push(am5percent.PieSeries.new(r,{valueField:'v',categoryField:'c',fillField:'f',alignLabels:false}));
  ps.slices.template.setAll({strokeWidth:3,stroke:am5.color(0xf6f8fd),cornerRadius:4,tooltipText:'{category}: {value} ({valuePercentTotal.formatNumber("0")}%)'});
  ps.labels.template.set('forceHidden',true);ps.ticks.template.set('forceHidden',true);
  if(click){ps.slices.template.set('cursorOverStyle','pointer');ps.slices.template.events.on('click',function(e){click(e.target.dataItem.dataContext.c)})}
  ps.data.setAll(rows.map(function(x){return {c:x[0],v:x[1],f:am5.color(x[2])}}));
  pie.seriesContainer.children.push(am5.Label.new(r,{text:String(center),fontSize:26,fontWeight:'800',fill:am5.color(0x101a3d),centerX:am5.p50,centerY:am5.p50,dy:-8}));
  pie.seriesContainer.children.push(am5.Label.new(r,{text:sub,fontSize:11,fill:am5.color(0x7b88a6),centerX:am5.p50,centerY:am5.p50,dy:16}));
  var lg=pie.children.push(am5.Legend.new(r,{centerY:am5.p50,y:am5.p50,layout:r.verticalLayout,marginLeft:10}));lg.markers.template.setAll({width:11,height:11});
  lg.markerRectangles.template.setAll({cornerRadiusTL:6,cornerRadiusTR:6,cornerRadiusBL:6,cornerRadiusBR:6});
  lg.labels.template.setAll({fontSize:12,fontWeight:'600',fill:am5.color(0x2c3860)});lg.valueLabels.template.setAll({fontSize:12,fill:am5.color(0x6b7794)});lg.data.setAll(ps.dataItems)}
/* horizontal stacked bars, one per category (specification): g = [[field, name, colour], ...]; the height follows the number of bars */
function hbar(id,data,cat,g,click){var el=document.getElementById(id);if(el)el.style.height=Math.max(220,data.length*44+90)+'px';
  var r=amRoot(id),ch=r.container.children.push(am5xy.XYChart.new(r,{layout:r.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none',paddingLeft:0}));
  var yr=am5xy.AxisRendererY.new(r,{inversed:true,minGridDistance:18,cellStartLocation:0.15,cellEndLocation:0.85});
  var ya=ch.yAxes.push(am5xy.CategoryAxis.new(r,{categoryField:cat,renderer:yr}));yr.grid.template.set('visible',false);ya.data.setAll(data);
  var xa=ch.xAxes.push(am5xy.ValueAxis.new(r,{renderer:am5xy.AxisRendererX.new(r,{}),min:0,maxPrecision:0}));
  g.forEach(function(k){var s=ch.series.push(am5xy.ColumnSeries.new(r,{name:k[1],xAxis:xa,yAxis:ya,valueXField:k[0],categoryYField:cat,stacked:true,fill:am5.color(k[2]),stroke:am5.color(k[2])}));
    s.columns.template.setAll({tooltipText:'{name} - {categoryY}: {valueX}',height:am5.percent(100),strokeOpacity:0});
    if(click){s.columns.template.set('cursorOverStyle','pointer');s.columns.template.events.on('click',function(e){click(1,k,e.target.dataItem.dataContext)})}
    s.data.setAll(data)});
  var lg=ch.children.push(am5.Legend.new(r,{centerX:am5.p50,x:am5.p50,marginTop:8}));lg.markers.template.setAll({width:11,height:11});
  lg.labels.template.setAll({fontSize:11,fontWeight:'600',fill:am5.color(0x2c3860)});lg.data.setAll(ch.series.values);return ch}
function wkOf(d){d=String(d||'').slice(0,10);if(!d)return -1;for(var i=CH.wks.length-1;i>=0;i--)if(d>=CH.wks[i][0])return i;return -1}
function chData(only){      /* every number of the charts, from the items / their changes / their tickets; only = [specifications] (the Specification filter) or null = all */
  var TY={req:0,cmt:0,chap:0,same:0},W=CH.wks.map(function(w){return {w:w[1]}}),S={},K={},T={},seen={},req=0,withTk=0,done=0,pend=0,od={},nCh=0;
  var its=only?ITEMS.filter(function(it){return only.indexOf(it.spec)>=0}):ITEMS;
  its.forEach(function(it){var sp=S[it.spec]||(S[it.spec]={h:it.spec,req:0,tk:0}),tks=tkTks(it),cats=tkCats(it);if(!(it.ch.length&&it.ch[0].k==='Removed')){TY[it.ik]=(TY[it.ik]||0)+1;if(!it.ch.length)TY.same++}
    it.ch.forEach(function(c){nCh++;K[c.k]=(K[c.k]||0)+1;sp['c_'+c.k]=(sp['c_'+c.k]||0)+1;var w=wkOf(c.d);if(w>=0)W[w]['c_'+c.k]=(W[w]['c_'+c.k]||0)+1});
    cats.forEach(function(c){sp['t_'+c]=(sp['t_'+c]||0)+1;T[c]=(T[c]||0)+1});
    if(it.ik==='req'){if(tks.length||!(it.ch.length&&it.ch[0].k==='Removed')){req++;sp.req++;if(tks.length){withTk++;sp.tk++;if(tks.every(function(l){var c=tkCat1(l.tid);return c==='Closed'||c==='Ended'})){done++;sp.dn=(sp.dn||0)+1}}}pend+=tkPending(it,tks).length}
    tks.forEach(function(l){var k=String(l.tid);if(tkCat1(k)==='Overdue')od[k]=1;var d=String(l.at||'').slice(0,10);if(d&&(!seen[k]||d<seen[k]))seen[k]=d})});
  Object.keys(seen).forEach(function(k){var w=wkOf(seen[k]);if(w>=0){var c='t_'+tkCat1(k);W[w][c]=(W[w][c]||0)+1}});      /* a ticket counts in the week it was linked / created, in its state now */
  var specs=Object.keys(S).sort().map(function(k){return S[k]});
  [W,specs].forEach(function(a){a.forEach(function(h){KCOL.forEach(function(c){h['c_'+c[0]]=h['c_'+c[0]]||0});TKCAT.forEach(function(c){h['t_'+c[0]]=h['t_'+c[0]]||0})})});
  return {TY:TY,W:W,S:specs,K:K,T:T,req:req,withTk:withTk,done:done,pend:pend,od:Object.keys(od).length,nCh:nCh,nIt:its.length,nChap:its.filter(function(it){return it.ik==='chap'}).length}}
function used(rows,pfx,cats){return cats.filter(function(c){return rows.some(function(h){return h[pfx+c[0]]})}).map(function(c){return [pfx+c[0],c[0],c[1]]})}
function selSpecs(){return HS>=0&&SEL[HS]?Object.keys(SEL[HS].v).sort():[]}      /* the specifications of the Specification filter ([] = all) */
function heroTrend(d,sel){      /* like the hero of the main page: a trend line of "% with a ticket" (one point per run day, ds3_history.json) and the points vs one week ago */
  var p=d.req?Math.round(100*d.withTk/d.req):0,today=new Date().toISOString().slice(0,10);
  var pts=(HIST||[]).map(function(h){var r=0,t=0,n=0;Object.keys(h.s||{}).forEach(function(s){if(sel.length&&sel.indexOf(s)<0)return;r+=h.s[s][0];t+=h.s[s][1];n++});return {d:h.d,p:r?Math.round(100*t/r):0,ok:n>0}}).filter(function(x){return x.ok});
  if(pts.length&&pts[pts.length-1].d===today)pts[pts.length-1].p=p;else pts.push({d:today,p:p});      /* today = the live numbers */
  var lim=new Date(Date.now()-6.5*864e5).toISOString().slice(0,10),old=null;
  for(var i=pts.length-1;i>=0;i--)if(pts[i].d<=lim){old=pts[i];break}
  var dl=document.getElementById('h3Delta');
  if(dl){if(old){var x=p-old.p;dl.innerHTML='<span style="color:'+(x>=0?'#7fe0b6':'#ff9aa6')+'">'+(x>=0?'&#9650; +':'&#9660; ')+x+' pts</span> vs '+esc(old.d.slice(5))}else dl.textContent='trend from the next runs'}
  var sp=document.getElementById('h3Spark');if(!sp)return;
  var q=pts.slice(-30);if(q.length<2){sp.style.display='none';return}
  var lo=Math.min.apply(null,q.map(function(z){return z.p})),hi=Math.max.apply(null,q.map(function(z){return z.p}));if(hi===lo){hi=lo+1;lo=lo-1}
  var xy=q.map(function(z,k){return [Math.round(4+292*k/(q.length-1)),Math.round(40-34*(z.p-lo)/(hi-lo))]}),L=xy[xy.length-1];
  sp.innerHTML='<polyline fill="none" stroke="#7cc4f5" stroke-width="2.5" stroke-linejoin="round" points="'+xy.map(function(a){return a.join(',')}).join(' ')+'"/>'+
    '<circle cx="'+L[0]+'" cy="'+L[1]+'" r="5" fill="#7cc4f5"><title>'+esc(q[q.length-1].d)+': '+q[q.length-1].p+'% with a ticket</title></circle>';
  sp.style.display=''}
function heroHtml(d,sel){var p=d.req?Math.round(100*(d.withTk+d.done)/(2*d.req)):0,R=34,C=2*Math.PI*R;sel=sel||[];
  document.getElementById('h3Lbl').textContent='Requirements'+(sel.length?' - '+(sel.length===1?sel[0]:sel.length+' specifications'):'');
  document.getElementById('h3Req').textContent=d.req.toLocaleString('en-US');
  document.getElementById('h3Sub').textContent='requirements, in '+d.S.length+' specification'+(d.S.length===1?'':'s')+' ('+d.nCh+' changes of '+d.nIt+' items'+(d.nChap?'; '+d.nChap+' chapter'+(d.nChap===1?'':'s')+': no ticket needed':'')+')';
  heroTrend(d,sel);
  var gc=p>=80?'#34d399':p>=50?'#fbbf24':'#f87171';      /* green / amber / red, bright enough on the navy card */
  document.getElementById('h3Pct').innerHTML='<span style="color:'+gc+'">'+p+'%</span>';
  document.getElementById('h3Gauge').innerHTML='<circle cx="43" cy="43" r="'+R+'" fill="none" stroke="rgba(255,255,255,.18)" stroke-width="9"/><circle cx="43" cy="43" r="'+R+'" fill="none" stroke="'+gc+'" stroke-width="9" stroke-linecap="round" stroke-dasharray="'+(C*p/100)+' '+C+'" transform="rotate(-90 43 43)"/>';
  document.getElementById('h3Tk').textContent=d.withTk+' of '+d.req+' with a ticket, '+d.done+' closed';
  var pe=document.getElementById('h3Pend');pe.textContent=d.pend+' change'+(d.pend===1?'':'s')+' not noted in a ticket';
  pe.title='changes of requirements (with or without a ticket) that were not added to a ticket as a note yet = the orange dots of the table';
  document.getElementById('h3Od').textContent=d.od+' overdue'}
function specList(d){var gc=['#3d7bea','#26b5cf','#8b5cf6','#f59e0b','#22b07d','#ef5b6b'],e=document.getElementById('spList');if(!e)return;
  var tc=0,tt=0;e.innerHTML=d.S.length?d.S.map(function(s,i){tc+=s.tk+(s.dn||0);tt+=2*s.req;var p=s.req?Math.round(100*(s.tk+(s.dn||0))/(2*s.req)):0;
    return '<div class="ov-goal" data-h="'+esc(s.h)+'" style="cursor:pointer" title="Click: show this specification in the table"><div class="ic" style="background:'+gc[i%gc.length]+'">'+esc(String(s.h).charAt(0))+'</div><div class="nm">'+esc(s.h)+'<span>'+s.tk+' ticket, '+(s.dn||0)+' closed of '+s.req+'</span></div><div class="pc">'+p+'%</div><div class="track"><i style="width:'+p+'%"></i></div></div>'}).join('')
    :'<div style="color:#6b7794;font-size:.85rem">No specification yet.</div>';
  document.getElementById('spSum').textContent=tt?Math.round(100*tc/tt)+'% overall':''}
function fSpec(h){if(HS<0)return;SEL[HS]={v:{},n:0};if(h)SEL[HS].v[h]=1;msApply(HS)}
function tkFl(){var l=document.getElementById('tkfl');if(l)l.innerHTML=TKF?'ticket filter: <b>'+esc(TKF)+'</b> <a href="#" id="tkfx">&times; clear</a>':''}
function tkFilt(h,c){TKF=c||'';tkFl();if(HS>=0&&h!==null)fSpec(h);else DT.draw();
  window.scrollTo({top:document.getElementById('chg').getBoundingClientRect().top+window.pageYOffset-60,behavior:'smooth'})}
function chClick(gi,k,row){var h=row.h!==undefined?row.h:null;      /* per specification: also that specification; per week: the kind / state only */
  if(gi)tkFilt(h,k[1]);else{TKF='';tkFl();if(h!==null)fSpec(h);setKind(k[1])}}
function tkChart(){if(!window.am5||!window.am5percent||!window.am5xy)return;TKON=true;
  RTS.forEach(function(r){r.dispose()});RTS=[];
  var sel=selSpecs(),dAll=chData(null),d=sel.length?chData(sel):dAll;TKSEL=sel.join('|');      /* hero / week / donuts = the filtered specifications; per specification = all */
  heroHtml(d,sel);specList(d);
  var g1=used(d.W,'c_',KCOL),g2=used(d.W,'t_',TKCAT.filter(function(c){return c[0]!=='No ticket'}));
  if(g1.length||g2.length)dual('wk',d.W,'w',g1,g2,0,chClick);else noCh('wk','No change and no ticket in the last 12 weeks.');
  donut('pie',KCOL.map(function(c){return [c[0],d.K[c[0]]||0,c[1]]}),d.nCh,'changes',function(c){TKF='';tkFl();setKind(c)});
  donut('ty',[['Requirements',d.TY.req,'#2f6fdc'],['Comments',d.TY.cmt,'#26b5cf'],['Chapters',d.TY.chap,'#8b5cf6']],d.nIt,'items',null);
  donut('tkd',TKCAT.map(function(c){return [c[0],d.T[c[0]]||0,c[1]]}),d.req,'requirements',function(c){tkFilt(null,c)});}
var TKSEL=null;
function initCharts(){
  if(!window.am5||!window.am5percent||!window.am5xy){['pie','wk','sp','tkd','ty'].forEach(function(p){noCh(p,'amCharts could not be loaded (the page needs access to cdn.amcharts.com). The table still works.')});return}
  tkChart();
  if(DT)DT.on('draw',function(){if(TKON&&selSpecs().join('|')!==TKSEL){TKSEL=selSpecs().join('|');setTimeout(tkChart,0)}});      /* the Specification filter changed (Summary link, filter, Clear all filters): redraw for it */
  var sl=document.getElementById('spList');if(sl)sl.addEventListener('click',function(e){var g=e.target.closest('.ov-goal');if(!g)return;TKF='';tkFl();fSpec(g.getAttribute('data-h'));
    window.scrollTo({top:document.getElementById('chg').getBoundingClientRect().top+window.pageYOffset-60,behavior:'smooth'})});
}
if(window.jQuery&&jQuery.fn&&jQuery.fn.dataTable)initTable();
if(window.am5&&am5.ready)am5.ready(initCharts);else window.addEventListener('load',initCharts);
""".replace('__CH__', json.dumps(CH).replace('</', '<\\/')).replace('__FC__', json.dumps({v[0]: v[1] for v in specs.values() if v[1]}).replace('</', '<\\/')) \
      .replace('__SPT__', json.dumps({h: [t, f'{base_redmine_url.rstrip("/")}/issues/{t}'] for h, t in DS3_SPEC_TK.items()}, ensure_ascii=False).replace('</', '<\\/')) \
      .replace('__TK__', json.dumps(tk_links, ensure_ascii=False).replace('</', '<\\/')).replace('__RMB__', json.dumps(base_redmine_url.rstrip('/'))) \
      .replace('__ST__', json.dumps(st_of, ensure_ascii=False).replace('</', '<\\/')) \
      .replace('__HIST__', json.dumps(hist_js, ensure_ascii=False).replace('</', '<\\/')) \
      .replace('__ITEMS__', json.dumps(ITEMS, ensure_ascii=False).replace('</', '<\\/'))      # last: the 3DS texts in it are not searched for the other place holders
    page = ('<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>3DS changes - ' + html_escape(', '.join(v[0] for v in specs.values())) + '</title>'
            '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
            '<link rel="stylesheet" href="https://cdn.datatables.net/1.11.5/css/jquery.dataTables.min.css">'
            '<link rel="stylesheet" href="https://cdn.datatables.net/buttons/2.2.2/css/buttons.dataTables.min.css">'
            '<script src="https://code.jquery.com/jquery-3.5.1.min.js"></script><script src="https://cdn.datatables.net/1.11.5/js/jquery.dataTables.min.js"></script>'
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js"></script>'
            '<script src="https://cdn.datatables.net/buttons/2.2.2/js/dataTables.buttons.min.js"></script><script src="https://cdn.datatables.net/buttons/2.2.2/js/buttons.html5.min.js"></script>'
            '<script src="https://cdn.datatables.net/buttons/2.2.2/js/buttons.print.min.js"></script>'
            '<script src="https://cdn.amcharts.com/lib/5/index.js"></script><script src="https://cdn.amcharts.com/lib/5/xy.js"></script>'
            '<script src="https://cdn.amcharts.com/lib/5/percent.js"></script><script src="https://cdn.amcharts.com/lib/5/themes/Animated.js"></script>'
            '<style>' + css + '</style></head><body><div class="wrap"><div class="top-nav"><a id="backButton" href="../Summary.html">&larr; Back to dashboard</a>'
            '<span><input id="f" placeholder="Search all columns (title, name, who, what ...)" style="padding:9px 14px;width:340px;border:1.5px solid #e2e8f0;border-radius:10px"> '
            '<button type="button" id="fclr">Clear all filters</button></span></div>'
            '<div class="header-card"><h1>3DS requirement changes - ' + html_escape(', '.join(v[0] for v in specs.values())) + '</h1><div class="meta">Generated ' + datetime.now().strftime('%Y-%m-%d %H:%M') + ' by ' + html_escape(username) +
            ' &mdash; what was added, removed, updated or moved in the requirement specifications, found by comparing each run with the previous one (the date is the day the change was found; '
            'Revision / Maturity / Who come from the 3DS answer when it gives them). ONE row per 3DS item of the specifications (its last change; UNCHANGED = no change recorded since the first run); click a row for its full change history and its Redmine tickets '
            '(one ticket per ECR#: create / link one more, add the changes as a note). An item whose id changed but whose name or title stayed keeps its history and tickets; '
            'an orange dot = a change that is in no ticket yet. Only a requirement needs a ticket (comments and chapters: n/a). A FUNCTIONAL content change of a requirement adds a note to its open and closed tickets and reopens closed ones (to Feedback or the first allowed status in --3ds_reopen_status; ended tickets are not touched). Minor/editorial (English/punctuation) and formatting-only changes add a note without changing status. '
            'Status: blue = open (red = open and past its due date: overdue), green = closed, grey = ended (Aborted / Stopped / Suspended: never overdue, never reopened); '
            'the Edit button of a ticket opens the same edit panel as the other pages.</div><div id="fc" class="meta" style="margin-top:8px"></div>' + cards + '</div>'
            # charts in the layout of the overview of the main page (Summary.html: theme.css .ov-*): navy hero + rounded cards, changes and tickets side by side
            '<section class="ov"><div class="ov-grid">'
            '<div class="ov-hero"><div><div class="lbl" id="h3Lbl">Requirements</div><div class="big" id="h3Req">-</div><div class="lbl" id="h3Sub"></div></div>'
            '<div class="mid"><svg id="h3Gauge" width="86" height="86" viewBox="0 0 86 86"></svg><div><div class="n" id="h3Pct">-</div><div class="s">progress (ticket + closed)</div>'
            '<div class="s" id="h3Delta" style="margin-top:6px;font-weight:600"></div></div></div>'
            '<svg id="h3Spark" width="100%" height="46" viewBox="0 0 300 46" preserveAspectRatio="none" style="display:none"></svg>'
            '<div class="foot"><span><b id="h3Tk"></b></span><span><span id="h3Pend" style="color:#ffd48a"></span> &nbsp; <span class="neg" id="h3Od"></span></span></div></div>'
            '<div class="ov-card w8"><h3>Changes and tickets per week <small>last 12 weeks &middot; left bar = changes by kind, right bar = tickets linked / created that week, by their state now</small></h3><div id="wk" style="height:270px"></div></div>'
            '<div class="ov-card"><h3>Kind of change <small>click = filter</small></h3><div id="pie" style="height:220px"></div></div>'
            '<div class="ov-card"><h3>Tickets by state <small><span id="tkfl"></span> click = filter</small></h3><div id="tkd" style="height:220px"></div></div>'
            '<div class="ov-card"><h3>Items by type <small>requirements, comments, chapters</small></h3><div id="ty" style="height:220px"></div></div>'
            '</div></section>'
            '<div class="table-card"><table id="chg" class="t"><thead><tr>' + ''.join('<th>%s</th>' % html_escape(h) for h in heads) + '</tr></thead><tbody>' + body + '</tbody></table></div></div>'
            '<div id="msg"><input class="mss" placeholder="Search values..."><div class="msa"><a href="#" class="msall">Select all</a><a href="#" class="msnone">Clear</a></div><div class="msl"></div><div class="msfoot" style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px"><button type="button" class="mscn" style="border:1px solid #cbd5e1;background:#fff;border-radius:8px;padding:4px 12px;font-weight:700;cursor:pointer">Cancel</button><button type="button" class="msok" style="border:1px solid #2563eb;background:#2563eb;color:#fff;border-radius:8px;padding:4px 14px;font-weight:700;cursor:pointer">OK</button></div></div>'
            '<div id="tkp" aria-hidden="true"><div id="tkph"><h3 id="tkpt"></h3><a id="tkpl" href="#" target="_blank">Open in Redmine &#8599;</a><button type="button" id="tkpx" title="Close (Esc)">&times;</button></div><div id="tkpb"></div></div>'
            '<script>' + js + '</script>' + ds3_panel(st_of) + '</body></html>')
    os.makedirs(STAGE, exist_ok=True)
    page = with_theme(page)
    PG = DS3_PAGE_OF.get(next(iter(specs), None), DS3_PAGE)
    with open(os.path.join(STAGE, PG + '.tmp'), 'w', encoding='utf-8') as fh:
        fh.write(page)
    os.replace(os.path.join(STAGE, PG + '.tmp'), os.path.join(STAGE, PG))
    print(f'### {outdir}/{PG} written ({len(entries)} changes) ###')

DS3_HREF = {}      # Summary entry -> the link of its counters (the 3DS page filtered to the specification)
DS3_AVG = {}       # 3DS sheet -> {'pct', 'n'}: the progress of the group = the average of the progress of its sub-groups (Name)

def _ds3_pill(n, kind='info', href='', tip='', text=None):
    """A counter of the 3DS lines of the Summary, in the look of the Open / Close / OverDueDate pills of the other groups: rounded pill, grey when zero."""
    sty = {'info': 'background:#e8ecfa;color:#16256b;border:1px solid #b8c3ec', 'blue': 'background:#dbeafe;color:#1d4ed8;border:1px solid #bfdbfe',
           'warn': 'background:#fef3c7;color:#92400e;border:1px solid #fde68a', 'rej': 'background:#fff1f2;color:#9f1239;border:1px dashed #fb7185'}[kind]
    tag = 'a' if href else 'span'
    return '<%s class="badge-pill-counter%s"%s%s%s>%s</%s>' % (tag, '' if n else ' badge-zero', ' href="%s"' % href if href else '', ' style="%s;white-space:nowrap"' % sty if n else '',
                                                                 ' title="%s"' % html_escape(tip, quote=True) if tip else '', text if text is not None else n, tag)

def ds3_fill_summary(sheet):
    """Summary line of every 3DS specification: progress (requirements / comments whose tickets are all closed), Open / Close / OverDueDate = its tickets, items, requirements,
    chapters, changes and the ticket status, like the lines of an IP release group. The numbers come from ds3_write_changes_page (DS3_SPEC_STATS)."""
    from urllib.parse import quote as _q
    zero = {'items': 0, 'req': 0, 'cmt': 0, 'chap': 0, 'chg_items': 0, 'chg': 0, 'chg7': 0, 'with_tk': 0, 'done': 0, 'no_tk': 0, 'pend': 0, 'tk': {}}
    by_name = {}
    for entry, oid, heading, fname, tkt in DS3_GROUP.get(sheet, []):
        row = issue_sum_dict.get(entry)
        if row is None:
            continue
        s = DS3_SPEC_STATS.get(oid) or zero
        tks = list(s['tk'].values())
        href = f'{outdir}/{DS3_PAGE_OF.get(oid, DS3_PAGE)}'
        DS3_HREF[entry] = href
        need = s['req']
        pct = round(100.0 * (s['with_tk'] + s['done']) / (2 * need)) if need else 0
        by_name.setdefault(issue_name_dict.get(entry) or heading, []).append(pct)
        row['Open'] = sum(1 for x in tks if x.get('state') == 'open')
        row['Close'] = sum(1 for x in tks if x.get('state') == 'closed')
        row['OverDueDate'] = sum(1 for x in tks if x.get('overdue'))
        row['Progress'] = (f'<div class="bug-pbar" title="progress = (requirements with a ticket + requirements whose tickets are closed) / (2 x requirements): {s["with_tk"]} of {need} with a ticket, {s["done"]} closed"><div class="bug-pbar-fill" style="width:{pct}%;"></div>'
                           f'<span>{pct}% progress</span></div>')
        row['Total'] = _ds3_pill(s['items'], 'info', href, 'requirements, comments and chapters of the specification')
        row['Requirements'] = _ds3_pill(s['req'], 'info', tip='only a requirement needs a ticket')
        row['Comments'] = _ds3_pill(s['cmt'], 'info')
        row['Chapters'] = _ds3_pill(s['chap'], 'info')
        row['Changes'] = '<div style="display:flex;gap:6px;flex-wrap:wrap">' + _ds3_pill(s['chg'], 'info', href, 'changes recorded') + (_ds3_pill(s['chg7'], 'blue', href, 'changes found in the last 7 days', text='+%d in 7 days' % s['chg7']) if s['chg7'] else '') + '</div>'
        row['Status'] = ('<div style="display:flex;gap:6px;flex-wrap:wrap">' + _ds3_pill(s['with_tk'], 'info', tip='requirements with at least one ticket', text='%d with ticket' % s['with_tk']) +
                     (_ds3_pill(s['no_tk'], 'warn', tip='requirements still without a ticket', text='%d without' % s['no_tk']) if s['no_tk'] else '') +
                     (_ds3_pill(s['pend'], 'blue', tip='changes of requirements not yet added to a ticket as a note', text='%d change%s not noted' % (s['pend'], '' if s['pend'] == 1 else 's')) if s['pend'] else '') + '</div>')
        # column order like the IP development group: Subject, then Progress, then the numbers; no Assignee (a specification has none)
        row['Rejected'] = _ds3_pill(sum(1 for x in tks if x.get('state') == 'ended'), 'rej', tip='aborted / stopped / suspended tickets')      # aborted / stopped / suspended ... (also counted as closed in the progress, like the other groups)
        _vals = dict(row)
        row.clear()
        for _k in ('ID', 'Subject', 'Progress', 'Total', 'Requirements', 'Comments', 'Chapters', 'Changes', 'Status', 'Open', 'Close', 'OverDueDate', 'Rejected'):
            if _k in _vals:
                row[_k] = _vals[_k]

    if by_name:
        avgs = [sum(v) / len(v) for v in by_name.values()]
        DS3_AVG[sheet] = {'pct': round(sum(avgs) / len(avgs)), 'n': len(avgs)}

def ds3_panel(st_of):
    """The edit panel shared with the other pages (templates/partials/ticket_panel.html: status, priority, assignee, due date, custom fields, notes, journals,
    attachments, watchers, checklist ...), for the tickets of the 3DS items. Its ticket table stays hidden: the 3DS page opens it with openDetail(tid) (the Edit
    button of a ticket). The data of a ticket linked later in the page is added by the page itself (see tkEdit)."""
    story = {tid: {'subject': i.get('subject', ''), 'status_id': i.get('status_id'), 'priority_id': i.get('priority_id'), 'assignee_id': i.get('assignee_id'),
                   'due': i.get('due', ''), 'cf': i.get('cf') or {}, 'cfn': i.get('cfn') or {}} for tid, i in (st_of or {}).items() if i}
    try:
        part = env.get_template('partials/ticket_panel.html').render(
            story=json.dumps(story, ensure_ascii=False).replace('</', '<\\/'), base_redmine_url=base_redmine_url.rstrip('/'), task_type='Redmine',
            hier_list='[]', jira_url='', review_info='{}', review_snap='{}')
    except Exception as e:
        print(f'### 3DS page: the shared ticket panel could not be added ({e}): the page keeps its own ticket view only ###')
        return ''
    return ('<table id="ticketTable" style="display:none"><thead><tr><th>ID</th></tr></thead><tbody></tbody></table>' + part +
            '<style>.table-card{overflow:visible!important;max-height:none!important}#detailPanel{z-index:1100}</style>')      # the partial makes .table-card a scroll box: not wanted here


def process_3ds_sheets():
    """Each row of the --3ds_sum sheet = one requirement specification (Object_ID): its structure (chapters, requirements, comments) is read from 3DS and written as
    output/<HTML_File_Name>.html (left navigation built from the headings + the content). Section numbers (1, 1.1, ...) count the chapters only. One login for all rows;
    the items of a specification are fetched in parallel. A line of the group of the Summary per row. Needs the 3DS login (--3ds_cred_file / --3ds_cred / DS3_CRED)."""
    sheet = (args.ds3_sum or '').strip()
    if not sheet:
        return
    cred = ''
    if args.ds3_cred_file:
        # a relative name is looked for where the command was started, next to the script, and in the data folder (the script works in --data_dir)
        f0 = os.path.expanduser(args.ds3_cred_file)
        cands = [f0] if os.path.isabs(f0) else [os.path.join(d, f0) for d in (ORIG_DIR, CODE_DIR, os.getcwd())]
        found = next((c for c in cands if os.path.isfile(c)), '')
        if not found:
            print(f'--> WARNING: the 3DS login file {args.ds3_cred_file} was not found (looked in: {", ".join(dict.fromkeys(cands))})')
        else:
            try:
                with open(found) as fh:
                    cred = fh.readline().strip()
            except OSError as e:
                print(f'--> WARNING: cannot read the 3DS login file {found} ({e})')
    cred = cred or (args.ds3_cred or os.environ.get('DS3_CRED', '')).strip()
    user, _, pw = cred.partition(':')
    if not user or not pw:
        print('--> WARNING: --3ds_sum needs the 3DS login: --3ds_cred_file <file with one line user:password> (or --3ds_cred / the environment variable DS3_CRED); the 3DS sheet is skipped')
        return
    v = args.ds3_verify.strip()
    verify = True if v.lower() in ('yes', 'y', 'true', '1', '') else (False if v.lower() in ('no', 'n', 'false', '0') else os.path.expanduser(v))
    if verify is False:
        requests.packages.urllib3.disable_warnings()
    try:
        df = pd.read_excel(config_file, sheet_name=sheet, dtype=str)
    except Exception as e:
        print(f'--> WARNING: cannot read sheet "{sheet}" of {config_file}: {e}')
        return
    cols = {re.sub(r'[\s_]+', '_', str(c).strip().lower()): c for c in df.columns}

    def cell(row, key):
        c = cols.get(key)
        v = '' if c is None or pd.isna(row[c]) else str(row[c]).strip()
        return v
    rows = [r for _, r in df.iterrows() if cell(r, 'object_id') and cell(r, 'action').lower() != 'none']
    if not rows:
        print(f'--> WARNING: sheet "{sheet}" has no row with an Object_ID (columns found: {list(df.columns)})')
        return
    pas = f'https://{args.ds3_server}:443/3dpassport'
    spc = f'https://{args.ds3_server}:443/3dspace'
    s = requests.Session()
    s.verify = verify
    try:
        r = s.get(f'{pas}/login', headers={'Accept': 'application/json'}, params={'action': 'get_auth_params'}, timeout=30)
        lt = _ds3_json(r).get('lt')
        if not lt:
            raise ValueError("no login ticket 'lt' in the answer")
        r = s.post(f'{pas}/login', headers={'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'}, data={'lt': lt, 'username': user, 'password': pw}, timeout=30)
        r.raise_for_status()
        r = s.get(f'{spc}/resources/v1/application/CSRF', timeout=30)
        csrf = _ds3_json(r)['csrf']['value']
        if not csrf:
            raise ValueError('empty CSRF token')
        print(f'### 3DS login OK as {user} on {args.ds3_server} ###')
    except requests.exceptions.SSLError as e:
        print(f'--> WARNING: 3DS certificate check failed ({e}).')
        print('--> The host does not trust the CA of the 3DS server. Put the Renesas CA (PEM) in a file and use --3ds_verify <file> (or set REQUESTS_CA_BUNDLE); --3ds_verify no only for a test.')
        return
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
        print(f'--> WARNING: cannot reach {args.ds3_server} from this host ({type(e).__name__}): firewall / proxy / DNS')
        return
    except Exception as e:
        print(f'--> WARNING: 3DS login failed: {e} (check the user name / password and that the account can log in to 3DS in a browser)')
        return

    def jget(url, headers, timeout=60, tries=3):
        last = RuntimeError('3DS request failed')
        for k in range(tries):
            try:
                return _ds3_json(s.get(url, headers=headers, timeout=timeout))
            except Exception as e:
                last = e
                time.sleep(1 + k)
        raise last
    safe_sheet = re.sub(r'[^a-zA-Z0-9]+', '_', sheet).strip('_')

    def load_json(path):
        try:
            with open(path) as fh:
                d = json.load(fh)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    snap, chg = load_json(DS3_SNAP_FILE), load_json(DS3_CHG_FILE)       # what the items looked like at the last run / the changes found so far
    specs = {}                                                         # object id -> (heading, html file) of this run
    run_new = []                                                       # the changes found in THIS run (a closed ticket of such an item goes to Feedback)
    spec_tk = []                                                       # column Ticket: (ticket, object id, heading, changes of this run) -> one journal note per ticket
    dump = args.ds3_dump.strip().lower() in ('yes', 'y', 'true', '1')
    for n, row in enumerate(rows, start=1):
        oid = cell(row, 'object_id')
        name = cell(row, 'name')
        ctx = cell(row, 'security_context') or args.ds3_secctx
        fname = re.sub(r'[^A-Za-z0-9_.-]+', '_', cell(row, 'html_file_name')).strip('_') or f'3DS_{safe_sheet}_{n}'
        fname = fname if fname.lower().endswith('.html') else fname + '.html'
        try:
            struct = jget(f'{spc}/RELresources/trm/RELRequirements/RetrieveRSStructure?ServiceParams=ReqSpecId~{oid}', {'SecurityContext': ctx, 'ID': oid}, timeout=300)
            if not isinstance(struct, list):
                raise ValueError(f'unexpected structure answer: {str(struct)[:200]}')
        except Exception as e:
            print(f'--> WARNING: 3DS {oid}: cannot read the structure ({e}). HTTP 500 usually means a wrong Security_Context (now {ctx}).')
            continue
        print(f'### 3DS {oid}: {len(struct)} items ###')

        def fetch(it):
            t, cid = it.get('Type', ''), it.get('Child Id', '')
            kind = 'req' if t in DS3_REQ else 'cmt' if t in DS3_CMT else 'chap' if t in DS3_CHAP else None
            if not kind or not cid:
                return None
            path = {'req': 'dsreq:Requirement', 'cmt': 'dsreq:Comment', 'chap': 'dsreq:Chapter'}[kind]
            try:
                m = _ds3_member(jget(f'{spc}/resources/v1/modeler/dsreq/{path}/{cid}',
                                     {'Accept': 'application/json', 'Content-Type': 'application/json;charset=UTF-8', 'SecurityContext': ctx, 'ENO_CSRF_TOKEN': csrf, 'ID': cid}, timeout=60))
            except Exception as e:
                return kind, {'name': cid, 'title': f'(cannot be read: {e})', 'ContentData': '', '_err': True}
            return kind, m
        with ThreadPoolExecutor(max_workers=max(1, min(8, fetch_workers))) as ex:
            got = list(ex.map(fetch, struct))
        if dump:                                                        # which facts does 3DS give? (key names and short values; the content is not printed)
            seen_k = set()
            for it, res in zip(struct, got):
                for label, d in (('structure item', it), (f'{res[0]} member' if res else '', res[1] if res else None)):
                    if isinstance(d, dict) and label and label not in seen_k:
                        seen_k.add(label)
                        print(f'### 3DS dump, {label}: ' + '; '.join(f'{k}={str(v)[:60]!r}' for k, v in d.items() if str(k).lower() != 'contentdata') + ' ###')
        heading = name or (str(struct[0].get('Title', '')) if struct else '') or oid
        # pass 1: section numbers, parent chapter and what the change tracking keeps of every item
        counters, nchap, nreq, skipped = [], 0, 0, 0
        seq, recs, failed, stack = [], {}, set(), []
        import hashlib
        for it, res in zip(struct, got):
            if res is None:
                skipped += 1
                continue
            kind, m = res
            cid = str(it.get('Child Id', ''))
            sec, lvl = '', 0
            if kind == 'chap':
                try:
                    lvl = max(1, min(int(float(it.get('Level', 1))), 6))
                except (TypeError, ValueError):
                    lvl = 6
                counters = (counters + [0] * lvl)[:lvl]
                counters[lvl - 1] += 1
                nchap += 1
                sec = '.'.join(str(c) for c in counters)
                while stack and stack[-1][0] >= lvl:
                    stack.pop()
                parent = stack[-1][1] if stack else ''
                stack.append((lvl, cid))
            else:
                nreq += kind == 'req'
                parent = stack[-1][1] if stack else ''
            seq.append((kind, cid, m, lvl, sec))
            if m.get('_err'):
                failed.add(cid)
                continue
            content = str(m.get('ContentData', '') or '')
            plain = _ds3_plain(content)
            sig = _ds3_text_sig(content)
            meta = _ds3_meta(it, m)
            recs[cid] = {'t': str(it.get('Type', '')), 'k': kind, 'n': str(m.get('name', '')), 'ti': str(m.get('title', '')), 'h': hashlib.md5(content.encode('utf-8')).hexdigest()[:12],
                         'th': hashlib.md5(sig.encode('utf-8')).hexdigest()[:12], 'tx': plain[:12000], 'p': parent, 'sec': sec, 'who': _ds3_who(meta), 'mod': _ds3_when(meta),
                         'rev': _ds3_rev(meta), 'mat': _ds3_mat(meta)}
        # change tracking: this run against the snapshot of the last run (the first run only makes the baseline)
        today_s = date.today().isoformat()
        old_items = (snap.get(oid) or {}).get('items')
        for c in failed:                                                # an item that could not be read keeps its old record: it is not reported as removed / changed
            if old_items and c in old_items:
                recs[c] = old_items[c]
        if old_items is None:
            new_entries = []
            print(f'### 3DS {oid}: first run, the baseline of {len(recs)} items is saved; changes are tracked from the next run ###')
        else:
            new_entries = _ds3_diff(old_items, recs, heading, oid, today_s)
            print(f'### 3DS {oid}: {len(new_entries)} changes since the last run ({sum(1 for e in new_entries if e["k"] == "Added")} added, {sum(1 for e in new_entries if e["k"] == "Removed")} removed, '
                  f'{sum(1 for e in new_entries if e["k"] == "Updated")} updated, {sum(1 for e in new_entries if e["k"] == "Moved")} moved) ###')
        run_new.extend(new_entries)
        tkt = re.sub(r'^#', '', cell(row, 'ticket') or cell(row, '3ds_ticket') or cell(row, 'spec_ticket') or cell(row, 'change_ticket') or cell(row, 'redmine_ticket'))
        if tkt and not tkt.isdigit():
            print(f'--> WARNING: 3DS sheet {sheet}: Ticket "{tkt}" of {heading} is not a ticket number: ignored')
            tkt = ''
        if tkt:
            spec_tk.append((tkt, oid, heading, new_entries))
            DS3_SPEC_TK[heading] = tkt
        chg[oid] = (new_entries + (chg.get(oid) or []))[:3000]
        snap[oid] = {'date': today_s, 'items': recs}
        since7 = (date.today() - timedelta(days=7)).isoformat()
        recent = {e['id']: e['k'] for e in chg[oid] if e['d'] >= since7 and e['k'] != 'Removed'}      # items changed in the last 7 days get a badge in the content page
        # pass 2: the content page
        parts = []
        for kind, cid, m, lvl, sec in seq:
            nm_, title = html_escape(str(m.get('name', ''))), html_escape(str(m.get('title', '')))
            badge = ('<span class="bn bn-%s">%s</span>' % (recent[cid], {'Added': 'NEW', 'Updated': 'UPDATED', 'Moved': 'MOVED'}[recent[cid]])) if cid in recent else ''
            if kind == 'chap':
                parts.append(f'<div class="it" id="item_{html_escape(cid)}"><p class="nm">{nm_} {badge}</p><h{lvl}>{sec}. {title}</h{lvl}></div>')
            else:
                parts.append(f'<div class="it" id="item_{html_escape(cid)}"><p class="nm">{nm_} {badge}</p><p class="tt">{title}</p><div class="rq">{m.get("ContentData", "") or ""}</div></div>')
        specs[oid] = (heading, fname)
        _nk = name.strip().lower()
        if _nk:      # same Name = same sub-group = same page
            if _nk not in DS3_NAME_PAGE:
                _base = '3DS_Changes_' + (re.sub(r'[^A-Za-z0-9_.-]+', '_', name.strip()).strip('_') or 'Name')
                _cand, _k = _base + '.html', 2
                while _cand in DS3_NAME_PAGE.values():
                    _cand, _k = '%s_%d.html' % (_base, _k), _k + 1
                DS3_NAME_PAGE[_nk] = _cand
            DS3_PAGE_OF[oid] = DS3_NAME_PAGE[_nk]
        else:
            DS3_PAGE_OF[oid] = '3DS_Changes_' + re.sub(r'\.html$', '', fname, flags=re.I) + '.html'
        page = ('<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>' + html_escape(heading) + '</title><style>'
                'body{margin:0;display:flex;font-family:Arial,Helvetica,sans-serif;color:#1e293b}'
                '#nav{width:320px;height:100vh;overflow-y:auto;background:#f5f7fb;border-right:1px solid #cbd5e1;position:fixed;padding:10px 0}'
                '#nav h3{margin:6px 14px}#nav a{text-decoration:none;color:#334155;display:block;padding:2px 14px;font-size:13px}#nav a:hover{color:#2563eb;background:#e8eefb}'
                '#nav ul{list-style:none;margin:0;padding:0}#nav li.h2 a{padding-left:28px}#nav li.h3 a{padding-left:42px}#nav li.h4 a{padding-left:56px}#nav li.h5 a{padding-left:70px}#nav li.h6 a{padding-left:84px}'
                '#content{margin-left:340px;padding:20px 30px;max-width:1100px}h1,h2,h3,h4,h5,h6{color:#0f172a}h4,h5,h6{font-size:16px}'
                '.nm{color:#2563eb;margin:14px 0 2px}.tt{color:#15803d;margin:0 0 4px}.rq{margin-bottom:10px}.rq table{border-collapse:collapse}.rq td,.rq th{border:1px solid #cbd5e1;padding:4px 8px}'
                '.meta{color:#64748b;font-size:12px}.bn{display:inline-block;font-size:10px;font-weight:700;border-radius:999px;padding:1px 8px;margin-left:6px;vertical-align:middle}'
                '.bn-Added{background:#dcfce7;color:#166534}.bn-Updated{background:#fef3c7;color:#92400e}.bn-Moved{background:#e2e8f0;color:#475569}'
                '.it:target{background:#fffbe6;outline:2px solid #fcd34d}</style></head><body><div id="nav"><div style="padding:0 14px 6px"><a href="../Summary.html" style="padding:0">&larr; Back to dashboard</a></div>'
                '<h3>Contents</h3><ul id="toc"></ul></div><div id="content"><div class="meta">3DS requirement specification ' + html_escape(oid) + ' &mdash; generated ' +
                datetime.now().strftime('%Y-%m-%d %H:%M') + ' by ' + html_escape(username) + ' &mdash; <a href="' + DS3_PAGE_OF[oid] +
                '">changes of this specification</a>' + (f' &mdash; ticket <a href="{base_redmine_url.rstrip("/")}/issues/{tkt}" target="_blank">#{tkt}</a> (the changes are added to its journal)' if tkt else '') + '</div>' + '\n'.join(parts) + '</div>'
                '<script>var toc=document.getElementById("toc");document.querySelectorAll("#content h1,#content h2,#content h3,#content h4,#content h5,#content h6").forEach(function(h,i){'
                'var id="section_"+i;h.id=id;var li=document.createElement("li");li.className=h.tagName.toLowerCase();var a=document.createElement("a");a.href="#"+id;a.textContent=h.innerText;li.appendChild(a);toc.appendChild(li)});</script>'
                '</body></html>')
        os.makedirs(STAGE, exist_ok=True)
        with open(os.path.join(STAGE, fname + '.tmp'), 'w', encoding='utf-8') as fh:
            fh.write(page)
        os.replace(os.path.join(STAGE, fname + '.tmp'), os.path.join(STAGE, fname))
        print(f'### {outdir}/{fname} written: {nchap} chapters, {nreq} requirements, {skipped} items of other types skipped ###')
        # the line of the Summary: the Name of the sheet row is the sub-group; the link opens the CHANGE TABLE of this specification (the page filters itself with #spec=), a second link the full content
        entry = f'{safe_sheet}_3DS_{n}'
        from urllib.parse import quote as _q
        n_all = len(chg[oid])
        n_7 = sum(1 for e in chg[oid] if e['d'] >= since7)
        chg_txt = f'{n_all} changes recorded, {n_7} in the last 7 days' if old_items is not None else 'baseline saved, changes are tracked from the next run'
        issue_sum_dict[entry] = {'ID': oid, 'Subject': f'<a href="{outdir}/{DS3_PAGE_OF[oid]}" class="ticket-link">{html_escape(heading)} ({chg_txt})</a>' + (f' &middot; <a href="{base_redmine_url}/issues/{tkt}" target="_blank" class="ticket-link" title="the changes are added to the journal of this ticket">#{tkt}</a>' if tkt else ''),
                                 'Assignee': '-', 'Open': 0, 'Close': 0, 'OverDueDate': 0}      # ONE link: the change table; the link to the full content is on that page
        issue_group_dict.setdefault(sheet, []).append(entry)
        issue_name_dict[entry] = name or heading
        DS3_GROUP.setdefault(sheet, []).append((entry, oid, heading, fname, tkt))
    # keep the snapshot (what the items look like now) and the changes found; then the change tracking page
    for path, data in ((DS3_SNAP_FILE, snap), (DS3_CHG_FILE, chg)):
        try:
            with open(path + '.tmp', 'w') as fh:
                json.dump(data, fh, separators=(',', ':'))
            os.replace(path + '.tmp', path)
        except OSError as e:
            print(f'--> WARNING: cannot save {path} ({e}): the changes of this run cannot be compared next time')
    try:
        _ds3_reopen(run_new)
    except Exception as e:
        print(f'--> WARNING: 3DS: setting closed tickets to Feedback failed ({e})')
    try:
        _ds3_spec_notes(spec_tk)                                       # column Ticket: the changes of each specification in the journal of its ticket
    except Exception as e:
        print(f'--> WARNING: 3DS: the journal notes of the specification tickets failed ({e})')
    if specs:
        DS3_SPEC_STATS.clear()
        by_page = {}
        for o_, sp_ in specs.items():      # ONE page per sub-group (Name): the specifications of the same Name share it
            by_page.setdefault(DS3_PAGE_OF.get(o_, DS3_PAGE), {})[o_] = sp_
        for pg_, sps_ in by_page.items():
            ents_ = sorted([e for o_ in sps_ for e in (chg.get(o_) or [])], key=lambda e: e['d'], reverse=True)
            try:
                ds3_write_changes_page(ents_, sps_, {'snap': snap})
            except Exception as e:
                print(f'--> WARNING: 3DS changes page {pg_} failed ({e})')
        try:
            ds3_fill_summary(sheet)
        except Exception as e:
            print(f'--> WARNING: 3DS: the progress of the Summary lines failed ({e})')

process_3ds_sheets()

# ---- --ip_dev_sum: IP development progress (IP Central Shelf, see ip_dev.py and templates/ip_dev_template.html) ----
IPDEV_APPROVALS_FILE = 'ip_dev_approvals.json'   # data folder, written by redmine_dashboard_server.py: {"versions": {"<IP>|<line>|<version>": {state, history}}}
IPDEV_INDEX_FILE = 'ip_dev_index.json'           # data folder, written here: the versions of the last run (the server checks quality / approver from it)
IPDEV_HIST_FILE = 'ip_dev_history.json'          # data folder: one point per sheet and day {avg, ga, beta, alpha, none, n} (trend of the overview)
IPDEV_WATCH_FILE = 'ip_dev_watch.json'            # data folder: per sheet and version, the last snapshot of its manifest and the log of what changed (ip_dev.watch)
IPDEV_MANIFEST_RE = re.compile(r'manifest[^/]*\.ya?ml$', re.I)


IPDEV_SVN_RE = re.compile(r'^(svn|svn\+ssh|file)://', re.I)     # read with the svn command (http(s) SVN is read directly, like the BOM files)
_ipdev_svn_warned = []


def _ipdev_peg(u):
    """(address without revision, revision or '') of 'url@123', 'url?p=123' or 'url?r=123' (a pinned, immutable revision)."""
    u = u.strip()
    m = re.match(r'^(.*?)(?:\?(?:p|r)=(\d+)|@(\d+|HEAD))$', u, re.I)
    if m and (m.group(2) or m.group(3)):
        return m.group(1), m.group(2) or m.group(3)
    return u, ''


def _ipdev_with_rev(base, rev):
    if not rev:
        return base
    if IPDEV_SVN_RE.match(base):
        return base + '@' + rev
    return base if rev.upper() == 'HEAD' else base + '?p=' + rev      # mod_dav_svn: ?p=<rev> = the file as it was in that revision


def _ipdev_svn(*a, timeout=300):
    """output of the svn command (svn --non-interactive ...), None when it fails. It uses the SVN login cached for the account that runs the script
    (svn:// / svn+ssh:// need it once: 'svn list <url>' by hand); no password is put on the command line."""
    exe = shutil.which('svn')
    if not exe:
        if not _ipdev_svn_warned:
            _ipdev_svn_warned.append(1)
            print('--> WARNING: IP dev: the svn command is not installed on this host: svn:// / svn+ssh:// / file:// manifests cannot be read')
        return None
    import subprocess
    try:
        p = subprocess.run([exe, '--non-interactive'] + list(a), capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        print(f'--> WARNING: IP dev: svn {" ".join(a)} failed ({e})')
        return None
    if p.returncode:
        print(f'--> WARNING: IP dev: svn {" ".join(a)}: {(p.stderr or "").strip()[:300]}')
        return None
    return p.stdout


def _ipdev_read(u):
    """text of a manifest / results / schema file: svn:// svn+ssh:// file:// with 'svn cat' (url@REV = that revision), http(s) SVN directly
    (url?p=REV or url@REV = that revision; read with the Redmine login of the script), else a local path."""
    base, rev = _ipdev_peg(u)
    if IPDEV_SVN_RE.match(base):
        key = ('svn', base, rev)
        if key not in svn_cache:
            svn_cache[key] = _ipdev_svn('cat', base + ('@' + rev if rev else ''))
        return svn_cache[key]
    if re.match(r'https?://', base):
        return svn_read(_ipdev_with_rev(base, rev) if rev else base)
    return svn_read(base)


def _ipdev_is_file(u):
    b = _ipdev_peg(u)[0]
    return bool(re.search(r'\.ya?ml$', b.rstrip('/'), re.I)) and not b.endswith('/')


def _ipdev_find(url, depth):
    """the manifest files below a folder (svn:// / svn+ssh:// / file:// folder with 'svn list', http(s) SVN folder, or a local folder): [url],
    at most 1000 files / 400 folders listed. A revision on the folder (folder@123, folder?p=123) is kept on every file found."""
    out, listed = [], 0
    url, rev = _ipdev_peg(url)
    if IPDEV_SVN_RE.match(url) or (rev and re.match(r'https?://', url) and shutil.which('svn')):
        txt = _ipdev_svn('list', '-R', url.rstrip('/') + ('@' + rev if rev else ''))
        if txt is None:
            print(f'--> WARNING: IP dev: the folder {url} cannot be listed')
            return out
        for rel in txt.splitlines():
            rel = rel.strip()
            if rel and not rel.endswith('/') and rel.count('/') <= depth and IPDEV_MANIFEST_RE.search(rel.rsplit('/', 1)[-1]):
                out.append(_ipdev_with_rev(url.rstrip('/') + '/' + '/'.join(requests.utils.quote(p) for p in rel.split('/')), rev))
                if len(out) >= 1000:
                    break
    elif re.match(r'https?://', url):
        if rev:
            print(f'--> WARNING: IP dev: {url}: a folder revision needs the svn command; the newest files are listed')
        queue = [(url.rstrip('/'), 0)]
        while queue and listed < 400 and len(out) < 1000:
            d, lv = queue.pop(0)
            ent = svn_listing(d)
            listed += 1
            if ent is None:
                print(f'--> WARNING: IP dev: the folder {d} cannot be listed')
                continue
            for name, isdir in sorted(ent):
                if isdir:
                    if lv < depth:
                        queue.append((d + '/' + requests.utils.quote(name), lv + 1))
                elif IPDEV_MANIFEST_RE.search(name):
                    out.append(d + '/' + requests.utils.quote(name))
    elif os.path.isdir(url):
        base = url.rstrip('/').count(os.sep)
        for d, subs, files in os.walk(url):
            if d.count(os.sep) - base >= depth:
                subs[:] = []
            out += [os.path.join(d, f) for f in sorted(files) if IPDEV_MANIFEST_RE.search(f)]
            if len(out) >= 1000:
                break
    else:
        print(f'--> WARNING: IP dev: {url} is neither an SVN folder (svn://, svn+ssh://, file://, http(s)://) nor a local folder')
    return out


def _ipdev_results(murl, at=None):
    """ip_results.yaml next to a manifest (checks / coverage / issues / evidence measured for this exact release), {} when there is none
    (same revision as the manifest when it is pinned; at = another revision to read, '' = the newest: used by --ip_manifest_history)."""
    base, rev = _ipdev_peg(murl)
    if at is not None:
        rev = at
    names = ('ip_results.yaml', 'ip_results.yml')
    if IPDEV_SVN_RE.match(base):
        parent = base.rsplit('/', 1)[0]
        key = ('svnls', parent, rev)
        if key not in svn_cache:
            svn_cache[key] = _ipdev_svn('list', parent + ('@' + rev if rev else '')) or ''
        name = next((n for n in svn_cache[key].split() if n.lower() in names), '')
        path = _ipdev_with_rev(parent + '/' + name, rev) if name else ''
    elif re.match(r'https?://', base):
        parent = base.rsplit('/', 1)[0]
        ent = svn_listing(parent) or []
        name = next((n for n, isdir in ent if not isdir and n.lower() in names), '')
        path = _ipdev_with_rev(parent + '/' + name, rev) if name else ''
    else:
        d = os.path.dirname(base)
        path = next((os.path.join(d, n) for n in names if os.path.isfile(os.path.join(d, n))), '')
    if not path:
        return {}
    try:
        v = ip_dev.parse_yaml(_ipdev_cat(path) or '')
        return v if isinstance(v, dict) else {}
    except Exception as e:
        print(f'--> WARNING: IP dev: {path} is not valid YAML ({e})')
        return {}


IPDEV_REV_CACHE_FILE = 'ip_dev_svn_cache.json'   # data folder: text of manifests / results at a PINNED revision (immutable), so --ip_manifest_history fetches each revision once
IPDEV_REV_CACHE, IPDEV_REV_USED = {}, set()


def _ipdev_cat(u):
    """_ipdev_read, through the disk cache when the address is pinned to a revision number (url@123 / url?p=123)."""
    base, rev = _ipdev_peg(u)
    if not rev.isdigit():
        return _ipdev_read(u)
    k = base + '@' + rev
    IPDEV_REV_USED.add(k)
    if k not in IPDEV_REV_CACHE:
        t = _ipdev_read(u)
        if t is None:
            return None
        IPDEV_REV_CACHE[k] = t
    return IPDEV_REV_CACHE[k]


def _ipdev_history_n(cell, default):
    """revisions to read for one sheet row: column History = a number, yes (= --ip_manifest_history, or 50 when it is 0), no / 0; empty = default."""
    c = (cell or '').strip().lower()
    if not c:
        return default
    if c.isdigit():
        return int(c)
    if c in ('yes', 'y', 'true', 'on', 'x'):
        return default or 50
    return 0


def _ipdev_history(u, n):
    """--ip_manifest_history: ONE manifest file in SVN holds all versions of the IP (the team edits it and commits; ip.version changes at each release).
    Reads the last n revisions that changed it (svn log) and returns one entry per compatibility line / version, its NEWEST revision:
      [{'url': '<file>@<rev>', 'text', 'results_at': <rev> | '' (newest), 'revs': [{'rev', 'author', 'date', 'msg'}] (newest first)}]
    The results (ip_results.yaml next to it) of a version = as they were just before the next version was committed (newest results for the newest version).
    None = not possible here (not SVN, pinned revision, no svn command, svn log failed): the file is then read once as usual."""
    base, rev = _ipdev_peg(u)
    if n <= 0 or rev or not (IPDEV_SVN_RE.match(base) or (re.match(r'https?://', base) and shutil.which('svn'))):
        return None
    txt = _ipdev_svn('log', '--xml', '-l', str(n), base)
    if txt is None:
        print(f'--> WARNING: IP dev: svn log {base} failed: the file is read once (newest content)')
        return None
    import xml.etree.ElementTree as ET
    try:
        log = [{'rev': e.get('revision', ''), 'author': (e.findtext('author') or '').strip(), 'date': (e.findtext('date') or '')[:16].replace('T', ' '),
                'msg': (e.findtext('msg') or '').strip()[:200]} for e in ET.fromstring(txt).findall('logentry')]
    except ET.ParseError as e:
        print(f'--> WARNING: IP dev: svn log {base}: unreadable output ({e})')
        return None
    log = [x for x in log if x['rev'].isdigit()]
    log.sort(key=lambda x: -int(x['rev']))                   # newest first
    out, by = [], {}
    for i, x in enumerate(log):
        t = _ipdev_cat(base + '@' + x['rev'])
        if t is None:
            continue
        try:
            d = ip_dev.parse_yaml(t)
            ip = (d.get('ip') or {}) if isinstance(d, dict) else {}
        except Exception:
            print(f'--> WARNING: IP dev: {base}@{x["rev"]} is not valid YAML: this revision is skipped')
            continue
        key = (str(ip.get('compatibility_line', ip.get('line', ''))).strip(), str(ip.get('version', '')).strip())
        if not key[1]:
            continue
        if key in by:                                        # an older commit of a version already found: only listed in its commits
            by[key]['revs'].append(x)
            continue
        newer = log[i - 1]['rev'] if i else ''               # the first commit after this one (it belongs to another version)
        by[key] = {'url': _ipdev_with_rev(base, x['rev']), 'text': t, 'results_at': str(int(newer) - 1) if newer else '', 'revs': [x]}
        out.append(by[key])
    print(f'### IP dev: {base}: {len(log)} revision(s) read, {len(out)} version(s) ###')
    return out


def _ipdev_json(path, default):
    try:
        with open(path, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def _ipdev_write_json(path, data):
    try:
        with open(path + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(path + '.tmp', path)
    except OSError as e:
        print(f'--> WARNING: cannot save {path} ({e})')


IPDEV_GROUPS = {}
IPDEV_LIVE = {}           # sheet -> [[version key, row Name, quality]]: the Summary recounts Public / Pending / Qualified / Draft with the live approvals       # sheet -> statistics of the overview (header of its group in the Summary, instead of open / closed / overdue tickets)


def _ipdev_stats(tops, vers, schema):
    """the numbers of the overview tiles for a set of IPs: tops = the newest version of each IP, vers = all their versions.
    Status (public / pending / qualified / draft) counts every VERSION (approval is per version, as the APPROVALS tab); progress, quality, issues, maturity use tops."""
    n = len(tops)
    draft = lambda r: r['state'] in ('draft', 'rejected')
    return {'ips': n, 'vers': len(vers), 'avg': round(sum(r['progress'] for r in tops) / n) if n else 0,
            'pub': sum(1 for r in vers if r['state'] == 'public'), 'pen': sum(1 for r in vers if r['state'] == 'pending'),
            'qua': sum(1 for r in vers if draft(r) and r['quality'] == 'QUALIFIED'), 'dra': sum(1 for r in vers if draft(r) and r['quality'] != 'QUALIFIED'),
            'draft_all': sum(1 for r in vers if draft(r)),
            'qok': sum(1 for r in tops if r['quality'] == 'QUALIFIED'), 'rev': sum(1 for r in tops if r['quality'] == 'IN REVIEW'),
            'dev': sum(1 for r in tops if r['quality'] == 'DEVELOPING'),
            'iss': sum(r['issues']['open'] for r in tops), 'iss_ips': sum(1 for r in tops if r['issues']['open']),
            'mat': {lv: sum(1 for r in tops if r['maturity'] == lv) for lv in list(schema['maturity']) + ['']}}


def _ipdev_bar(p):
    c = 'linear-gradient(90deg,#16256b,#2f6fdc)' if p >= 100 else 'linear-gradient(90deg,#3d7bea,#26b5cf)'   # navy / blue tone of the overview cards
    return ('<div class="bug-pbar" title="average progress of the newest version of each IP"><div class="bug-pbar-fill" style="width:%d%%;"></div><span>%d%% avg progress</span></div>') % (min(100, p), p)      # same bar as the other groups


def _ipdev_pills(items):
    out = ['<span style="display:inline-block;margin:1px 3px 1px 0;padding:1px 8px;border-radius:999px;font-size:.7rem;font-weight:800;white-space:nowrap;background:%s;color:%s%s">%d %s</span>'
           % (bg, fg, ';opacity:.35' if not n else '', n, html_escape(t)) for n, t, bg, fg in items]
    return ''.join(out)


def process_ipdev_sheets():
    """--ip_dev_sum: each sheet = one page output/IPDEV_<sheet>.html + one group of the Summary (one line per IP: its newest version). A row = Name + Manifest
    (an ip_manifest.yaml, or a folder searched for *manifest*.yaml). The approval state (DRAFT / PENDING / PUBLIC) comes from the dashboard server."""
    sheets = [s.strip() for s in re.split(r'[;]', args.ip_dev_sum or '') if s.strip()]
    if not sheets:
        return
    global ip_dev
    try:
        import ip_dev
    except ImportError as e:
        print(f'--> WARNING: --ip_dev_sum needs ip_dev.py next to the script ({e}); skipped')
        return
    if ip_dev._yaml is None:
        print('--> NOTE: PyYAML is not installed: the manifests are read with the small built-in reader (pip install pyyaml for full YAML)')
    schema = ip_dev.DEFAULT_SCHEMA
    if args.ip_maturity_schema.strip():
        try:
            s = ip_dev.parse_yaml(_ipdev_read(args.ip_maturity_schema.strip()) or '')
            if isinstance(s, dict) and isinstance(s.get('maturity'), dict) and s['maturity']:
                schema = s
                print(f'### IP dev: maturity schema {args.ip_maturity_schema} (levels {", ".join(s["maturity"])}) ###')
            else:
                print(f'--> WARNING: {args.ip_maturity_schema} has no "maturity:" levels: the default schema is used')
        except Exception as e:
            print(f'--> WARNING: cannot read the maturity schema {args.ip_maturity_schema} ({e}): the default schema is used')
    try:
        with open(os.path.join(CODE_DIR, 'templates', 'ip_dev_template.html'), encoding='utf-8') as fh:
            tpl = fh.read()
    except OSError as e:
        print(f'--> WARNING: templates/ip_dev_template.html cannot be read ({e}): --ip_dev_sum skipped')
        return
    appr = (_ipdev_json(IPDEV_APPROVALS_FILE, {}) or {}).get('versions') or {}
    hist = _ipdev_json(IPDEV_HIST_FILE, {}) or {}
    index = {}
    today = date.today().isoformat()
    watchd = _ipdev_json(IPDEV_WATCH_FILE, {}) or {}
    IPDEV_REV_CACHE.update(_ipdev_json(IPDEV_REV_CACHE_FILE, {}) or {})
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    for sheet in sheets:
        try:
            df = pd.read_excel(config_file, sheet_name=sheet, dtype=str)
        except Exception as e:
            print(f'--> WARNING: cannot read sheet "{sheet}" of {config_file}: {e}')
            continue
        cols = {re.sub(r'[\s_]+', '_', str(c).strip().lower()): c for c in df.columns}
        mcol = next((cols[k] for k in ('manifest', 'manifest_url', 'ip_manifest', 'ip_manifest_url', 'url', 'folder', 'path') if k in cols), None)
        if mcol is None:
            print(f'--> WARNING: sheet "{sheet}" needs a column Manifest (URL of an ip_manifest.yaml or of a folder); columns found: {list(df.columns)}')
            continue
        recs, seen = [], {}
        for _, row in df.iterrows():
            val = lambda c: '' if c is None or pd.isna(row.get(c)) else str(row.get(c)).strip()
            if val(cols.get('action')).lower() == 'none':
                continue
            name = val(cols.get('name')) or 'UNKNOWN'   # rows with the same Name (exact match) = one line of the Summary; empty Name = UNKNOWN
            nhist = _ipdev_history_n(val(cols.get('history')), args.ip_manifest_history)
            for u in [x for x in re.split(r'[\s;,]+', val(mcol)) if x]:
                hist_v = _ipdev_history(u, nhist) if _ipdev_is_file(u) else None     # one file for all versions: one entry per version (its newest revision)
                if hist_v is not None:
                    entries = [(e['url'], e['text'], e['results_at'], e['revs']) for e in hist_v]
                else:
                    files = [u] if _ipdev_is_file(u) else _ipdev_find(u, args.ip_manifest_depth)
                    if not _ipdev_is_file(u):
                        print(f'### IP dev [{sheet}] {name or u}: {len(files)} manifest(s) found below {u} ###')
                    entries = [(fu, None, None, None) for fu in files]
                for fu, text, res_at, revs in entries:
                    if text is None:
                        text = _ipdev_cat(fu)
                    if text is None:
                        continue
                    try:
                        data = ip_dev.parse_yaml(text)
                    except Exception as e:
                        print(f'--> WARNING: IP dev: {fu} is not valid YAML ({e})')
                        continue
                    r = ip_dev.load_manifest(data, fu, _ipdev_results(fu, res_at))
                    r['svn_revs'] = revs or []          # --ip_manifest_history: the commits of this version in the one manifest file (newest first)
                    if not r['name'] or not r['version']:
                        print(f'--> WARNING: IP dev: {fu} has no ip.name / ip.version: skipped')
                        continue
                    if r['key'] in seen:
                        print(f'--> WARNING: IP dev: {r["key"]} is given twice ({seen[r["key"]]} and {fu}): the first one is kept')
                        continue
                    seen[r['key']] = fu
                    r['row'] = name
                    ip_dev.judge(r, schema)
                    recs.append(r)
        ip_dev.classify_updates(recs)
        safe = re.sub(r'[^a-zA-Z0-9]+', '_', sheet).strip('_')
        page = f'IPDEV_{safe}.html'
        for r in recs:
            a = appr.get(r['key']) or {}
            r['state'] = a.get('state') or 'draft'
            r['history'] = a.get('history') or []
            r['problems'] = [list(p) for p in r['problems']]
            index[r['key']] = {k: r[k] for k in ('name', 'line', 'version', 'function', 'owner_team', 'designer', 'approver', 'quality', 'maturity', 'progress', 'src')}
            index[r['key']].update({'sheet': sheet, 'page': f'{outdir}/{page}'})
        # ---- monitor: compare every version with its manifest of the last run (content = the release record, evidence = scores / issues) ----
        gone = ip_dev.watch(recs, watchd.setdefault(sheet, {}), now)
        nchg = sum(1 for r in recs for e in r['watch']['log'] if e['d'] == now)
        print(f'### IP dev [{sheet}]: {nchg} manifest change(s) since the last run' + (f', {len(gone)} version(s) not found any more' if gone else '') + ' ###')
        best = ip_dev.latest(recs)
        # ---- trend: one point per day (the newest version of each IP) ----
        h = hist.setdefault(sheet, {})
        tops = list(best.values())
        h[today] = {'n': len(tops), 'avg': round(sum(r['progress'] for r in tops) / len(tops)) if tops else 0,
                    **{lv: sum(1 for r in tops if r['maturity'] == lv) for lv in list(schema['maturity']) + ['']},
                    # status of every VERSION that day (chart 'Status per week' of the overview; same rules as the tiles)
                    **{k: v for k, v in _ipdev_stats(tops, recs, schema).items() if k in ('pub', 'pen', 'qua', 'dra', 'qok', 'rev', 'dev')}, 'nv': len(recs)}   # qok / rev / dev = quality of the newest version of each IP
        for d in sorted(h)[:-400]:
            del h[d]
        data = {'sheet': sheet, 'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'by': username, 'redmine': base_redmine_url.rstrip('/'),
                'checks': ip_dev.CHECKS, 'coverage': ip_dev.COVERAGE, 'levels': list(schema['maturity']), 'schema': schema, 'versions': recs,
                'history': [dict(d=d, **h[d]) for d in sorted(h)],
                'gone': [{'key': k, 'since': watchd[sheet][k].get('gone', '')} for k in gone]}
        html = tpl.replace('__IPDEV_TITLE__', html_escape(sheet)).replace('__IPDEV_DATA__', json.dumps(data, ensure_ascii=False, default=str).replace('</', '<\\/'))
        os.makedirs(STAGE, exist_ok=True)
        with open(os.path.join(STAGE, page + '.tmp'), 'w', encoding='utf-8') as fh:
            fh.write(with_theme(html))
        os.replace(os.path.join(STAGE, page + '.tmp'), os.path.join(STAGE, page))
        print(f'### {outdir}/{page} written: {len(best)} IPs, {len(recs)} versions ###')
        # ---- the group of the Summary: ONE line per row of the sheet (its Name), with the statistics of the overview (newest version of each IP of the row);
        #      the header of the group shows the same statistics for the whole sheet (IPDEV_GROUPS, read by templates/summary_ticket_template.html) ----
        from urllib.parse import quote as _q
        order = list(dict.fromkeys(r['row'] for r in recs))
        for n, rn in enumerate(order):
            vers = [r for r in recs if r['row'] == rn]
            tops = list(ip_dev.latest(vers).values())   # newest version of each IP AMONG the versions of this Name (an IP split across Names counts in each)
            if not tops:
                continue
            st = _ipdev_stats(tops, vers, schema)
            label = rn
            entry = f'{safe}_IPDEV_{n}'
            issue_sum_dict[entry] = {
                'Name': f'<a href="{outdir}/{page}#row={_q(rn, safe="")}" class="ticket-link">{html_escape(label)}</a>',
                'IPs': '%d IP%s &middot; %d version%s<span style="display:block;color:#64748b;font-size:.75rem">%s</span>' % (
                    st['ips'], '' if st['ips'] == 1 else 's', st['vers'], '' if st['vers'] == 1 else 's', html_escape(', '.join(sorted(r['name'] for r in tops))[:160])),
                'Avg progress': _ipdev_bar(st['avg']),
                'Quality': _ipdev_pills([(st['qok'], 'QUALIFIED', '#16256b', '#fff'), (st['rev'], 'IN REVIEW', '#dbeafe', '#1d4ed8'), (st['dev'], 'DEVELOPING', '#e8eef9', '#6b7794')]),
                # the Status cell is recounted in the page with the LIVE approval states (summary_ticket_template.html, ipdevLive)
                'Status': '<span class="ipdev-st" data-sheet="%s" data-row="%s">%s</span>' % (html_escape(sheet), html_escape(rn), _ipdev_pills([(st['pub'], 'PUBLIC', '#2f6fdc', '#fff'), (st['pen'], 'PENDING', '#dbeafe', '#1d4ed8'), (st['draft_all'], 'DRAFT', '#e8eef9', '#6b7794')])),
                'Maturity': _ipdev_pills([(st['mat'].get(lv, 0), lv.upper(), c, '#fff') for lv, c in zip(reversed(list(schema['maturity'])), ('#16256b', '#2f6fdc', '#26b5cf', '#8b5cf6', '#8b5cf6'))]
                                         + [(st['mat'].get('', 0), 'NONE', '#e2e8f0', '#64748b')]),
                'Issues': ('<b style="color:#be123c">%d open</b>' % st['iss']) if st['iss'] else '<span style="color:#94a3b8">none</span>'}
            issue_group_dict.setdefault(sheet, []).append(entry)
        if best:
            IPDEV_GROUPS[sheet] = _ipdev_stats(list(best.values()), recs, schema)
            IPDEV_GROUPS[sheet]['page'] = f'{outdir}/{page}'
            IPDEV_LIVE[sheet] = [[r['key'], r['row'], r['quality']] for r in recs]     # for the live recount of the Summary (approval states change after the run)
        if not best:
            print(f'--> WARNING: IP dev sheet "{sheet}": no manifest could be read')
    _ipdev_write_json(IPDEV_INDEX_FILE, {'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'versions': index})
    _ipdev_write_json(IPDEV_HIST_FILE, hist)
    _ipdev_write_json(IPDEV_WATCH_FILE, watchd)
    if IPDEV_REV_USED:
        _ipdev_write_json(IPDEV_REV_CACHE_FILE, {k: v for k, v in IPDEV_REV_CACHE.items() if k in IPDEV_REV_USED})


try:
    process_ipdev_sheets()
except Exception as e:                # never lose the rest of the dashboard because of this page
    print(f'--> WARNING: --ip_dev_sum failed ({e})')

DFT_BEGIN, DFT_END = '<!-- DFTSPEC-SUMMARY-BEGIN -->', '<!-- DFTSPEC-SUMMARY-END -->'      # the block of the script in the description (the rest of the text is kept)
DFT_STATE_FILE = 'dft_summary_state.json'                                                   # data folder: {ticket: {"<project>|<ip>": signature of the change already put in the journal}}

def _dft_table(rows, proj=False):
    """Textile table |Hierarchy|IP|BOM Revision|Change Points| (Redmine wiki): navy header, white / grey rows, rows with a change since the last official release in amber.
    proj = a first column Project (a ticket shared by several projects of the BOM sheet)."""
    hs = '_{background:#1e3a8a;color:#ffffff;}. '
    # every cell ends with a space before its '|': Textile reads a link address up to the next SPACE, so "r727":http://...?p=727|{background:..}. would swallow the next cell
    out = ['|' + '|'.join(hs + t + ' ' for t in (('Project',) if proj else ()) + ('Hierarchy', 'IP', 'Receptionist', 'BOM Revision (released)', 'DFT Spec Revision (released)', 'Change Points')) + '|']
    for i, r in enumerate(rows):
        st = '{background:%s;}. ' % ('#fee2e2' if r.get('removed') else '#fef3c7' if r.get('pending') else '#dbeafe' if r.get('recent') else ('#f1f5f9' if i % 2 else '#ffffff'))      # red = taken out, amber = not released yet (ticket issued), blue = changed in the last official release
        out.append('|' + '|'.join(st + c + ' ' for c in ((r.get('proj') or '-',) if proj else ()) + (r['hier'], '@%s@' % r['ip'], r.get('recept') or '-', r['bomrev'], r.get('dftrel') or '-', r['points'])) + '|')
    return '\n'.join(out)

def dft_summary():
    """--dft_ticket: the DFT spec summary ticket, made ONLY from OFFICIAL RELEASES (IP release tickets Closed / Approved&Closed). Description: every IP whose IP BOM lists a DFTSPEC file
    (Hierarchy, IP, Receptionist, BOM Revision = full link to that revision of the IP BOM, Change Points = the DFT spec changes of each official release of the change log, newest first).
    A DFT spec change that has no official release ticket yet is not shown and updates nothing. Journal: when an official release brings a DFT spec change, a note with the table of
    those IPs, in the same run in which the description is updated (dft_summary_state.json remembers the last state)."""
    targets = dft_targets()                                                     # {ticket: [projects]} from the column DFT Ticket of the BOM sheet
    want_page = dft_enabled()                                                   # the DFT spec dashboard page + its group in the Summary
    if not BOM_DATA or not (targets or want_page):
        return None
    mode = args.dft_ticket_write.strip().lower()
    nm = lambda p: p.rsplit('/', 1)[-1]
    rs = lambda r: 'HEAD' if r is None else 'r%s' % r
    try:
        with open(DFT_STATE_FILE) as fh:
            state = json.load(fh)
        if not isinstance(state, dict):
            state = {}
    except Exception:
        state = {}

    def log_items(x, offs):
        """The same changes as log_lines, as data (for the DFT spec dashboard): [{tid, turl, relnum, rev, date, kind updated|added|removed, file, old, new}], newest first."""
        out = []
        for e in reversed(x.get('chg') or []):
            if not e.get('released') or 'na' not in e:
                continue
            dd = e.get('dft') or {}
            cov = next((t for t in offs if t['rev'] >= e['to']), None)
            base = {'tid': cov['id'] if cov else '', 'turl': cov['url'] if cov else '', 'relnum': (cov or {}).get('relnum', ''), 'rev': e['to'], 'date': e.get('date') or '',
                    'bu': f'{x["url"]}?p={e["to"]}' if x.get('url') else ''}                         # bu = the IP BOM at the revision of the release (link of the revision)
            ul_ = lambda p_, r_: bom_file_url(x['root'], p_) + f'?p={r_}' if x.get('root') and r_ is not None else ''      # a DFT spec file at a revision
            out += [dict(base, kind='updated', file=nm(q[0]), old=rs(q[1]), new=rs(q[2]), ou=ul_(q[0], q[1]), nu=ul_(q[0], q[2])) for q in dd.get('changed', [])]
            out += [dict(base, kind='added', file=nm(p), old='', new='') for p in dd.get('added', [])]
            out += [dict(base, kind='removed', file=nm(p), old='', new='') for p in dd.get('removed', [])]
        return out

    def log_lines(x, offs):
        """Change Points from the change log: every OFFICIAL release with a DFT spec change, newest first."""
        out = []
        for e in reversed(x.get('chg') or []):
            if not e.get('released') or 'na' not in e:
                continue
            dd = e.get('dft') or {}
            cov = next((t for t in offs if t['rev'] >= e['to']), None)
            # one line per change, each starting with the RELEASE TICKET it belongs to (link, release number, revision, date)
            head = '*Release* ' + ('"#%s":%s' % (cov['id'], cov['url']) if cov else '(ticket not found)') + ' (' + ', '.join(      # a space after every link address: Textile ends a link at the next space
                filter(None, [('v' + cov['relnum']) if cov and cov.get('relnum') else '', 'r%s' % e['to'], e.get('date') or ''])) + ')'
            for q in dd.get('changed', []):
                out.append(f'{head}: DFT spec file *{nm(q[0])}* updated, {rs(q[1])} -> {rs(q[2])}')
            out += [f'{head}: DFT spec file *{nm(p)}* added to the IP BOM' for p in dd.get('added', [])]
            out += [f'{head}: DFT spec file *{nm(p)}* taken out of the IP BOM' for p in dd.get('removed', [])]
        return out

    dmap = lambda ents: {p: r for p, r in ents if 'dftspec' in p.lower()}
    rows = []

    def issued(x):
        """IP release tickets that are ISSUED but not closed yet and cover the current IP BOM revision (their revision is the same or higher, or not readable)."""
        return [t for t in ((x.get('rel') or {}).get('list') or []) if not t['official'] and not t.get('rejected') and (t['rev'] is None or t['rev'] >= x['rev'])]

    def make_row(pn, x, offs, removed):
        ul = lambda p_, r_: bom_file_url(x['root'], p_) + f'?p={r_}' if x.get('root') and r_ is not None else ''      # a DFT spec file at a revision (link of the revision on the page)
        lines = log_lines(x, offs)                                              # the official releases
        last_e = next((e for e in reversed(x.get('chg') or []) if e.get('released') and 'na' in e), None)
        recent = bool(last_e and any((last_e.get('dft') or {}).get(k) for k in ('changed', 'added', 'removed')))      # the last official release touched the DFT spec
        # NOT RELEASED YET, but a release ticket is ISSUED: the DFT spec of the IP BOM now against the DFT spec of the last official release (a change without any release ticket is not reported)
        pend, inprog, pinfo = '', issued(x), None
        if inprog:
            cur = dmap(x.get('dft') or [])
            amb = lambda s: '%{color:#b45309;} ' + s + '%'                       # one coloured span per line (a span must not run over several lines)
            tk = amb('Release ticket issued: ' + ', '.join('"#%s":%s (%s)' % (t['id'], t['url'], t['status']) for t in inprog[:2]))
            if offs:
                last = offs[-1]
                txt = svn_read(f'{x["url"]}?p={last["rev"]}')
                old = dmap(parse_ip_bom(txt)) if txt is not None else None
                if old is not None and old != cur:
                    pl = [amb('*Not released yet:* the DFT spec in the IP BOM differs from the last official release "#' + last['id'] + '":' + last['url'] + ' (r' + str(last['rev']) + ').')]
                    pl += [amb(f'DFT spec file *{nm(p)}*: {rs(old[p])} in the release, {rs(cur[p])} now') for p in sorted(cur) if p in old and old[p] != cur[p]]
                    pl += [amb(f'DFT spec file *{nm(p)}*: not in the release, added now') for p in sorted(cur) if p not in old]
                    pl += [amb(f'DFT spec file *{nm(p)}*: in the release, taken out now') for p in sorted(old) if p not in cur]
                    pend = '\n'.join(pl + [tk])
                    pinfo = {'last': {'id': last['id'], 'url': last['url'], 'rev': last['rev'], 'bu': f'{x["url"]}?p={last["rev"]}'}, 'items':
                             [{'kind': 'updated', 'file': nm(p), 'old': rs(old[p]), 'new': rs(cur[p]), 'ou': ul(p, old[p]), 'nu': ul(p, cur[p])} for p in sorted(cur) if p in old and old[p] != cur[p]] +
                             [{'kind': 'added', 'file': nm(p), 'old': '', 'new': rs(cur[p]), 'nu': ul(p, cur[p])} for p in sorted(cur) if p not in old] +
                             [{'kind': 'removed', 'file': nm(p), 'old': rs(old[p]), 'new': '', 'ou': ul(p, old[p])} for p in sorted(old) if p not in cur]}
            elif cur:                                                           # no official release yet: this ticket will be the first
                pend = '\n'.join([amb('*Not released yet:* first release of this IP BOM, with the DFT spec ' + ', '.join(f'*{nm(p)}* {rs(r)}' for p, r in sorted(cur.items())) + '.'), tk])
                pinfo = {'last': None, 'items': [{'kind': 'added', 'file': nm(p), 'old': '', 'new': rs(r), 'nu': ul(p, r)} for p, r in sorted(cur.items())]}
            if pinfo is not None:
                pinfo['issued'] = [{'id': t['id'], 'url': t['url'], 'status': t['status']} for t in inprog[:3]]
        # the DFT spec file(s) as they are in the IP BOM of the LATEST OFFICIAL RELEASE: file + revision, each a full link to that revision of the DFT spec file
        relf, dft_rel, dft_rel_rec = {}, [], []
        if offs:
            txt0 = svn_read(f'{x["url"]}?p={offs[-1]["rev"]}')
            relf = dmap(parse_ip_bom(txt0)) if txt0 is not None else {}
        if not x.get('dft') and not relf and not lines and not pend:
            return
        for p, r in sorted(relf.items()):
            fu = bom_file_url(x['root'], p) + (f'?p={r}' if r is not None else '') if x.get('root') else ''
            dft_rel.append(f'{nm(p)} "{rs(r)}":{fu}' if fu and r is not None else f'{nm(p)} {rs(r)}')
            dft_rel_rec.append([nm(p), rs(r), fu])
        top = [pend] if pend else []
        body = '\n'.join(top + lines[:12])
        rows.append({'key': f'{pn}|{x["m"]}', 'proj': pn, 'hier': x['hier'], 'ip': x['m'], 'recept': _mod_field(x['m'], 'receptionist').replace('|', '/').replace('\n', ' '),
                     'hasdft': bool(x.get('dft') or relf), 'removed': removed, 'pending': bool(pend), 'recent': recent, 'changed': recent or removed or bool(pend), 'hasrel': bool(offs),
                     'top_list': top, 'lines_all': lines,                        # the page text is cut to fewer lines when the ticket gets too long (build_block)
                     'dsig': body, 'jsig': body,                                 # only releases (official or with an issued ticket) decide what is rewritten / reported
                     # BOM Revision = the LATEST RELEASED revision of the IP BOM (the revision of its last official release ticket), a full link to that revision of the IP BOM file
                     'relrev': str(offs[-1]['rev']) if offs else '',
                     'bomrev': ('"r%s":%s?p=%s' % (offs[-1]['rev'], x['url'], offs[-1]['rev'])) if offs else '-',
                     'dftrel': '\n'.join(dft_rel) or '-',                         # DFT spec revision(s) of the latest official release (Redmine table column)
                     'points': body or '-', 'jpoints': body or '-',
                     # the same facts as data, for the DFT spec dashboard page
                     'rec': {'proj': pn, 'hier': x['hier'], 'ip': x['m'], 'recept': _mod_field(x['m'], 'receptionist'), 'team': ', '.join(mod_team.get(x['m'], [])) if mod_team else '',
                             'state': 'Taken out' if removed else ('Not released yet' if pend else ('Changed in last release' if recent else 'No change recorded')),
                             'relrev': offs[-1]['rev'] if offs else None, 'url': x['url'],
                             'rel': ({'id': offs[-1]['id'], 'url': offs[-1]['url'], 'status': offs[-1]['status'], 'relnum': offs[-1].get('relnum', '')} if offs else None),
                             'files': [[nm(p), rs(r), ul(p, r)] for p, r in sorted(dmap(x.get('dft') or []).items())], 'files_rel': dft_rel_rec,
                             'changes': log_items(x, offs)[:40], 'pending': pinfo}})
    todo = set()
    for d in BOM_DATA:                                                          # the IP BOMs as they were at their last official release, for the IPs that have a ticket issued (cached)
        if not dft_on(d['p']):                                              # DFT Sum = no for this project
            continue
        for x in d['ipdet']:
            if x.get('found') and x.get('url') and x.get('rev') is not None and (issued(x) or x.get('dft')):
                offs0 = [t for t in ((x.get('rel') or {}).get('list') or []) if t['official'] and t['rev'] is not None]
                if offs0:
                    todo.add(f'{x["url"]}?p={max(t["rev"] for t in offs0)}')
    if todo:
        with ThreadPoolExecutor(max_workers=fetch_workers) as ex:
            list(ex.map(svn_read, sorted(todo)))
    for d in BOM_DATA:
        pn = d['p']['name']
        if not dft_on(d['p']):                                              # DFT Sum = no for this project: no row, no ticket, no Summary line
            continue
        for x in d['ipdet']:
            if not (x.get('found') and x.get('url') and x.get('rev') is not None):
                continue
            offs = sorted([t for t in ((x.get('rel') or {}).get('list') or []) if t['official'] and t['rev'] is not None], key=lambda t: t['rev'])
            gone = any((e.get('dft') or {}).get('removed') for e in (x.get('chg') or []) if e.get('released'))      # taken out of the IP BOM by an official release: kept (red)
            if x.get('dft'):
                make_row(pn, x, offs, False)
            elif gone or offs:                                                  # no DFTSPEC file now: removed in a release (red), or taken out with an issued ticket (amber), or taken out WITHOUT any release ticket:
                make_row(pn, x, offs, gone)                                     # the row stays as the last official release has it (nothing is reported); make_row skips IPs whose releases never had a DFT spec
    rows.sort(key=lambda r: (r['hier'], r['ip'], r['proj']))
    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')

    def counts(rs_):
        return {'ips': sum(1 for r in rs_ if r['hasdft']), 'rel': sum(1 for r in rs_ if r['hasrel']), 'pending': sum(1 for r in rs_ if r['pending']),
                'recent': sum(1 for r in rs_ if r['recent'] and not r['removed'] and not r['pending']), 'removed': sum(1 for r in rs_ if r['removed'])}

    def build_block(rs_, nl, multi, title):
        """The description block of one ticket (rows rs_) with at most `nl` Change Points lines per IP; multi = a Project column."""
        c = counts(rs_)
        for r in rs_:
            r['points'] = r['jpoints'] = '\n'.join(r['top_list'] + r['lines_all'][:nl]) or '-'
        cut = '' if nl >= 12 else f' To keep the ticket small only the newest {nl} change line{"s" if nl != 1 else ""} of each IP {"are" if nl != 1 else "is"} listed.'
        return (DFT_BEGIN + '\n\n' + f'h2. DFT spec summary{title}\n\n_Updated by the script on {stamp}: {c["ips"]} IPs list a DFTSPEC file in their IP BOM, {c["rel"]} of them with an official release ticket; '
                f'{c["pending"]} changed with a release ticket issued but not closed yet (amber rows); {c["recent"]} changed in their last official release (blue rows); {c["removed"]} had it taken out in an official release (red rows)._\n\n'
                '_BOM Revision (released) is the revision of the IP BOM in its last official release ticket (Closed / Approved&Closed); "-" when the IP has no official release. '
                'How to read Change Points: "r40027 -> r41500" means the revision of the DFT spec file listed in the IP BOM changed from r40027 to r41500. Each line starts with the official release '
                '(Closed / Approved&Closed IP release ticket) that contains the change, newest first. Amber lines are changes not released yet: they appear only when an IP release ticket is issued '
                'for them. A DFT spec change with no IP release ticket is not shown here and does not update this ticket.' + cut + '_\n\n' + _dft_table(rs_, multi) + '\n\n' + DFT_END)         # blank lines around the table and the markers: Textile ends a table only at a blank line

    def fit_block(rs_, multi, title):
        nl = 12
        b = build_block(rs_, nl, multi, title)
        while len(b) > 60000 and nl > 1:                                       # a Redmine description is a text column (64 KB in MySQL): fewer change lines per IP until it fits
            nl = {12: 6, 6: 3}.get(nl, 1)
            b = build_block(rs_, nl, multi, title)
        if nl < 12:
            print(f'--> NOTE: the DFT summary{title} is long ({len(b)} characters): only the newest {nl} change line(s) per IP are listed')
        return b

    def preview(name, block):
        try:
            os.makedirs(STAGE, exist_ok=True)
            with open(os.path.join(STAGE, name), 'w', encoding='utf-8') as fh:
                fh.write(block)
        except OSError:
            pass

    allc = counts(rows)
    preview('DFT_Summary.textile.txt', fit_block(rows, len({r['proj'] for r in rows}) > 1, ''))      # every project (preview only)
    print(f'### DFT spec summary: {allc["ips"]} IPs with a DFTSPEC file ({allc["rel"]} with an official release ticket), {allc["pending"]} not released yet with a ticket issued, '
          f'{allc["recent"]} changed in their last official release, {allc["removed"]} taken out in an official release ###')
    stats = {'ips': allc['ips'], 'pending': allc['pending'], 'recent': allc['recent'], 'removed': allc['removed'], 'proj': {}}
    tick_of = {pn: t for t, ps in targets.items() for pn in ps}
    for d in BOM_DATA:                                                          # one line per project in the Summary group DFTSPEC
        if not dft_on(d['p']):
            continue
        pn = d['p']['name']
        c = counts([r for r in rows if r['proj'] == pn])
        stats['proj'][pn] = dict(c, ticket=tick_of.get(pn, ''))
    if want_page:
        try:
            dft_write_page([r['rec'] for r in rows], stats, targets)            # the DFT spec dashboard page (DFT_Summary.html)
            stats['page'] = True
        except Exception as e:
            print(f'--> WARNING: DFT spec dashboard page failed ({e}); the Summary has no DFT spec group')
    if not targets:
        return stats
    mode = args.dft_ticket_write.strip().lower()
    for tid, projs in targets.items():                                          # one Redmine ticket per DFT Ticket of the BOM sheet, with the IPs of its project(s) only
        sub = [r for r in rows if r['proj'] in projs]
        multi = len(projs) > 1
        title = ' - ' + ', '.join(projs) if len(BOM_DATA) > 1 else ''
        block = fit_block(sub, multi, title)
        preview(f'DFT_Summary_{tid}.textile.txt', block)
        if mode != 'yes':
            print(f'### --dft_ticket_write {mode}: nothing written in Redmine for #{tid} ({", ".join(projs)}; preview: {outdir}/DFT_Summary_{tid}.textile.txt) ###')
            continue
        _dft_write_ticket(tid, sub, block, multi, state, stamp, counts(sub)['ips'])
    try:
        with open(DFT_STATE_FILE + '.tmp', 'w') as fh:
            json.dump(state, fh, separators=(',', ':'))
        os.replace(DFT_STATE_FILE + '.tmp', DFT_STATE_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {DFT_STATE_FILE} ({e}): the journal note may be repeated in the next run')
    return stats


def _dft_write_ticket(tid, rows, block, multi, state, stamp, n_dft):
    """Rewrite the block of the description of DFT summary ticket #tid (only when an IP release ticket is involved) and add the journal note. state[tid] = what was written."""
    rep = state.setdefault(tid, {})
    try:
        issue = redmine.issue.get(int(tid))
        old_desc = str(issue.description or '')
        if DFT_BEGIN in old_desc and DFT_END in old_desc:
            new_desc = old_desc[:old_desc.index(DFT_BEGIN)] + block + old_desc[old_desc.index(DFT_END) + len(DFT_END):]
        else:
            new_desc = (old_desc.rstrip() + '\n\n' if old_desc.strip() else '') + block
        import hashlib
        md = lambda s: hashlib.md5(s.encode('utf-8')).hexdigest()[:10]
        official = [r for r in rows if r['dsig']]                                    # the rows that have an official DFT spec change: only they decide
        listed = [r for r in rows if r['dsig'] or r['relrev']]                       # + the IPs with a released revision: a new official release refreshes the BOM Revision column
        # the description is rewritten ONLY when an IP release ticket is involved (a new official change point, an IP taken out, a change with a ticket issued but not closed yet);
        # a DFT spec change with NO release ticket, a new IP, or an IP BOM revision change does not rewrite it (its BOM Revision link is refreshed at the next such change)
        rhash = {r['key']: md(r['dsig']) for r in official}
        rdesc = {r['key']: md(r['dsig'] + '|' + r['relrev'] + '|' + r['dftrel']) for r in listed}      # the released DFT spec revision is part of what the description shows
        dsig = md(('table-format-13p' if multi else 'table-format-13') + '\n' + '\n'.join(f'{k}={v}' for k, v in sorted(rdesc.items())))
        rewrote, what = False, ''
        if DFT_BEGIN not in old_desc or DFT_END not in old_desc or rep.get('_desc') != dsig:
            redmine.issue.update(int(tid), description=new_desc)
            rewrote = True
            prev_rows = rep.get('_rows')
            if prev_rows is None:
                what = f'The summary table was created: {n_dft} IPs list a DFTSPEC file.'
            else:
                ch_keys = sorted(k for k in set(rdesc) | set(prev_rows) if rdesc.get(k) != prev_rows.get(k))
                what = (f'{len(ch_keys)} IP row{"s" if len(ch_keys) != 1 else ""} changed: ' + ', '.join(k.split('|')[-1] for k in ch_keys[:12]) + (' ...' if len(ch_keys) > 12 else '') + '.'
                        if ch_keys else 'The table layout was refreshed (no IP changed).')
            rep['_desc'] = dsig
            rep['_rows'] = rdesc
            print(f'### DFT spec summary: description of #{tid} updated ###')
        else:
            print(f'### DFT spec summary: no official DFT spec change, description of #{tid} left as it is ###')
        # JOURNAL: when an official release brought a DFT spec change, a note with the table of THOSE IPs, in the same run in which the description is updated
        prev_j = rep.get('_jrows')
        newly = [r for r in official if prev_j is not None and rhash[r['key']] != prev_j.get(r['key'])]
        rep['_jrows'] = dict(rhash)
        if newly:
            nrm = sum(1 for r in newly if r['removed'])
            note = (f'h3. DFTSPEC changed, with an IP release ticket ({len(newly)} IP{"s" if len(newly) != 1 else ""}'
                    + (f', {nrm} with the DFTSPEC taken out' if nrm else '') + f', {stamp})\n\n' + _dft_table(newly, multi))
            redmine.issue.update(int(tid), notes=note)
            print(f'### DFT spec summary: journal note added to #{tid} for {len(newly)} IPs ###')
        elif rewrote:                                                    # the description changed without a DFT spec change to report: say what changed in the journal
            redmine.issue.update(int(tid), notes=f'DFT spec summary updated ({stamp}): {what}')
            print(f'### DFT spec summary: short journal note added to #{tid} ###')
    except Exception as e:
        print(f'--> WARNING: cannot update the DFT summary ticket #{tid}: {e}')


_DFT_TARGETS = None


def _dft_legacy():
    """--dft_ticket (deprecated): used for every project only while no row of the BOM sheet has a DFT Ticket ('' otherwise)."""
    old = str(args.dft_ticket or '').strip().lstrip('#')
    return old if old.isdigit() and not any(str(d['p'].get('dft_ticket') or '').strip() for d in BOM_DATA) else ''


def dft_on(p):
    """Is the DFT spec on for this project of the BOM sheet? Column DFT Sum (yes / no / auto; empty = --dft_sum): yes = on, no = off (no page rows, no Summary line,
    no ticket update), auto = on when the project has a DFT Ticket (or the deprecated --dft_ticket applies)."""
    v = str(p.get('dft_sum') or args.dft_sum or 'auto').strip().lower()
    if v in ('yes', 'y', 'true', '1', 'on'):
        return True
    if v in ('no', 'n', 'false', '0', 'off'):
        return False
    return bool(str(p.get('dft_ticket') or '').strip() or _dft_legacy())


def dft_targets():
    """{Redmine ticket: [project names]} of the DFT spec summary tickets: the column DFT Ticket of the --bom_sum sheet (one per project row; an empty cell = no ticket
    for that project; several rows may share a ticket), for the projects whose DFT spec is on (dft_on). --dft_ticket (deprecated) is used for EVERY project only while
    no row of the sheet has a DFT Ticket."""
    global _DFT_TARGETS
    if _DFT_TARGETS is not None:
        return _DFT_TARGETS
    out = {}
    for d in BOM_DATA:
        t = str(d['p'].get('dft_ticket') or '').strip()
        if t and dft_on(d['p']):
            out.setdefault(t, []).append(d['p']['name'])
        elif t:
            print(f'### DFT spec: DFT Sum = no for {d["p"]["name"]}: its DFT Ticket #{t} is not updated ###')
    old = str(args.dft_ticket or '').strip().lstrip('#')
    if old:
        if _dft_legacy():
            print(f'--> NOTE: --dft_ticket is deprecated: put {old} in the column DFT Ticket of the --bom_sum sheet (one ticket per project row). Used for every project this time')
            ps = [d['p']['name'] for d in BOM_DATA if dft_on(d['p'])]
            if ps:
                out[old] = ps
        else:
            print(f'--> WARNING: --dft_ticket {old} is ignored: the BOM sheet has a DFT Ticket column (one ticket per project). Remove --dft_ticket from the command line')
    _DFT_TARGETS = out
    return out


def dft_enabled():
    """The DFT spec page and the Summary group DFTSPEC: when the DFT spec is on for at least one project (column DFT Sum, else --dft_sum)."""
    return bool(BOM_DATA) and any(dft_on(d['p']) for d in BOM_DATA)




DFT_PAGE = 'DFT_Summary.html'      # written to output/, linked from the Summary (group DFTSPEC)

def dft_write_page(recs, stats, targets=None):
    """output/DFT_Summary.html: the DFT spec summary as a dashboard page: a scrolling table (like the Redmine table) with the multi-select column filters of the other dashboard tables,
    search, copy / CSV / Excel / print buttons and column chooser, and amCharts (status donut, status per hierarchy, DFT spec changes per month). recs = [dict per IP]."""
    def lk(u, t):
        return '<a href="%s" target="_blank">%s</a>' % (html_escape(u, quote=True), html_escape(str(t)))
    STATE_CLS = {'Changed in last release': 'ok', 'Not released yet': 'warn', 'Taken out': 'bad', 'No change recorded': 'plain'}
    has_team = any(r.get('team') for r in recs)
    multi = sum(1 for d in BOM_DATA if dft_on(d['p'])) > 1      # several projects with the DFT spec on: a first column Project (filter, and #proj=<name> from the Summary)
    heads = (['Project'] if multi else []) + ['Hierarchy', 'IP', 'Receptionist'] + (['Function team'] if has_team else []) + ['Status', 'BOM revision (released)', 'DFT spec revision (released)', 'Release ticket', 'DFT spec file (now)', 'Last change', 'Changes', 'Change points']
    body = ''
    months = {}                                             # YYYY-MM -> DFT spec changes of official releases (chart)
    chart_rows = {}
    for r in recs:
        ch = r['changes']
        last = next((c['date'] for c in ch if c['date']), '')
        for c in ch:
            if c['date']:
                months[c['date'][:7]] = months.get(c['date'][:7], 0) + 1
        h = chart_rows.setdefault(r['hier'], {'h': r['hier'], 'Changed in last release': 0, 'Not released yet': 0, 'Taken out': 0, 'No change recorded': 0})
        h[r['state']] += 1
        rv = lk('%s?p=%s' % (r['url'], r['relrev']), 'r%s' % r['relrev']) if r['relrev'] is not None else '-'
        rt = (lk(r['rel']['url'], '#' + r['rel']['id']) + (' v' + html_escape(r['rel']['relnum']) if r['rel']['relnum'] else '') + ' ' + html_escape(r['rel']['status'])) if r['rel'] else '-'
        rl = lambda u, t: lk(u, t) if u else html_escape(str(t))              # a revision as a link to that revision in SVN (text when the address is not known)
        files = '<br>'.join(html_escape(f[0]) + ' ' + rl(f[2] if len(f) > 2 else '', f[1]) for f in r['files']) or '-'
        cp = []
        p = r['pending']
        if p:                                                # not released yet, but a release ticket is issued
            lastt = ('the last official release %s (%s)' % (lk(p['last']['url'], '#' + p['last']['id']), rl(p['last'].get('bu'), 'r%s' % p['last']['rev']))) if p['last'] else 'its first release'
            cp.append('<span class="bd bd-warn">Not released yet</span> differs from %s' % lastt)
            for it in p['items']:
                cp.append('&nbsp;&nbsp;%s <b>%s</b>%s' % ({'updated': 'updated', 'added': 'added', 'removed': 'taken out'}[it['kind']], html_escape(it['file']),
                                                         (' %s &rarr; %s' % (rl(it.get('ou'), it['old']), rl(it.get('nu'), it['new']))) if it['kind'] == 'updated' else (' ' + rl(it.get('nu') or it.get('ou'), it['new'] or it['old']))))
            cp.append('&nbsp;&nbsp;release ticket issued: ' + ', '.join(lk(t['url'], '#' + t['id']) + ' (' + html_escape(t['status']) + ')' for t in p['issued']))
        for c in ch:
            tk = lk(c['turl'], '#' + c['tid']) if c['tid'] else 'release'
            what = {'updated': 'updated <b>%s</b> %s &rarr; %s' % (html_escape(c['file']), rl(c.get('ou'), c['old']), rl(c.get('nu'), c['new'])),
                    'added': '<b>%s</b> added to the IP BOM' % html_escape(c['file']), 'removed': '<b>%s</b> taken out of the IP BOM' % html_escape(c['file'])}[c['kind']]
            meta_ = ', '.join(filter(None, [html_escape('v' + c['relnum']) if c['relnum'] else '', rl(c.get('bu'), 'r%s' % c['rev']), html_escape(c['date'])]))      # release number, the revision of the IP BOM (link), date
            cp.append('<b>Release</b> %s (%s): %s' % (tk, meta_, what))
        cells = ([html_escape(r.get('proj') or '-')] if multi else []) + [html_escape(r['hier']), html_escape(r['ip']), html_escape(r['recept'] or '-')] + ([html_escape(r['team'] or '-')] if has_team else []) + [
            '<span class="bd bd-%s">%s</span>' % (STATE_CLS[r['state']], html_escape(r['state'])), rv,
            '<br>'.join((html_escape(f[0]) + ' ' + (lk(f[2], f[1]) if f[2] else html_escape(f[1]))) for f in r.get('files_rel', [])) or '-',
            rt, files, html_escape(last or '-'), str(len(ch)),
            '<div class="cp">%s</div>' % ('<br>'.join(cp) if cp else '-')]
        body += '<tr>' + ''.join('<td>%s</td>' % c for c in cells) + '</tr>'
    order = ['Changed in last release', 'Not released yet', 'Taken out', 'No change recorded']
    colors = {'Changed in last release': '#2563eb', 'Not released yet': '#f59e0b', 'Taken out': '#e11d48', 'No change recorded': '#94a3b8'}
    cnt = {s: sum(1 for r in recs if r['state'] == s) for s in order}
    CH = {'pie': [{'c': s, 'v': cnt[s], 'fill': int(colors[s][1:], 16)} for s in order if cnt[s]],
          'hier': sorted(chart_rows.values(), key=lambda h: (-sum(h[s] for s in order), h['h'])), 'cats': [[s, colors[s]] for s in order],
          'months': [{'m': k, 'n': v} for k, v in sorted(months.items())][-18:]}
    cards = ('<div class="cards"><div>IPs with a DFTSPEC file<b>%d</b></div><div>Changed in the last release<b class="good">%d</b></div><div>Not released yet (ticket issued)<b class="warn">%d</b></div>'
             '<div>Taken out of the IP BOM<b class="bad">%d</b></div><div>No change recorded<b>%d</b></div></div>') % (
        len([r for r in recs if r['files']]), cnt['Changed in last release'], cnt['Not released yet'], cnt['Taken out'], cnt['No change recorded'])
    css = """
:root{--primary:#2563eb;--primary-light:#eff6ff;--s900:#0f172a;--s800:#1e293b;--s700:#334155;--s500:#64748b;--s200:#e2e8f0;--s100:#f1f5f9;--s50:#f8fafc;--r:14px}
*{box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;background:#f1f5f9;color:var(--s800);margin:0;padding:24px 20px}
.wrap{max-width:1700px;margin:0 auto}
.top-nav{display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;flex-wrap:wrap;gap:12px}
#backButton{display:inline-flex;align-items:center;gap:8px;background:#fff;color:var(--s700);border:1px solid var(--s200);border-radius:10px;padding:9px 16px;font-size:.88rem;font-weight:600;text-decoration:none}
#backButton:hover{color:var(--primary);border-color:var(--primary)}
.header-card{background:rgba(255,255,255,.95);border:1px solid var(--s200);border-radius:var(--r);padding:20px 24px;margin:0 0 12px;box-shadow:0 4px 18px rgba(15,23,42,.05)}
.header-card h1{font-size:1.35rem;margin:0 0 6px;color:var(--s900)}.meta{color:var(--s500);font-size:.85rem;line-height:1.6}
.cards{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}.cards div{background:var(--s50);border:1px solid var(--s200);border-radius:10px;padding:8px 14px;font-size:.78rem;color:var(--s500);font-weight:600}
.cards b{display:block;font-size:1.4rem;color:var(--s900)}.cards b.good{color:#2563eb}.cards b.warn{color:#d97706}.cards b.bad{color:#e11d48}
a[title*="amCharts"],a[href*="amcharts.com"]{display:none!important}
.charts{display:grid;grid-template-columns:minmax(280px,1fr) minmax(420px,2fr) minmax(300px,1fr);gap:14px;margin:12px 0}
.chart-card{background:rgba(255,255,255,.98);border:1px solid var(--s200);border-radius:var(--r);padding:12px 14px;box-shadow:0 4px 20px rgba(15,23,42,.05)}
.chart-card h3{margin:0 0 6px;font-size:.9rem;color:var(--s900)}.chart{width:100%;height:300px}.nochart{padding:40px 10px;color:var(--s500);text-align:center}
.table-card{background:rgba(255,255,255,.98);border:1px solid var(--s200);border-radius:var(--r);padding:12px 16px;box-shadow:0 4px 20px rgba(15,23,42,.05)}
.t{width:100%;border-collapse:separate;border-spacing:0;font-size:.82rem}
.t th{background:var(--s800);color:#fff;font-size:.72rem;text-transform:uppercase;letter-spacing:.04em;padding:10px 10px;text-align:left}
.t td{padding:8px 10px;border-bottom:1px solid var(--s200);color:var(--s700);vertical-align:top}
.t a{color:var(--primary);text-decoration:none;font-weight:600}.t a:hover{text-decoration:underline}
.cp{max-height:130px;overflow:auto;min-width:380px;font-size:.78rem;line-height:1.5}
.bd{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.74rem;font-weight:700;white-space:nowrap}
.bd-ok{background:#dbeafe;color:#1e40af;border:1px solid #93c5fd}.bd-warn{background:#fef3c7;color:#92400e;border:1px solid #fcd34d}.bd-bad{background:#ffe4e6;color:#9f1239;border:1px solid #fda4af}.bd-plain{background:#f1f5f9;color:#475569;border:1px solid #cbd5e1}
.dataTables_wrapper{font-size:.82rem;color:var(--s700)}
.dataTables_wrapper .dataTables_filter input,.dataTables_wrapper .dataTables_length select{border:1.5px solid var(--s200);border-radius:8px;padding:5px 9px;background:#fff}
.dt-buttons{margin-bottom:8px}.dt-button{border:1px solid var(--s200) !important;background:#fff !important;border-radius:8px !important;padding:4px 12px !important;font-weight:600 !important;color:var(--s700) !important}
.t thead tr.flt th{background:#f1f5f9;padding:6px 8px;text-transform:none;font-weight:500}
.msb{width:100%;min-width:80px;text-align:left;padding:4px 22px 4px 8px;border:1.5px solid var(--s200);border-radius:6px;background:#fff;font-size:.76rem;color:var(--s700);cursor:pointer;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.msb.on{border-color:var(--primary);background-color:var(--primary-light);color:var(--primary);font-weight:600}
#msg{display:none;position:fixed;z-index:200;width:300px;background:#fff;border:1px solid var(--s200);border-radius:10px;box-shadow:0 10px 30px rgba(15,23,42,.2);padding:10px}
#msg .mss{width:100%;padding:6px 9px;border:1.5px solid var(--s200);border-radius:8px;font-size:.82rem}
#msg .msa{display:flex;gap:14px;margin:8px 2px 2px;font-size:.78rem}#msg .msa a{color:var(--primary);font-weight:600;text-decoration:none}
#msg .msl{max-height:260px;overflow-y:auto;margin-top:4px}#msg .msl label{display:flex;gap:7px;align-items:center;padding:4px;border-radius:6px;font-size:.8rem;cursor:pointer}
#msg .msl label .n{margin-left:auto;color:var(--s500);font-size:.74rem}
#fclr{border:1px solid var(--s200);background:#fff;border-radius:10px;padding:9px 14px;font-weight:600;color:var(--s700);cursor:pointer}
@media(max-width:1100px){.charts{grid-template-columns:1fr}}
"""
    js = """
var CH=__CH__,STC={'Changed in last release':'#2563eb','Not released yet':'#f59e0b','Taken out':'#e11d48','No change recorded':'#94a3b8'},DT=null,SEL=[],TXT=[],MS={i:null};
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
function plain(h){var d=document.createElement('div');d.innerHTML=h;return d.textContent.trim()}
function rx(s){return s.replace(/[.*+?^${}()|[\\]\\\\]/g,'\\\\$&')}
function msCount(i){
  var o={};
  for(var r=0;r<TXT.length;r++){
    var ok=true;
    for(var j=0;j<SEL.length;j++){if(j===i)continue;var s=SEL[j];if(s&&s.n&&!s.v[TXT[r][j]]){ok=false;break}}
    if(ok){var v=TXT[r][i];o[v]=(o[v]||0)+1}
  }
  return o;
}
function msLabel(i){
  var s=SEL[i],b=document.querySelector('tr.flt button[data-c="'+i+'"]'),k=Object.keys(s.v);if(!b)return;
  b.textContent=!k.length?'All':(k.length===1?(k[0]||'(empty)'):k.length+' selected');b.className='msb'+(k.length?' on':'');b.title=k.join(', ');
}
function msApply(i){
  var s=SEL[i],k=Object.keys(s.v);s.n=k.length;
  DT.column(i).search(k.length?'^\\\\s*('+k.map(function(v){return rx(v).replace(/ /g,'\\\\s+')}).join('|')+')\\\\s*$':'',true,false).draw();
  msLabel(i);
}
function msRender(){
  var i=MS.i,g=document.getElementById('msg'),q=g.querySelector('.mss').value.toLowerCase(),o=msCount(i),s=SEL[i];
  Object.keys(s.v).forEach(function(k){if(!(k in o))o[k]=0});
  var keys=Object.keys(o).sort().filter(function(k){return !q||k.toLowerCase().indexOf(q)>=0});
  g.querySelector('.msl').innerHTML=keys.slice(0,600).map(function(k){return '<label><input type="checkbox" value="'+esc(k)+'"'+(s.v[k]?' checked':'')+'> <span>'+esc(k||'(empty)')+'</span><span class="n">'+o[k]+'</span></label>'}).join('')+(keys.length?'':'<div class="meta">no value</div>');
}
/* the list works like Excel: type a value and / or tick values, then press OK (nothing is filtered before); Cancel / Esc / a click outside drops what was ticked */
var MSBK=null;
function msCur(){return SEL[MS.i]}
function msKeep(){MSBK=JSON.stringify(msCur().v)}
function msCancel(){var g=document.getElementById('msg');if(MSBK!==null){msCur().v=JSON.parse(MSBK)}MSBK=null;g.style.display='none'}
function msOk(){var g=document.getElementById('msg'),s=msCur();
  if(!Object.keys(s.v).length&&g.querySelector('.mss').value.trim())g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});      /* a typed value and nothing ticked: all the values found */
  MSBK=null;msApply(MS.i);g.style.display='none'}
function msOpen(i,btn){
  var g=document.getElementById('msg');
  var same=(g.style.display==='block'&&MS.i===i);
  msCancel();
  if(same)return;
  MS.i=i;msKeep();g.querySelector('.mss').value='';msRender();
  var r=btn.getBoundingClientRect();g.style.display='block';
  g.style.left=Math.max(6,Math.min(r.left,window.innerWidth-g.offsetWidth-8))+'px';g.style.top=(r.bottom+4)+'px';g.querySelector('.mss').focus();
}
function setStatus(v){var i=0,hs=document.querySelectorAll('#dft thead tr:first-child th');for(var k=0;k<hs.length;k++)if(hs[k].textContent.trim()==='Status')i=k;
  SEL[i]={v:{},n:0};if(v)SEL[i].v[v]=1;msApply(i);window.scrollTo({top:document.getElementById('dft').getBoundingClientRect().top+window.pageYOffset-60,behavior:'smooth'})}
function initTable(){
  var t=document.getElementById('dft'),rows=[].slice.call(t.tBodies[0].rows),n=t.tHead.rows[0].cells.length;
  TXT=rows.map(function(r){return [].map.call(r.cells,function(c){return c.textContent.split(String.fromCharCode(10)).join(' ').trim()})});
  for(var i=0;i<n;i++)SEL[i]={v:{},n:0};
  var ex=function(d){return plain(String(d).split('<br>').join('; '))};
  DT=jQuery(t).DataTable({paging:true,searching:true,ordering:true,info:true,autoWidth:false,pageLength:25,scrollX:true,scrollY:'62vh',scrollCollapse:true,order:[],lengthMenu:[[10,25,50,-1],[10,25,50,'All']],
    dom:'Blfrtip',buttons:[{extend:'copyHtml5',text:'Copy',exportOptions:{format:{body:ex}}},{extend:'csvHtml5',text:'CSV',exportOptions:{format:{body:ex}}},{extend:'excelHtml5',text:'Excel',exportOptions:{format:{body:ex}}},{extend:'print',text:'Print',exportOptions:{format:{body:ex}}}]});
  var hd=jQuery(DT.table().header()),fr=jQuery('<tr class="flt"></tr>');
  for(var i=0;i<n;i++)(function(i){
    var th=jQuery('<th></th>'),vals={};TXT.forEach(function(r){vals[r[i]]=1});
    if(Object.keys(vals).length>=2&&Object.keys(vals).length<=3000){var b=jQuery('<button type="button" class="msb" data-c="'+i+'">All</button>');b.on('click',function(e){e.stopPropagation();msOpen(i,this)});th.append(b)}
    fr.append(th);
  })(i);
  hd.append(fr);DT.columns.adjust();
  var g=document.getElementById('msg');
  g.addEventListener('click',function(e){e.stopPropagation()});
  g.querySelector('.mss').oninput=msRender;
  g.addEventListener('change',function(e){var c=e.target;if(!c||c.type!=='checkbox')return;var s=SEL[MS.i];if(c.checked)s.v[c.value]=1;else delete s.v[c.value]});
  g.querySelector('.msall').onclick=function(e){e.preventDefault();var s=SEL[MS.i];g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});msRender()};
  g.querySelector('.msnone').onclick=function(e){e.preventDefault();SEL[MS.i].v={};msRender()};
  g.querySelector('.msok').onclick=function(e){e.preventDefault();msOk()};
  g.querySelector('.mscn').onclick=function(e){e.preventDefault();msCancel()};
  g.querySelector('.mss').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();msOk()}});
  document.addEventListener('click',function(){msCancel()});
  document.addEventListener('keydown',function(e){if(e.key==='Escape')msCancel()});
  document.getElementById('fclr').onclick=function(){DT.search('').columns().search('');for(var i=0;i<SEL.length;i++){SEL[i]={v:{},n:0};msLabel(i)}DT.draw()};
  document.getElementById('f').oninput=function(){DT.search(this.value).draw()};
}
function initCharts(){
  if(!window.am5||!window.am5percent||!window.am5xy){['pie','bar','mon'].forEach(function(p){var e=document.getElementById(p);if(e)e.innerHTML='<div class="nochart">amCharts could not be loaded (the page needs access to cdn.amcharts.com). The table still works.</div>'});return}
  var col=function(n){return am5.color(n)};
  var r1=am5.Root.new('pie');if(r1._logo)r1._logo.dispose();r1.setThemes([am5themes_Animated.new(r1)]);
  var pie=r1.container.children.push(am5percent.PieChart.new(r1,{innerRadius:am5.percent(58),layout:r1.verticalLayout}));
  var ps=pie.series.push(am5percent.PieSeries.new(r1,{valueField:'v',categoryField:'c',fillField:'fill',alignLabels:false}));
  ps.slices.template.setAll({strokeWidth:2,stroke:col(0xffffff),cursorOverStyle:'pointer',tooltipText:'{category}: {value} IPs'});
  ps.labels.template.setAll({text:'{category}',fontSize:11,radius:6});ps.ticks.template.set('visible',false);ps.labels.template.adapters.add('forceHidden',function(v,t){var d=t.dataItem;return !!(d&&d.get('valuePercentTotal')<5)});
  ps.slices.template.events.on('click',function(e){setStatus(e.target.dataItem.dataContext.c)});
  CH.pie.forEach(function(p){if(typeof p.fill==='number')p.fill=col(p.fill)});ps.data.setAll(CH.pie);var lg1=pie.children.push(am5.Legend.new(r1,{centerX:am5.p50,x:am5.p50,marginTop:6}));lg1.labels.template.setAll({fontSize:11});lg1.data.setAll(ps.dataItems);
  var r2=am5.Root.new('bar');if(r2._logo)r2._logo.dispose();r2.setThemes([am5themes_Animated.new(r2)]);
  var ch=r2.container.children.push(am5xy.XYChart.new(r2,{layout:r2.verticalLayout,panX:false,panY:false,wheelX:'none',wheelY:'none'}));
  var xa=ch.xAxes.push(am5xy.CategoryAxis.new(r2,{categoryField:'h',renderer:am5xy.AxisRendererX.new(r2,{minGridDistance:18})}));
  xa.get('renderer').labels.template.setAll({rotation:-40,centerY:am5.p50,centerX:am5.p100,fontSize:11});xa.get('renderer').grid.template.set('visible',false);
  var ya=ch.yAxes.push(am5xy.ValueAxis.new(r2,{renderer:am5xy.AxisRendererY.new(r2,{}),min:0}));xa.data.setAll(CH.hier);
  CH.cats.forEach(function(k){var s=ch.series.push(am5xy.ColumnSeries.new(r2,{name:k[0],xAxis:xa,yAxis:ya,valueYField:k[0],categoryXField:'h',stacked:true,fill:col(k[1]),stroke:col(k[1])}));
    s.columns.template.setAll({tooltipText:'{name} - {categoryX}: {valueY}',width:am5.percent(72)});s.data.setAll(CH.hier)});
  ch.set('cursor',am5xy.XYCursor.new(r2,{}));var lg=ch.children.push(am5.Legend.new(r2,{centerX:am5.p50,x:am5.p50}));lg.data.setAll(ch.series.values);
  var r3=am5.Root.new('mon');if(r3._logo)r3._logo.dispose();r3.setThemes([am5themes_Animated.new(r3)]);
  var c3=r3.container.children.push(am5xy.XYChart.new(r3,{panX:false,panY:false,wheelX:'none',wheelY:'none'}));
  var x3=c3.xAxes.push(am5xy.CategoryAxis.new(r3,{categoryField:'m',renderer:am5xy.AxisRendererX.new(r3,{minGridDistance:20})}));
  x3.get('renderer').labels.template.setAll({rotation:-40,centerY:am5.p50,centerX:am5.p100,fontSize:11});x3.get('renderer').grid.template.set('visible',false);
  var y3=c3.yAxes.push(am5xy.ValueAxis.new(r3,{renderer:am5xy.AxisRendererY.new(r3,{}),min:0,strictMinMax:false}));x3.data.setAll(CH.months);
  var s3=c3.series.push(am5xy.ColumnSeries.new(r3,{name:'DFT spec changes',xAxis:x3,yAxis:y3,valueYField:'n',categoryXField:'m',fill:col(0x2563eb),stroke:col(0x2563eb)}));
  s3.columns.template.setAll({tooltipText:'{categoryX}: {valueY} change(s)',cornerRadiusTL:3,cornerRadiusTR:3});s3.data.setAll(CH.months);
}
function hashProj(){var m=/proj=([^&]+)/.exec(location.hash),hs=document.querySelectorAll('#dft thead tr:first-child th'),i=-1;if(!m||!DT)return;
  for(var k=0;k<hs.length;k++)if(hs[k].textContent.trim()==='Project')i=k;if(i<0)return;SEL[i]={v:{},n:0};SEL[i].v[decodeURIComponent(m[1])]=1;msApply(i)}
if(window.jQuery&&jQuery.fn&&jQuery.fn.dataTable)initTable();
hashProj();window.addEventListener('hashchange',hashProj);
if(window.am5&&am5.ready)am5.ready(initCharts);else window.addEventListener('load',initCharts);
""".replace('__CH__', json.dumps(CH).replace('</', '<\\/'))
    page = ('<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>DFT spec summary</title>'
            '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">'
            '<link rel="stylesheet" href="https://cdn.datatables.net/1.11.5/css/jquery.dataTables.min.css">'
            '<link rel="stylesheet" href="https://cdn.datatables.net/buttons/2.2.2/css/buttons.dataTables.min.css">'
            '<script src="https://code.jquery.com/jquery-3.5.1.min.js"></script><script src="https://cdn.datatables.net/1.11.5/js/jquery.dataTables.min.js"></script>'
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/jszip/3.10.1/jszip.min.js"></script>'
            '<script src="https://cdn.datatables.net/buttons/2.2.2/js/dataTables.buttons.min.js"></script><script src="https://cdn.datatables.net/buttons/2.2.2/js/buttons.html5.min.js"></script>'
            '<script src="https://cdn.datatables.net/buttons/2.2.2/js/buttons.print.min.js"></script>'
            '<script src="https://cdn.amcharts.com/lib/5/index.js"></script><script src="https://cdn.amcharts.com/lib/5/xy.js"></script>'
            '<script src="https://cdn.amcharts.com/lib/5/percent.js"></script><script src="https://cdn.amcharts.com/lib/5/themes/Animated.js"></script>'
            '<style>' + css + '</style></head><body><div class="wrap"><div class="top-nav"><a id="backButton" href="../Summary.html">&larr; Back to dashboard</a>'
            '<span><input id="f" placeholder="Search all columns (IP, hierarchy, receptionist, ticket ...)" style="padding:9px 14px;width:340px;border:1.5px solid #e2e8f0;border-radius:10px"> '
            '<button type="button" id="fclr">Clear all filters</button></span></div>'
            '<div class="header-card"><h1>DFT spec summary</h1><div class="meta">Generated ' + datetime.now().strftime('%Y-%m-%d %H:%M') + ' by ' + html_escape(username) +
            ' &mdash; every IP whose IP BOM lists a DFTSPEC file. Changes are recorded from the IP release tickets: official releases (Closed / Approved&amp;Closed) and releases issued but not closed yet.'
            + ((' Summary ticket' + ('s' if len(targets) > 1 else '') + ': ' + '; '.join(lk('%s/issues/%s' % (base_redmine_url, t), '#' + t) + (' (' + html_escape(', '.join(ps)) + ')' if multi else '') for t, ps in targets.items())) if targets else '') + '</div>' + cards + '</div>'
            '<div class="charts"><div class="chart-card"><h3>Status of the IPs <small>(click a slice to filter)</small></h3><div class="chart" id="pie"></div></div>'
            '<div class="chart-card"><h3>Status per hierarchy</h3><div class="chart" id="bar"></div></div>'
            '<div class="chart-card"><h3>DFT spec changes per month (official releases)</h3><div class="chart" id="mon"></div></div></div>'
            '<div class="table-card"><table id="dft" class="t"><thead><tr>' + ''.join('<th>%s</th>' % html_escape(h) for h in heads) + '</tr></thead><tbody>' + body + '</tbody></table></div></div>'
            '<div id="msg"><input class="mss" placeholder="Search values..."><div class="msa"><a href="#" class="msall">Select all</a><a href="#" class="msnone">Clear</a></div><div class="msl"></div><div class="msfoot" style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px"><button type="button" class="mscn" style="border:1px solid #cbd5e1;background:#fff;border-radius:8px;padding:4px 12px;font-weight:700;cursor:pointer">Cancel</button><button type="button" class="msok" style="border:1px solid #2563eb;background:#2563eb;color:#fff;border-radius:8px;padding:4px 14px;font-weight:700;cursor:pointer">OK</button></div></div>'
            '<script>' + js + '</script></body></html>')
    os.makedirs(STAGE, exist_ok=True)
    page = with_theme(page)
    with open(os.path.join(STAGE, DFT_PAGE + '.tmp'), 'w', encoding='utf-8') as fh:
        fh.write(page)
    os.replace(os.path.join(STAGE, DFT_PAGE + '.tmp'), os.path.join(STAGE, DFT_PAGE))
    print(f'### {outdir}/{DFT_PAGE} written ({len(recs)} IPs) ###')


def bom_finish():
    """--bom_sum: write output/BOM_Summary.html (with the IP release tickets of this run) and add one entry per project to the sheet in the Summary:
    Open = IPs with a problem, Close = IPs fully OK; the link opens the BOM page at that project."""
    if not BOM_DATA or not bom_sheets:
        return
    sheet = bom_sheets[0]
    rel = {}                    # module -> {ticket id: (status, subject, url, closed)} of the IP release tickets (--ip_release_sum sheets only, never Jira)
    for s in ip_sheets:
        for tid, r in sheet_rows.get(s, {}).items():
            closed = sheet_unique.get(s, {}).get(tid, (False, False))[0]
            for n in str(dict(r.get('tf', [])).get('IP Modules', '')).split(','):
                n = n.strip().lower()
                if n and n != '-':
                    rel.setdefault(n, {})[tid] = (r.get('status', ''), r.get('subject', ''), f'{base_redmine_url}/issues/{tid}', closed)
    try:
        _recheck_chk_pairs()          # the tickets are known now: IPs named by a release checklist are no longer "extra entries" of that hier BOM
    except Exception as e:
        print(f'--> WARNING: checklist hierarchies could not be applied to the BOM check ({e})')
    try:
        bom_release_check()           # IP BOM revision <-> official IP release tickets (adds x['rel'] / x['relerr'] to the IPs)
    except Exception as e:           # never lose the BOM page because of this check
        print(f'--> WARNING: IP release ticket check failed ({e}); the BOM page is written without it')
        for d in BOM_DATA:
            for x in d['ipdet']:
                x['rel'], x['relerr'] = None, ''
    try:
        if args.bom_diff.strip().lower() != 'no':
            _bom_changes_update()         # the change log of the IP BOMs (what changed, revision after revision)
    except Exception as e:
        print(f'--> WARNING: BOM change log failed ({e}); the BOM page is written without it')
        for d in BOM_DATA:
            for x in d['ipdet']:
                x['chg'] = []
    dft_stats = None
    try:
        dft_stats = dft_summary()     # --dft_ticket: the DFT spec summary ticket (description table + journal note); --dft_sum: the dashboard page DFT_Summary.html
    except Exception as e:
        print(f'--> WARNING: DFT spec summary failed ({e})')
    bom_write_page(rel)
    safe = re.sub(r'[^a-zA-Z0-9]+', '_', sheet).strip('_')
    for i, d in enumerate(BOM_DATA):
        n_bad = sum(1 for x in d['ipdet'] if bom_problems(d, x))
        entry = f'{safe}_BOM_{i}'
        issue_sum_dict[entry] = {'ID': '-',
                                 'Subject': f'<a href="{outdir}/{BOM_PAGE}#proj{i}" class="ticket-link">{html_escape("BOM_Quality_Check" if len(BOM_DATA) == 1 else "BOM_Quality_Check - " + d["p"]["name"])} (BOM check of {len(d["ipdet"])} IPs)</a>',
                                 'Assignee': '-', 'Open': n_bad, 'Close': len(d['ipdet']) - n_bad, 'OverDueDate': 0}
        issue_group_dict.setdefault(sheet, []).append(entry)
    if dft_stats and dft_stats.get('page'):                 # a separate group "DFTSPEC" in the Summary, linking to the DFT spec dashboard (Open = IPs with a change not released yet)
        tk = lambda t: f' &middot; <a href="{base_redmine_url}/issues/{t}" target="_blank" class="ticket-link">#{t}</a>' if t else ''
        on_ = [(i, d) for i, d in enumerate(BOM_DATA) if dft_on(d['p'])]      # the projects with the DFT spec on (column DFT Sum)
        if len(on_) > 1:                                    # one line per project of the BOM sheet: the page filtered to it (#proj=) + its DFT Ticket
            for i, d in on_:
                pn = d['p']['name']
                c = dft_stats['proj'].get(pn) or {'ips': 0, 'pending': 0, 'ticket': ''}
                entry = f'{safe}_DFTSPEC_{i}'
                issue_sum_dict[entry] = {'ID': '-',
                                         'Subject': f'<a href="{outdir}/{DFT_PAGE}#proj={requests.utils.quote(pn, safe="")}" class="ticket-link">DFT_Spec_Summary - {html_escape(pn)} ({c["ips"]} IPs with a DFTSPEC file)</a>{tk(c.get("ticket"))}',
                                         'Assignee': '-', 'Open': c['pending'], 'Close': max(0, c['ips'] - c['pending']), 'OverDueDate': 0}
                issue_group_dict.setdefault('DFTSPEC', []).append(entry)
        else:
            entry = f'{safe}_DFTSPEC'
            t1 = next(iter((dft_stats.get('proj') or {}).values()), {}).get('ticket', '')
            issue_sum_dict[entry] = {'ID': '-',
                                     'Subject': f'<a href="{outdir}/{DFT_PAGE}" class="ticket-link">DFT_Spec_Summary ({dft_stats["ips"]} IPs with a DFTSPEC file)</a>{tk(t1)}',
                                     'Assignee': '-', 'Open': dft_stats['pending'], 'Close': max(0, dft_stats['ips'] - dft_stats['pending']), 'OverDueDate': 0}
            issue_group_dict.setdefault('DFTSPEC', []).append(entry)
        print(f'### DFTSPEC group added to the Summary (link to {outdir}/{DFT_PAGE}) ###')
    print(f'### BOM sheet {sheet}: {len(BOM_DATA)} project entr{"y" if len(BOM_DATA) == 1 else "ies"} added to the Summary ###')

bom_finish()

# ---- --notify: Teams messages (Workflows webhook), one per row of the Notify sheet ----
def _teams_hooks(path):
    """{name (lower case): webhook URL} from the file given with --teams_webhook_file (lines 'name=URL', # = comment). The URLs are never printed."""
    hooks = {}
    try:
        with open(os.path.expanduser(path or '')) as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    k, v = line.split('=', 1)
                    hooks[k.strip().lower()] = v.strip()
    except OSError as e:
        print(f'--> WARNING: cannot read the Teams webhook file {path} ({e})')
    return hooks

def _split_cell(s):
    """'GPU; PERI_TIMER, RT' -> ['gpu', 'peri_timer', 'rt'] (lower case, empty values dropped)."""
    return [x.strip().lower() for x in re.split(r'[;,\n]+', str(s or '')) if x.strip()]

def _dash(path=''):
    """Address of a dashboard page for the Teams messages: --dashboard_url (default: the dashboard server of the team) + the page."""
    base = (args.dashboard_url or '').strip()
    if not base:
        return ''
    if not base.lower().startswith('http'):
        base = 'http://' + base
    return base.rstrip('/') + '/' + path.lstrip('/')

def _md_escape(s):
    return re.sub(r'([\[\]*_`~<>|])', r'\\\1', str(s))

def _tb(text, wrap=True, **kw):
    d = {'type': 'TextBlock', 'text': text, 'wrap': wrap}
    d.update(kw)
    return d

_TC = {'good': 'Good', 'attention': 'Attention', 'warning': 'Warning', 'accent': 'Accent', 'emphasis': 'Default'}      # card style name -> text colour (follows the Teams theme)

def _rtb(runs, **kw):
    """RichTextBlock of coloured runs [(text, colour, {extra})]: coloured text that stays readable in the light and the dark theme."""
    d = {'type': 'RichTextBlock', 'inlines': [dict({'type': 'TextRun', 'text': t, 'color': c}, **(x or {})) for t, c, x in runs]}
    d.update(kw)
    return d

def _kpi(value, label, color='Default', style='emphasis'):
    """A number tile on a neutral background: the number and a thick line under it carry the colour (green / amber / red), then the label."""
    c = _TC.get(style, color) if style != 'emphasis' else color
    return {'type': 'Column', 'width': 'stretch', 'items': [{'type': 'Container', 'style': 'emphasis', 'roundedCorners': True, 'items': [
        _tb(str(value), wrap=False, size='ExtraLarge', weight='Bolder', color=c, horizontalAlignment='Center'),
        _rtb([('━' * 6, c, {'weight': 'Bolder'})], horizontalAlignment='Center', spacing='None'),
        _tb(label, size='Small', horizontalAlignment='Center', spacing='Small', isSubtle=True)]}]}

def _teams_card(title, subtitle, kpis, blocks, actions, banner=None):
    """Title, optional one-sentence status banner (coloured bar + bold text), number tiles, the blocks, then buttons. Neutral backgrounds, coloured text only."""
    # the same icon at the top of every card; the title loses a leading emoji (the icon takes its place)
    texts = [_tb(re.sub(r'^[^\w]+', '', title) or title, size='ExtraLarge', weight='Bolder', wrap=False, color='Accent')]      # Accent = the blue of the dashboard
    if subtitle:
        texts.append(_tb(subtitle, size='Small', isSubtle=True, spacing='None'))
    head = {'type': 'ColumnSet', 'columns': [{'type': 'Column', 'width': 'auto', 'verticalContentAlignment': 'Center', 'items': [{'type': 'Image', 'url': _TEAMS_LOGO, 'width': '40px', 'height': '40px'}]},
                                             {'type': 'Column', 'width': 'stretch', 'verticalContentAlignment': 'Center', 'items': texts}]}
    body = [head]
    if banner:                                              # (text, style): one sentence that tells at once how things are
        c = _TC.get(banner[1], 'Default')
        body.append({'type': 'Container', 'style': 'emphasis', 'roundedCorners': True, 'spacing': 'Medium', 'items': [{'type': 'ColumnSet', 'columns': [
            {'type': 'Column', 'width': 'auto', 'verticalContentAlignment': 'Center', 'items': [_rtb([('██', c, None)])]},
            {'type': 'Column', 'width': 'stretch', 'verticalContentAlignment': 'Center', 'items': [_tb(banner[0], weight='Bolder', color=c)]}]}]})
    if kpis:
        body.append({'type': 'ColumnSet', 'spacing': 'Medium', 'columns': [_kpi(*k) for k in kpis]})
    body += blocks
    content = {'$schema': 'http://adaptivecards.io/schemas/adaptive-card.json', 'type': 'AdaptiveCard', 'version': '1.5', 'body': body,
               'msteams': {'width': 'Full'}}
    acts = [{'type': 'Action.OpenUrl', 'title': t, 'url': u, 'style': 'positive' if i == 0 else 'default'} for i, (t, u) in enumerate(actions or []) if u]
    if acts:
        content['actions'] = acts
    return {'type': 'message', 'attachments': [{'contentType': 'application/vnd.microsoft.card.adaptive', 'contentUrl': None, 'content': content}]}

def _ticket_row(t):
    """One ticket: link | subject | when (red 'Nd late' / amber 'in Nd')."""
    try:
        delta = (date.fromisoformat(t['due']) - date.today()).days
    except (ValueError, TypeError, KeyError):
        delta = 0
    when = f'{-delta}d late' if delta < 0 else ('today' if delta == 0 else f'in {delta}d')
    dot = '\U0001F534' if delta < 0 else '\U0001F7E0'                 # red / orange dot: recognised at a glance
    return {'type': 'ColumnSet', 'spacing': 'Small', 'columns': [
        {'type': 'Column', 'width': 'auto', 'items': [_tb(f'{dot} [#{t["id"]}]({t["url"]})', wrap=False, size='Small')]},
        {'type': 'Column', 'width': 'stretch', 'items': [_tb(_md_escape(t.get('subject', ''))[:85], size='Small')]},
        {'type': 'Column', 'width': 'auto', 'items': [_tb(when, wrap=False, size='Small', weight='Bolder', color='Attention' if delta < 0 else 'Warning',
                                                          horizontalAlignment='Right')]}]}

def _digest_card(row):
    """Open tickets that are overdue or due within `Days` (default 7), per assignee. Filters of the row: Sheet (names, ; separated), Hierarchy, Team, Assignee (part of the name)."""
    def cell(k):
        v = row.get(k)
        return '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    days = int(float(cell('days') or 7))
    cap = int(float(cell('max') or 5))                       # tickets listed per category (person / team / hierarchy ...); every category is shown
    sheets = {s.strip().lower() for s in re.split(r'[;,]', cell('sheet')) if s.strip()}
    hier = _split_cell(cell('hierarchy'))                    # each of these filters takes several values separated by ; or ,  (a ticket matches when ANY value fits)
    team = _split_cell(cell('team'))
    who = _split_cell(cell('assignee'))
    for sh, rows in sheet_rows.items():                       # hierarchy / function team of the tickets of the bug, IP release and Jira sheets
        for tid, r in rows.items():
            t = ticket_index.get(str(tid))
            if t:
                t['hier'] = sorted(set(t.get('hier', [])) | set(r.get('hiers') or []))
                t['team'] = sorted(set(t.get('team', [])) | set(row_teams(r)))
    today_s = date.today().isoformat()
    soon_s = (date.today() + timedelta(days=days)).isoformat()
    base = [t for t in ticket_index.values()                  # every ticket of the filters of the row (open and closed): the progress bars; tix = the open ones
            if (not sheets or any(s.lower() in sheets for s in t['sheets']))
            and (not who or any(w in str(t.get('assignee', '')).lower() for w in who))
            and (not hier or any(h in [x.lower() for x in t.get('hier', [])] for h in hier))
            and (not team or any(tm in x.lower() for tm in team for x in t.get('team', [])))]
    tix = [t for t in base if not t.get('closed')]
    overdue = sorted((t for t in tix if t.get('due') and t['due'] < today_s), key=lambda t: t['due'])
    soon = sorted((t for t in tix if t.get('due') and today_s <= t['due'] <= soon_s), key=lambda t: t['due'])
    # the card is summed by what the row filters on: Assignee filled -> by assignee, else Team filled -> by team, else Hierarchy filled or nothing filled -> by hierarchy
    # (the optional column "Group by" = hierarchy | team | assignee | sheet decides instead)
    gb = (cell('group by') or cell('groupby')).lower()
    gb = {'person': 'assignee', 'group': 'sheet'}.get(gb, gb)
    if gb not in ('hierarchy', 'team', 'assignee', 'sheet'):
        gb = 'assignee' if who else ('team' if team else 'hierarchy')

    def gkeys(t):
        if gb == 'assignee':
            return [t.get('assignee') or 'Unassigned']
        if gb == 'team':
            tms = [x for x in t.get('team', []) if x != 'UNKNOWN']
            if team:
                tms = [x for x in tms if any(f in x.lower() for f in team)]
            return tms or ['(no team)']
        if gb == 'sheet':
            return t.get('sheets') or ['-']
        hs = t.get('hier', [])
        if hier:
            hs = [h for h in hs if h.lower() in hier]
        return hs or ['(no hierarchy)']
    by = {}
    for kind, lst in (('o', overdue), ('s', soon)):
        for t in lst:
            for k in gkeys(t):
                by.setdefault(k, {'o': [], 's': []})[kind].append(t)
    gicon = {'assignee': '\U0001F464', 'team': '\U0001F465', 'hierarchy': '\U0001F9E9', 'sheet': '\U0001F4C1'}[gb]
    cstat = {}                                                  # category -> [closed, open (not late), overdue] of ALL its tickets: the stacked bar of the dashboard group headers
    allstat = [0, 0, 0]
    for t in base:
        late = (not t.get('closed')) and bool(t.get('due')) and t['due'] < today_s
        i3 = 0 if t.get('closed') else (2 if late else 1)
        allstat[i3] += 1
        for k in gkeys(t):
            cstat.setdefault(k, [0, 0, 0])[i3] += 1

    def stack_row(label, st, label_w='10px'):
        tot_ = sum(st) or 1
        return _bar_row(label, [(st[0], 'good'), (st[1], 'warning'), (st[2], 'attention')], f'{round(100 * st[0] / tot_)}% closed', label_w=label_w)
    kpis = [(len(tix), 'open tickets', 'Default', 'emphasis'), (len(overdue), 'overdue', 'Default', 'attention' if overdue else 'good'),
            (len(soon), f'due in {days} days', 'Default', 'warning' if soon else 'good')]
    banner = ((f'\U0001F534  {len(overdue)} ticket{"s" if len(overdue) != 1 else ""} overdue - please update or re-plan', 'attention') if overdue else
              ((f'\U0001F7E0  {len(soon)} ticket{"s" if len(soon) != 1 else ""} due in the next {days} days', 'warning') if soon else
               ('\U0001F7E2  Nothing is overdue or due soon', 'good')))
    # EVERY category (person / team / hierarchy / sheet) that has tickets is shown; `Max` limits the tickets listed under each category
    order = sorted(by.items(), key=lambda kv: (-len(kv[1]['o']), -len(kv[1]['s']), kv[0]))
    scope = ', '.join(x for x in (cell('sheet'), cell('hierarchy'), cell('team'), cell('assignee')) if x)
    import hashlib
    _NOTIFY_META.update(count=len(overdue) + len(soon),         # for the Min / Only on change columns of the Notify sheet
                        sig=hashlib.md5((gb + '|' + '|'.join(sorted(t['id'] for t in overdue + soon))).encode('utf-8')).hexdigest())

    def make(percat, ncat):
        blocks = [stack_row('All tickets', allstat, label_w='90px'),
                  _tb(f'\U0001F7E2 closed {allstat[0]}   \U0001F7E0 open {allstat[1]}   \U0001F534 overdue {allstat[2]}', size='Small', isSubtle=True, spacing='None')]
        for name, d in order[:ncat]:
            mine = (d['o'] + d['s'])
            take = mine[:percat]
            no, ns = len(d['o']), len(d['s'])
            blocks.append({'type': 'Container', 'style': 'emphasis', 'roundedCorners': True, 'spacing': 'Medium', 'items': [{'type': 'ColumnSet', 'columns': [
                {'type': 'Column', 'width': 'stretch', 'items': [_tb(gicon + '  ' + _md_escape(name), wrap=False, weight='Bolder')]},
                {'type': 'Column', 'width': 'auto', 'items': [_tb(f'{no} overdue' + (f'  |  {ns} due soon' if ns else ''), wrap=False, size='Small', weight='Bolder',
                                                                  color='Attention' if no else 'Warning')]}]}]})
            if name in cstat:
                blocks.append(stack_row('', cstat[name]))          # closed (green) / open (amber) / overdue (red) of the whole category, like its header on the dashboard
            blocks += [_ticket_row(t) for t in take]
            if len(mine) > len(take):
                blocks.append(_tb(f'+ {len(mine) - len(take)} more tickets of {_md_escape(name)}: see the dashboard', size='Small', isSubtle=True, spacing='None'))
        if ncat < len(order):
            blocks.append(_tb(f'+ {len(order) - ncat} more {gb} groups are not shown (the Teams card has a size limit): see the dashboard.', size='Small', isSubtle=True, separator=True, spacing='Medium'))
        elif percat < cap:
            blocks.append(_tb(f'The list was shortened to {percat} ticket(s) per group to fit the Teams card size limit.', size='Small', isSubtle=True, spacing='Medium'))
        return blocks
    percat, ncat = cap, len(order)
    while True:                                                 # a Teams card may not exceed about 28 KB: shorten the lists, then the number of groups, until it fits
        card = _teams_card(f'\U0001F4CB  Ticket digest  -  {date.today().isoformat()}', (scope or 'all sheets') + f'  |  by {gb}', kpis, make(percat, ncat),
                           [('Open the dashboard', _dash('Summary.html')), ('All overdue tickets', _dash('output/Tickets.html#assignee&chip=overdue'))], banner)
        if len(json.dumps(card)) <= 26000:
            return card
        if percat > 0:
            percat -= 1
        elif ncat > 1:
            ncat = max(1, int(ncat * 0.8))
        else:
            return card

def _bar_row(label, parts, tail, label_w='100px', extra=None, cells=28, tail_w='78px'):
    """A row with a real coloured bar: label | bar made of coloured segments [(count, style)] | tail text | optional extra columns. Styles: good, attention, warning, accent."""
    total = sum(n for n, _ in parts) or 1
    # a bar of `cells` blocks (28): each part gets its share (largest remainder), at least 1 when it is not zero
    raw = [n * cells / total for n, _ in parts]
    ks = [int(x) for x in raw]
    for i, (n, _) in enumerate(parts):
        if n > 0 and ks[i] == 0:
            ks[i] = 1
    diff = cells - sum(ks)
    order = sorted(range(len(parts)), key=lambda i: -(raw[i] - int(raw[i])))
    while diff > 0:
        for i in order:
            if diff > 0 and parts[i][0] > 0:
                ks[i] += 1
                diff -= 1
    while diff < 0:
        i = max(range(len(ks)), key=lambda j: ks[j])
        ks[i] -= 1
        diff += 1
    mono = {'fontType': 'Monospace', 'size': 'Small'}
    runs = [('█' * k, _TC.get(st, 'Default'), mono) for k, (n, st) in zip(ks, parts) if k > 0]
    return {'type': 'ColumnSet', 'spacing': 'Small', 'columns': [
        {'type': 'Column', 'width': label_w, 'verticalContentAlignment': 'Center', 'items': [_tb(label, wrap=False, size='Small', weight='Bolder')]},
        {'type': 'Column', 'width': 'stretch', 'verticalContentAlignment': 'Center', 'items': [_rtb(runs)]},
        {'type': 'Column', 'width': tail_w, 'verticalContentAlignment': 'Center', 'items': [_tb(tail, wrap=False, size='Small', horizontalAlignment='Right', isSubtle=True)]}] + list(extra or [])}

def _bom_card(row):
    """Result of the --bom_sum check of this run: number tiles, the kinds of problems, and one coloured bar per hierarchy (worst first)."""
    def cell(k):
        v = row.get(k)
        return '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    cap = int(float(cell('max') or 0))                        # IPs with a problem listed under each category (0 = only the bars); every category is shown
    hier, team = _split_cell(cell('hierarchy')), _split_cell(cell('team'))       # optional filters: hierarchies (exact) and function teams (part of the name); several values separated by ; or ,
    ips = []
    for d in BOM_DATA:
        dd = dict(d, ipdet=[x for x in d['ipdet'] if (not hier or x['hier'].lower() in hier)
                            and (not team or any(tm in t.lower() for tm in team for t in mod_team.get(x['m'], [])))])
        ips += [(x, bom_problems(dd, x)) for x in dd['ipdet']]
    blocks = []
    if not BOM_DATA or not ips:
        blocks.append(_tb('No BOM check in this run (use --bom_sum).' if not BOM_DATA else 'No IP matches the filters of this row.'))
        return _teams_card(f'BOM check - {date.today().isoformat()}', cell('hierarchy') or 'all hierarchies', [], blocks, [('Open the dashboard', _dash('Summary.html'))])
    total = len(ips)
    n_bad = sum(1 for _, p in ips if p)
    kpis = [(total - n_bad, 'IPs fully OK', 'Default', 'good'), (n_bad, 'IPs with a problem', 'Default', 'attention' if n_bad else 'good'), (total, 'IPs checked', 'Default', 'emphasis')]
    pct_ok = round(100.0 * (total - n_bad) / total)
    banner = ((f'\U0001F534  Only {pct_ok}% of the IPs pass every BOM check - {n_bad} need attention', 'attention') if (n_bad and pct_ok < 50) else
              ((f'\U0001F7E0  {pct_ok}% of the IPs pass every BOM check - {n_bad} need attention', 'warning') if n_bad else
               ('\U0001F7E2  Every IP passes the BOM checks', 'good')))
    cnt = {c: 0 for c, _ in BOM_CATS}
    for _, p in ips:
        cnt[bom_cat(p)] += 1
    icon = {'OK': '\U0001F7E2', 'No IP BOM': '\U0001F534', 'Not in hier BOM': '\U0001F7E0', 'Older than IP BOM': '\U0001F7E1',
            'File problems': '\U0001F7E3', 'Revision mismatch': '\U0001F535', 'No release ticket': '\U0001F7E4'}
    blocks.append(_tb('What is wrong', weight='Bolder', separator=True, spacing='Medium'))
    for c, _ in BOM_CATS:
        if c != 'OK' and cnt[c]:
            blocks.append({'type': 'ColumnSet', 'spacing': 'None', 'columns': [
                {'type': 'Column', 'width': 'stretch', 'items': [_tb(f'{icon[c]}  {c}', wrap=False, size='Small')]},
                {'type': 'Column', 'width': 'auto', 'items': [_tb(str(cnt[c]), wrap=False, size='Small', weight='Bolder', horizontalAlignment='Right')]}]})
    # the bars are summed by what the row filters on: Team filled -> by function team, else by hierarchy (also when nothing is filled);
    # the optional column "Group by" = hierarchy | team | receptionist decides instead
    gb = (cell('group by') or cell('groupby')).lower()
    gb = {'assignee': 'receptionist', 'person': 'receptionist'}.get(gb, gb)
    if gb not in ('hierarchy', 'team', 'receptionist'):
        gb = 'team' if team else 'hierarchy'

    def bkeys(x):
        if gb == 'team':
            tms = mod_team.get(x['m'], [])
            if team:
                tms = [t for t in tms if any(f in t.lower() for f in team)]
            return tms or ['(no team)']
        if gb == 'receptionist':
            return [_mod_field(x['m'], 'receptionist') or '(none)']
        return [x['hier']]
    by = {}                                                      # category -> [IPs, IPs with a problem, [(ip, problems)]]
    for x, p in ips:
        for k in bkeys(x):
            e = by.setdefault(k, [0, 0, []])
            e[0] += 1
            if p:
                e[1] += 1
                e[2].append((x, p))
    worst = sorted(by.items(), key=lambda kv: (-(kv[1][1]), kv[0]))
    scope = ', '.join(x for x in (cell('hierarchy'), cell('team')) if x)
    gname = 'function team' if gb == 'team' else gb
    import hashlib
    _NOTIFY_META.update(count=n_bad,                              # for the Min / Only on change columns of the Notify sheet
                        sig=hashlib.md5((gb + '|' + ';'.join(sorted(f'{x["m"]}:{bom_cat(p)}' for x, p in ips if p))).encode('utf-8')).hexdigest())
    base = list(blocks)
    # EVERY category (hierarchy / team / receptionist) is shown as a bar; `Max` = how many IPs with a problem are listed under each bar (default 0 = bars only)

    def make(percat, ncat):
        out = list(base)
        out.append(_tb(f'By {gname} (most problems first)', weight='Bolder', separator=True, spacing='Medium'))
        for h, (n, b, lst) in worst[:ncat]:
            out.append(_bar_row(h[:22], [(n - b, 'good'), (b, 'attention')], f'{n - b}/{n} OK', label_w='150px'))
            for x, p in lst[:percat]:
                out.append({'type': 'ColumnSet', 'spacing': 'None', 'columns': [
                    {'type': 'Column', 'width': 'auto', 'items': [_tb('   ' + x['m'], wrap=False, size='Small', fontType='Monospace', isSubtle=True)]},
                    {'type': 'Column', 'width': 'stretch', 'items': [_tb(_md_escape(p[0])[:60], wrap=False, size='Small', color='Attention', horizontalAlignment='Right')]}]})
            if percat and len(lst) > percat:
                out.append(_tb(f'   + {len(lst) - percat} more IPs of {_md_escape(h)}: see the BOM page', size='Small', isSubtle=True, spacing='None'))
        if ncat < len(worst):
            out.append(_tb(f'+ {len(worst) - ncat} more {gname} categories are not shown (the Teams card has a size limit): see the BOM page.', size='Small', isSubtle=True, spacing='Small'))
        elif percat < cap:
            out.append(_tb(f'The lists were shortened to {percat} IP(s) per {gname} to fit the Teams card size limit.', size='Small', isSubtle=True, spacing='Small'))
        return out
    percat, ncat = cap, len(worst)
    while True:                                                   # a Teams card may not exceed about 28 KB: shorten the lists, then the number of categories, until it fits
        card = _teams_card(f'\U0001F9E9  BOM check  -  {date.today().isoformat()}', (scope or 'all IPs') + f'  |  by {gname}', kpis, make(percat, ncat),
                           [('Open the BOM page', _dash(outdir + '/' + BOM_PAGE)), ('Open the dashboard', _dash('Summary.html'))], banner)
        if len(json.dumps(card)) <= 26000:
            return card
        if percat > 0:
            percat -= 1
        elif ncat > 1:
            ncat = max(1, int(ncat * 0.8))
        else:
            return card

def _iprelease_card(row):
    """Report 'iprelease' of the Notify sheet: the state of the IP release tickets of the --ip_release_sum sheets, like the hierarchy table of the dashboard: number tiles
    (tickets / open / closed / overdue / rejected / no SOCTAG / bad SOCTAG), a bar per hierarchy (team / assignee) with its counts, and (Max) the tickets that still need a
    SOCTAG or have a wrong one. Rejected tickets (aborted / stopped) are counted on their own and never asked for a SOCTAG."""
    def cell(k):
        v = row.get(k)
        return '' if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    cap = int(float(cell('max') or 0))                         # tickets listed under each bar that need a SOCTAG (0 = bars only)
    hier, team, asg, want = _split_cell(cell('hierarchy')), _split_cell(cell('team')), _split_cell(cell('assignee')), _split_cell(cell('sheet'))
    sheets = [s_ for s_ in ip_sheets if not want or s_.lower() in want]
    ents = {}                                                  # ticket id -> (row, closed, overdue): a ticket listed under several hierarchies is counted once in the tiles
    for s_ in sheets:
        for tid, r in sheet_rows.get(s_, {}).items():
            if hier and not any(h.lower() in hier for h in (r.get('hiers') or [])):
                continue
            if team and not any(f in t.lower() for f in team for t in row_teams(r)):
                continue
            if asg and not any(f in str(r.get('assignee') or '').lower() for f in asg):
                continue
            ents.setdefault(str(tid), (r,) + tuple(sheet_unique.get(s_, {}).get(tid, (False, False))))
    if not ents:
        return _teams_card(f'IP release - {date.today().isoformat()}', cell('hierarchy') or 'all hierarchies', [],
                           [_tb('No IP release ticket in this run (use --ip_release_sum), or none matches the filters of this row.')], [('Open the dashboard', _dash('Summary.html'))])
    n_tot = len(ents)
    n_close = sum(1 for e in ents.values() if e[1])
    n_open = n_tot - n_close
    n_over = sum(1 for e in ents.values() if not e[1] and e[2])
    n_rej = sum(1 for e in ents.values() if row_rejected(e[0]))
    n_ns = sum(1 for e in ents.values() if row_nosoc(e[0]))
    n_bs = sum(1 for e in ents.values() if row_badsoc(e[0]))
    # two rows of tiles (4 + 3): seven tiles in one row are too narrow for their labels
    kpis = [(n_tot, 'Tickets', 'Default', 'emphasis'), (n_open, 'Open', 'Default', 'warning' if n_open else 'good'),
            (n_close, 'Closed', 'Default', 'good'), (n_over, 'Overdue', 'Default', 'attention' if n_over else 'good')]
    kpis2 = {'type': 'ColumnSet', 'spacing': 'Small', 'columns': [_kpi(*k) for k in (
        (n_rej, 'Rejected', 'Default', 'attention' if n_rej else 'emphasis'),
        (n_ns, 'No SOCTAG', 'Default', 'warning' if n_ns else 'good'), (n_bs, 'Bad SOCTAG', 'Default', 'attention' if n_bs else 'good'))]}
    if n_bs or n_ns:
        banner = (f'\U0001F7E0  {n_ns} release ticket(s) without a SOCTAG' + (f', {n_bs} with a wrong format (must be SOCRTL_x.y.z)' if n_bs else '') + ' - please fill / fix it', 'attention' if n_bs else 'warning')
    elif n_over:
        banner = (f'\U0001F7E0  {n_over} release ticket(s) are overdue', 'warning')
    else:
        banner = ('\U0001F7E2  Every release ticket has a valid SOCTAG and none is overdue', 'good')
    gb = (cell('group by') or cell('groupby')).lower()
    gb = {'person': 'assignee', 'receptionist': 'assignee'}.get(gb, gb)
    if gb not in ('hierarchy', 'team', 'assignee'):
        gb = 'assignee' if asg else ('team' if team else 'hierarchy')

    def keys(r):
        if gb == 'team':
            tms = row_teams(r)
            return [t for t in tms if any(f in t.lower() for f in team)] if team else tms
        if gb == 'assignee':
            return [str(r.get('assignee') or 'Unassigned')]
        hs = [h for h in (r.get('hiers') or [])]
        return [h for h in hs if h.lower() in hier] if hier else (hs or ['(no hierarchy)'])
    by = {}
    for tid, (r, cl, od) in ents.items():
        for k in keys(r):
            e = by.setdefault(k, {'n': 0, 'c': 0, 'o': 0, 'v': 0, 'r': 0, 'ns': 0, 'bs': 0, 'need': []})
            e['n'] += 1
            e['c'] += 1 if cl else 0
            e['o'] += 0 if cl else 1
            e['v'] += 1 if (not cl and od) else 0
            e['r'] += 1 if row_rejected(r) else 0
            if row_nosoc(r) or row_badsoc(r):
                e['ns'] += 1 if row_nosoc(r) else 0
                e['bs'] += 1 if row_badsoc(r) else 0
                e['need'].append((tid, r))
    if gb == 'hierarchy' and not hier and not team and not asg and cell('all hierarchies').lower() in ('yes', 'y', 'true', '1'):      # column "All hierarchies" = yes: every known hierarchy is listed, also those without an IP release ticket (all zero)
        have = {hier_nkey(k) for k in by}
        for nk, nm in sorted(known_hiers().items(), key=lambda kv: kv[1]):
            if nk not in have:
                by[nm] = {'n': 0, 'c': 0, 'o': 0, 'v': 0, 'r': 0, 'ns': 0, 'bs': 0, 'need': []}
    worst = sorted(by.items(), key=lambda kv: (-(kv[1]['ns'] + kv[1]['bs'] + kv[1]['v']), -kv[1]['n'], kv[0]))
    gname = 'function team' if gb == 'team' else gb
    import hashlib
    _NOTIFY_META.update(count=n_ns + n_bs + n_over,
                        sig=hashlib.md5((gb + '|' + ';'.join(sorted(f'{t}:{e[0].get("status")}:{int(e[1])}:{int(row_nosoc(e[0]))}{int(row_badsoc(e[0]))}' for t, e in ents.items()))).encode('utf-8')).hexdigest())

    # ---- the card: tiles, then ONE fixed-width text line per group (simple, compact, always aligned): every group is kept, what does not fit continues in a further message ----
    scope = ', '.join(x for x in (cell('hierarchy'), cell('team'), cell('assignee')) if x)
    LIMIT = 26000                                                 # a Teams card may not exceed about 28 KB (counted the way the flow counts it, see _card_len)
    title = cell('title') or 'IP Release Digest'                  # optional column "Title" of the Notify sheet
    MONO = {'fontType': 'Monospace', 'size': 'Small'}
    LW, BW = 14, 16                                                # name and bar width in characters
    NB = chr(160)                                                  # padding with non-breaking spaces: ordinary spaces are squeezed together by the card renderer

    def _runs(parts):
        """[(text, colour, bold)] -> merged TextRuns of the same colour (fewer runs = smaller card)."""
        merged = []
        for t, c, b in parts:
            if merged and merged[-1][1] == c and merged[-1][2] == b:
                merged[-1][0] += t
            else:
                merged.append([t, c, b])
        return [(t, c, dict(MONO, **({'weight': 'Bolder'} if b else {}))) for t, c, b in merged]

    def bar_chars(e):
        segs = [(e['c'], 'Good'), (e['o'] - e['v'], 'Warning'), (e['v'], 'Attention')]          # closed green | open amber | overdue red
        tot = sum(n for n, _ in segs) or 1
        ks = [int(n * BW / tot) for n, _ in segs]
        for i, (n, _) in enumerate(segs):
            if n > 0 and ks[i] == 0:
                ks[i] = 1
        while sum(ks) > BW:
            ks[max(range(3), key=lambda j: ks[j])] -= 1
        while sum(ks) < BW:                                        # the rounding rest goes to the biggest part
            ks[max(range(3), key=lambda j: segs[j][0])] += 1
        return [('█' * k, c, False) for k, (n, c) in zip(ks, segs) if k > 0]

    def num(v, w, col='Default'):
        s = str(v) if v else '·'
        return [(NB * max(0, w - len(s)), 'Default', False), (s, col if v else 'Default', bool(v))]

    def line(label, e, closed_txt, bold_label=True):
        return ([(label[:LW].ljust(LW + 1).replace(' ', NB), 'Default', bold_label)] + bar_chars(e) + [(NB, 'Default', False), (closed_txt.rjust(7).replace(' ', NB), 'Default', False)] +
                num(e['o'], 6) + num(e['v'], 6, 'Attention') + num(e['r'], 6, 'Attention') + num(e['ns'], 7, 'Warning') + num(e['bs'], 5, 'Attention'))

    def make(percat, groups, first=True, last=True):
        head = [((gname.capitalize()[:LW].ljust(LW + 1) + 'Progress'.ljust(BW + 1) + 'Closed'.rjust(7) + 'Open'.rjust(6) + 'Late'.rjust(6) + 'Rej.'.rjust(6) + 'NoTag'.rjust(7) + 'Bad'.rjust(5)).replace(' ', NB), 'Default', True)]
        out = ([kpis2] if first else []) + [_tb(f'By {gname} (most to fix first)' if first else f'By {gname} (continued)', weight='Bolder', separator=True, spacing='Medium'),
                                            _rtb(_runs(head), spacing='Small')]
        for k, e in groups:
            out.append(_rtb(_runs(line(k, e, f'{e["c"]}/{e["n"]}')), spacing='None' if out[-1].get('type') == 'RichTextBlock' else 'Small'))
            for tid, r in e['need'][:percat]:
                tag, col = ('bad SOCTAG', 'Attention') if row_badsoc(r) else ('no SOCTAG', 'Warning')
                url = r.get('url') or f'{base_redmine_url}/issues/{tid}'
                out.append({'type': 'ColumnSet', 'spacing': 'None', 'columns': [
                    {'type': 'Column', 'width': 'auto', 'items': [_tb(f'   [#{tid}]({url})', wrap=False, size='Small')]},
                    {'type': 'Column', 'width': 'stretch', 'items': [_tb(_md_escape(str(r.get('subject', '')))[:60] + ' - ' + _md_escape(str(r.get('assignee') or '')), wrap=False, size='Small', isSubtle=True)]},
                    {'type': 'Column', 'width': 'auto', 'items': [_tb(tag, wrap=False, size='Small', color=col, horizontalAlignment='Right')]}]})
            if percat and len(e['need']) > percat:
                out.append(_tb(f'   + {len(e["need"]) - percat} more of {_md_escape(k)}: see the dashboard', size='Small', isSubtle=True, spacing='None'))
        if last:
            tot_e = {'c': n_close, 'o': n_open, 'v': n_over, 'n': n_tot, 'r': n_rej, 'ns': n_ns, 'bs': n_bs}
            out.append(_rtb(_runs(line('TOTAL', tot_e, f'{n_close}/{n_tot}')), spacing='Small', separator=True))          # same widths as the rows: always aligned with the table
            if percat < cap:
                out.append(_tb(f'The ticket lists were shortened to {percat} per {gname} to fit the Teams card size limit.', size='Small', isSubtle=True, spacing='Small'))
            out.append(_tb('Late = overdue  ·  Rej. = rejected (aborted / stopped)  ·  NoTag = no SOCTAG  ·  Bad = SOCTAG not SOCRTL_x.y.z', size='Small', isSubtle=True, spacing='Medium', separator=True))
        return out

    def build(percat, groups, first=True, last=True, part=0, nparts=0):
        mark = f' ({part}/{nparts})' if nparts > 1 else ''
        return _teams_card(f'{title}  -  {date.today().isoformat()}{mark}', (scope or ', '.join(sheets) or 'all IP release sheets') + f'  |  by {gname}',
                           kpis if first else [], make(percat, groups, first, last), [('Open the dashboard', _dash('Summary.html'))] if last else [], banner if first else None)
    for pc in range(cap, -1, -1):                                 # 1. everything in ONE card: shorten the ticket lists until it fits
        card = build(pc, worst)
        if _card_len(card) <= LIMIT:
            return card
    chunks, cur = [], []                                          # 2. still too big: ALL groups are kept, the card is continued in further messages
    for g in worst:
        if cur and _card_len(build(0, cur + [g], not chunks, False)) > LIMIT:
            chunks.append(cur)
            cur = [g]
        else:
            cur.append(g)
    chunks.append(cur)
    cards = [build(0, ch, i == 0, i == len(chunks) - 1, i + 1, len(chunks)) for i, ch in enumerate(chunks)]
    _NOTIFY_META['more'] = cards[1:]                              # sent right after the first card
    return cards[0]


_TEAMS_LOGO = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAACQAAAAkCAYAAADhAJiYAAAAAXNSR0IArs4c6QAAAARnQU1BAACxjwv8YQUAAAAJcEhZcwAADsMAAA7DAcdvqGQAAAEHSURBVFhH7Zc9CsIwGIY7ioKbVK1af47gBQQd3Dt4B2fBVRAcxdXRwckj6OgN6jn0CLGvU7Vpv+ZLhSgZng4fyfs+hFBax/X8kdvwV6bg4FFv+sIUWEKd7YE9o2AJ9cM7e0ZhhSh+S8ibBqK93CRAEXcGkCvrA5lC2IzQokGurA/kEmqdrqK23muDnEKEEFYaTrRBjhXKQkmoezy/Fn8yCB8JofJ4JirBnATr4vuQgzxZD/rfhGSknRDKqosdCdbF9ymdkAwrFGGukMql1hGylzqOFaLQEvrpNzUXpROSYYUicgkZ98WYRHYx8840hIz760gDRdwZhRWi+A+h3uXGnlGwhL6HL56YvVNWD0su1wAAAABJRU5ErkJggg==')      # 36x36 icon of the card header

_JSON_HDR = {'Content-Type': 'application/json'}      # exactly what requests sent with json=card before (the body is UTF-8 JSON)

def _card_bytes(card):
    """The card as it is posted: compact JSON with the characters written as they are (a bar block is 3 bytes, not the 6 of \\u2588): about a third smaller, so more fits in the 28 KB of a Teams card."""
    return json.dumps(card, separators=(',', ':'), ensure_ascii=False).encode('utf-8')

def _card_len(card):
    """The size of a card as the Teams Workflow counts it: its JSON text is carried as a string inside the flow, so every double quote costs one more byte (backslash + quote).
    A card of 26.9 KB (32.4 KB counted this way) was refused with RequestEntityTooLarge (HTTP 413) by the step 'Post card'; the limit is about 28 KB."""
    b = _card_bytes(card)
    return len(b) + b.count(b'"')

def _mask_url(u):
    """What a webhook URL looks like without showing its secret: host start, the names of the query parameters, the length of sig."""
    from urllib.parse import urlparse, parse_qs
    try:
        p = urlparse(u)
        qs = parse_qs(p.query, keep_blank_values=True)
        params = ', '.join(f'{k}({len(v[0])} chars)' if k == 'sig' else k for k, v in qs.items())
        return f'{p.scheme}://{p.netloc[:14]}...{p.netloc[-20:]} | path {len(p.path)} chars | params: {params or "NONE"} | total {len(u)} chars'
    except Exception:
        return f'(not a valid URL, {len(u)} chars)'

NOTIFY_STATE = 'notify_state.json'       # {rule name (lower case): {"last": "2026-11-14T09:05", "sig": "..."}} in the data folder: when each rule last sent, and what it said
_NOTIFY_META = {}                         # set by the card builders: {'count': items of the card, 'sig': fingerprint of its content}
_WD = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}

def _load_nstate():
    try:
        with open(NOTIFY_STATE) as fh:
            return json.load(fh)
    except Exception:
        return {}

def _save_nstate(st):
    try:
        with open(NOTIFY_STATE + '.tmp', 'w') as fh:
            json.dump(st, fh, indent=1, sort_keys=True)
        os.replace(NOTIFY_STATE + '.tmp', NOTIFY_STATE)
    except OSError as e:
        print(f'--> WARNING: cannot save {NOTIFY_STATE} ({e}): the frequency of the messages cannot be remembered')

def _freq_days(spec):
    """'mon-fri' / 'mon;thu' / 'mon thu' -> {0..6} (Monday = 0); None when spec is not a list of days."""
    out = set()
    for tok in re.split(r'[;,\s]+', spec.strip()):
        if not tok:
            continue
        m = re.match(r'^([a-z]{3})[a-z]*(?:-([a-z]{3})[a-z]*)?$', tok)
        if not m or m.group(1) not in _WD or (m.group(2) and m.group(2) not in _WD):
            return None
        a = _WD[m.group(1)]
        b = _WD[m.group(2)] if m.group(2) else a
        d = a
        while True:
            out.add(d)
            if d == b:
                break
            d = (d + 1) % 7
    return out or None

def _parse_time(at):
    """(hour, minute) of a Time cell, or None. Accepts 13:00, 13:00:00 (Excel turns a typed 13:00 into a time value that is read as 13:00:00), 1:00 PM, 9am,
    and the number Excel keeps inside (0.5416 = 13:00)."""
    s = str(at or '').strip()
    m = re.match(r'^(\d{1,2})(?::(\d{2}))?(?::\d{2})?\s*([ap]m)?$', s, re.I)
    if m and (m.group(2) is not None or m.group(3)):
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or '').lower()
        if ap == 'pm' and h < 12:
            h += 12
        if ap == 'am' and h == 12:
            h = 0
        return (h, mi) if h < 24 and mi < 60 else None
    try:
        f = float(s)
        if 0 <= f < 1:
            tot = round(f * 1440)
            return (tot // 60 % 24, tot % 60)
    except ValueError:
        pass
    return None

def _freq_due(freq, at, last, now):
    """(due, why) for the Frequency / Time cells of a Notify row. last = ISO time of the last message of this rule (or ''), now = datetime.
    Frequency: empty / every run | daily | weekdays | weekly | weekly mon | mon-fri | mon;thu | monthly | monthly:15 | every 3 days | every 12 hours | every 2 weeks.
    Time (HH:MM): not before this time of the day."""
    f = re.sub(r'\s+', ' ', (freq or '').strip().lower())
    last_dt = None
    if last:
        try:
            last_dt = datetime.fromisoformat(last)
        except ValueError:
            last_dt = None
    if at:
        hm = _parse_time(at)
        if hm is None:                                           # never send at a wrong time because a Time cell was not understood
            return False, f'the Time "{at}" is not understood (write it as HH:MM, e.g. 13:00)'
        if (now.hour, now.minute) < hm:
            return False, f'it is before {hm[0]:02d}:{hm[1]:02d}'
    same_day = bool(last_dt and last_dt.date() == now.date())
    if f in ('', 'run', 'every run', 'always', 'each run'):
        return True, 'every run'
    if f == 'daily':
        return (not same_day), ('already sent today' if same_day else 'daily')
    if f in ('weekdays', 'workdays'):
        if now.weekday() >= 5:
            return False, 'weekend'
        return (not same_day), ('already sent today' if same_day else 'weekday')
    m = re.match(r'^every (\d+) ?(hour|day|week)s?$', f)
    if m:
        secs = int(m.group(1)) * {'hour': 3600, 'day': 86400, 'week': 604800}[m.group(2)]
        if not last_dt:
            return True, 'first message'
        ok = (now - last_dt).total_seconds() >= secs - 1800            # 30 minutes of tolerance: a run that starts a little early still counts
        return ok, ('due' if ok else f'last message {last_dt.strftime("%Y-%m-%d %H:%M")}, {f} not over yet')
    if f == 'weekly':
        ok = (not last_dt) or (now - last_dt).total_seconds() >= 7 * 86400 - 4 * 3600
        return ok, ('weekly' if ok else 'sent less than a week ago')
    m = re.match(r'^monthly(?::(\d{1,2}))?$', f)
    if m:
        day = int(m.group(1) or 1)
        sent_this_month = bool(last_dt and (last_dt.year, last_dt.month) == (now.year, now.month))
        ok = now.day >= day and not sent_this_month
        return ok, ('monthly' if ok else ('already sent this month' if sent_this_month else f'before day {day}'))
    days = _freq_days(f.replace('weekly', '').strip())
    if days is not None:
        if now.weekday() not in days:
            return False, 'not one of the days'
        return (not same_day), ('already sent today' if same_day else 'day of the week')
    print(f'--> WARNING: notify: the Frequency "{freq}" is not understood (daily, weekdays, weekly, mon-fri, mon;thu, monthly:15, every 3 days ...): treated as "every run"')
    return True, 'every run'

def notify_run():
    mode = args.notify.strip().lower()
    if mode not in ('test', 'yes'):
        return
    try:
        df = pd.read_excel(config_file, sheet_name=args.notify_sheet)
    except Exception as e:
        print(f'--> WARNING: --notify: cannot read the sheet "{args.notify_sheet}" of {config_file} ({e})')
        return
    hooks = None                                     # the webhook file is read only when a row has no Webhook URL of its own
    only = {x.strip().lower() for x in args.notify_only.split(',') if x.strip()}
    force = args.notify_force.strip().lower() in ('yes', 'y', 'true', '1')      # --notify_force yes: ignore Frequency / Time / Min / Only on change
    state = _load_nstate()
    now = datetime.now()
    sess = requests.Session()
    np = (args.notify_proxy or 'auto').strip()
    if np.lower() == 'no':
        sess.trust_env = False                       # direct connection: ignore http_proxy / https_proxy of the environment
    elif np.lower() != 'auto':
        sess.proxies = {'http': np, 'https': np}
    sent = 0
    for n, (_, r) in enumerate(df.iterrows(), start=1):
        row = {str(k).strip().lower(): v for k, v in r.items()}
        txt = lambda k: '' if row.get(k) is None or (isinstance(row.get(k), float) and pd.isna(row.get(k))) else str(row.get(k)).strip()
        name = txt('name') or f'row {n}'
        if txt('action').lower() == 'none' or (only and name.lower() not in only):
            continue
        typ, rep = txt('type').lower() or 'teams', txt('report').lower() or 'digest'
        # the webhook of the row: its own "Webhook" (or "URL") column; else "Target" = a URL, or the name of a line of the webhook file
        wh = txt('webhook') or txt('url') or txt('target')
        target = 'the Webhook column' if wh.lower().startswith('http') else wh.lower()
        if typ != 'teams':
            print(f'--> notify "{name}": type "{typ}" is not supported yet (only teams): skipped')
            continue
        mine = state.get(name.lower(), {})
        due, why = (True, 'forced') if force else _freq_due(txt('frequency'), txt('time'), mine.get('last', ''), now)
        if not due and mode == 'yes':
            print(f'### notify "{name}": not sent ({why}) ###')
            continue
        try:
            _NOTIFY_META.clear()
            card = (_bom_card(row) if rep == 'bom' else
                    _iprelease_card(row) if rep.replace(' ', '').replace('_', '').replace('-', '') in ('iprelease', 'ip') else _digest_card(row))
        except Exception as e:
            print(f'--> WARNING: notify "{name}": the message could not be made ({e})')
            continue
        meta = dict(_NOTIFY_META)
        try:                          # the exact card of this row is kept in a file: paste it into https://adaptivecards.io/designer or compare it with a card that works
            dump = f'notify_last_{re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_") or "card"}.json'
            with open(dump, 'wb') as fh:
                fh.write(_card_bytes(card))
            print(f'### notify "{name}": report "{rep}", card {len(_card_bytes(card))} bytes (about {_card_len(card)} counted by Teams)' + (f' + {len(meta["more"])} more message(s)' if meta.get('more') else '') + f' (saved in {dump}) ###')
        except Exception as e:
            print(f'--> notify "{name}": could not save the card file ({e})')
        skip = '' if due else f'not due: {why}'
        try:
            mn = int(float(txt('min') or 0))
        except ValueError:
            mn = 0
        if not skip and not force and mn and meta.get('count', 0) < mn:
            skip = f'only {meta.get("count", 0)} item(s) and Min is {mn}'
        if not skip and not force and txt('only on change').lower() in ('yes', 'y', 'true', '1') and mine.get('sig') and mine.get('sig') == meta.get('sig'):
            skip = 'nothing changed since the last message (Only on change)'
        if wh.lower().startswith('http'):
            url = wh
        else:
            if hooks is None:
                hooks = _teams_hooks(args.teams_webhook_file)
            url = hooks.get(target)
        if url:       # a URL pasted into Excel may carry a line break, spaces, quotes or an HTML-escaped & : clean it
            url = re.sub(r'\s+', '', url).strip('"\'<>').replace('&amp;', '&')
        if mode == 'test':
            txt_card = json.dumps(card, indent=1, ensure_ascii=False)
            print(f'### notify TEST "{name}" ({rep}): {"WOULD BE SENT" if not skip else "WOULD BE SKIPPED - " + skip}; schedule: {txt("frequency") or "every run"}'
                  f'{" at " + txt("time") if txt("time") else ""}; webhook: {_mask_url(url) if url else "MISSING"}; nothing is sent'
                  f'{"; the card continues in " + str(len(meta["more"])) + " more message(s)" if meta.get("more") else ""} ###\n'
                  f'{txt_card[:3500]}{" ..." if len(txt_card) > 3500 else ""}')
            continue
        if skip:
            print(f'### notify "{name}": not sent ({skip}) ###')
            continue
        if not url:
            print(f'--> WARNING: notify "{name}": no Webhook URL in the row and no webhook named "{target}" in {args.teams_webhook_file}: skipped')
            continue
        try:
            resp = sess.post(url, data=_card_bytes(card), headers=_JSON_HDR, timeout=30)
            print(f'### notify "{name}": HTTP {resp.status_code}{"" if resp.status_code < 300 else " " + resp.text[:200]} ###')
            for n_more, extra_card in enumerate(meta.get('more') or [], start=2):          # a long list (e.g. all hierarchies) continues in further messages
                if resp.status_code >= 300:
                    break
                time.sleep(1)
                resp = sess.post(url, data=_card_bytes(extra_card), headers=_JSON_HDR, timeout=30)
                print(f'### notify "{name}": part {n_more} HTTP {resp.status_code}{"" if resp.status_code < 300 else " " + resp.text[:200]} ###')
            if resp.status_code in (401, 403):
                print(f'--> notify "{name}": the webhook of this row as the script reads it: {_mask_url(url)}')
                print('--> A valid Workflows URL has the parameters api-version, sp, sv and sig (sig = 43 characters). If one is missing or sig is shorter, the URL was cut or changed in the '
                      'Excel cell: paste it again as plain text (format the Webhook column as Text first). If it is complete, the workflow only accepts signed-in callers: in Teams > '
                      'Workflows > the workflow > Edit, the first step (When a Teams webhook request is received) must say "Who can trigger the flow: Anyone".')
            if resp.status_code < 300:
                sent += 1
                state[name.lower()] = {'last': now.strftime('%Y-%m-%dT%H:%M'), 'sig': meta.get('sig', '')}      # remembered: the Frequency of the next runs counts from here
        except Exception as e:
            why = str(e).replace(url, '<webhook>')                   # the error text may contain the webhook URL (a secret): hide it
            why = re.sub(r'(url: )\S+', r'\1<hidden>', why)
            why = re.sub(r'(https?://)[^\s\'")]*(powerplatform|logic\.azure|office)[^\s\'")]*', r'\1<hidden>', why)
            print(f'--> WARNING: notify "{name}": sending failed ({type(e).__name__}): {why[:300]}')
            if 'Proxy' in type(e).__name__ or 'proxy' in why.lower():
                print('--> The proxy of the environment stopped it. Try  --notify_proxy no  (direct connection, like your curl test) '
                      'or  --notify_proxy http://<proxy host>:<port>  ; compare  env | grep -i proxy  in the shell and in the job')
    if mode == 'yes' and sent:
        _save_nstate(state)
    print(f'### notify: {sent} message(s) sent ###' if mode == 'yes' else '### notify test finished ###')

# ---- Tickets.html: every ticket of every sheet in one page (flat list or grouped by assignee / group / hierarchy / function team) ----
TICKETS_PAGE = 'Tickets.html'

def _enrich_ticket_index():
    """Hierarchy / function team of the tickets of the bug, IP release and Jira hierarchy sheets (the other tickets have none)."""
    for sh, rows in sheet_rows.items():
        for tid, r in rows.items():
            t = ticket_index.get(str(tid))
            if t:
                t['hier'] = sorted(set(t.get('hier', [])) | set(r.get('hiers') or []))
                t['team'] = sorted(set(t.get('team', [])) | set(row_teams(r)))

TICKETS_TEMPLATE = """<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0"><title>All tickets</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.datatables.net/1.11.5/css/jquery.dataTables.min.css">
<script src="https://code.jquery.com/jquery-3.5.1.min.js"></script><script src="https://cdn.datatables.net/1.11.5/js/jquery.dataTables.min.js"></script>
<style>
:root{--primary:#2563eb;--primary-light:#eff6ff;--s900:#0f172a;--s800:#1e293b;--s700:#334155;--s500:#64748b;--s200:#e2e8f0;--s100:#f1f5f9;--s50:#f8fafc;--r:14px}
*{box-sizing:border-box}
body{font-family:'Inter',-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;background:#f1f5f9;color:var(--s800);margin:0;padding:24px 20px;min-height:100vh}
.wrap{max-width:1560px;margin:0 auto}
.top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:16px}
a.back{display:inline-flex;gap:8px;background:#fff;color:var(--s700);border:1px solid var(--s200);border-radius:10px;padding:9px 16px;font-size:.88rem;font-weight:600;text-decoration:none}
a.back:hover{border-color:var(--primary);color:var(--primary)}
h1{font-size:1.35rem;margin:0 0 6px;color:var(--s900);display:flex;align-items:center;gap:12px}
.tag{font-family:'JetBrains Mono',Consolas,monospace;font-size:.8rem;background:var(--primary-light);color:var(--primary);border:1px solid #bfdbfe;padding:3px 10px;border-radius:6px;font-weight:700}
.hero{background:rgba(255,255,255,.95);border:1px solid rgba(226,232,240,.8);border-radius:var(--r);padding:20px 26px;margin-bottom:14px;box-shadow:0 4px 18px rgba(15,23,42,.05)}
.hero .meta{color:var(--s500);font-size:.85rem}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-top:16px}
.kp{border:1px solid var(--s200);border-radius:12px;padding:12px 16px;background:var(--s50);border-left:5px solid #94a3b8}
.kp b{display:block;font-size:1.7rem;color:var(--s900);line-height:1.1}.kp span{font-size:.76rem;font-weight:600;color:var(--s500);text-transform:uppercase;letter-spacing:.05em}
.kp.k-o{border-left-color:#f59e0b}.kp.k-d{border-left-color:#f43f5e}.kp.k-d b{color:#e11d48}.kp.k-c{border-left-color:#10b981}
.views{display:flex;gap:6px;flex-wrap:wrap}
table.t thead tr.flt th{background:#f1f5f9;padding:6px 8px;border-bottom:2px solid var(--s200)}
table.t thead tr.flt .msb{width:100%;min-width:70px}
.vb,.chip{border:1px solid var(--s200);background:#fff;color:var(--s700);border-radius:999px;padding:7px 15px;font-weight:600;font-size:.84rem;cursor:pointer}
.vb:hover,.chip:hover{border-color:var(--primary);color:var(--primary)}
.vb.on{background:var(--primary);border-color:var(--primary);color:#fff}
.chip.on{background:var(--s900);border-color:var(--s900);color:#fff}
.card{background:#fff;border:1px solid var(--s200);border-radius:var(--r);box-shadow:0 3px 12px rgba(15,23,42,.04);padding:14px 18px;margin-bottom:14px}
.tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
#q{flex:1;min-width:260px;padding:10px 14px;border:1.5px solid var(--s200);border-radius:10px;font-size:.9rem;outline:none}#q:focus{border-color:var(--primary)}
#fbar{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.msb{text-align:left;padding:6px 26px 6px 12px;border:1.5px solid var(--s200);border-radius:8px;background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M0 0l5 6 5-6z' fill='%2364748b'/%3E%3C/svg%3E") no-repeat right 9px center;font-size:.8rem;color:var(--s700);cursor:pointer;max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.msb.on{border-color:var(--primary);background-color:var(--primary-light);color:var(--primary);font-weight:600}
#cnt{margin-top:10px;font-size:.86rem;color:var(--s500)}#cnt b{color:var(--s900)}.late{color:#e11d48;font-weight:700}
.tc{background:#fff;border:1px solid var(--s200);border-radius:var(--r);box-shadow:0 4px 20px rgba(15,23,42,.05);padding:12px 16px;overflow-x:auto}
table.t{width:100%;border-collapse:separate;border-spacing:0;font-size:.84rem}
table.t th{background:var(--s800);color:#fff;font-size:.72rem;text-transform:uppercase;letter-spacing:.05em;padding:11px 12px;text-align:left}
table.t td{padding:8px 12px;border-bottom:1px solid var(--s200);color:var(--s700);vertical-align:top}
table.t tr:hover td{background:#f0f7ff}table.t a{color:var(--primary);text-decoration:none;font-weight:600}table.t a:hover{text-decoration:underline}
.bd{display:inline-block;padding:2px 10px;border-radius:999px;font-size:.75rem;font-weight:700;white-space:nowrap}
.bd-ok{background:#dcfce7;color:#166534}.bd-bad{background:#ffe4e6;color:#9f1239}.bd-warn{background:#fef3c7;color:#92400e}.bd-n{background:var(--s100);color:var(--s700)}
.dataTables_wrapper{font-size:.84rem;color:var(--s700)}
.dataTables_wrapper .dataTables_paginate .paginate_button.current{background:var(--primary) !important;color:#fff !important;border-color:var(--primary) !important;border-radius:8px}
.gcard{background:#fff;border:1px solid var(--s200);border-radius:var(--r);box-shadow:0 3px 12px rgba(15,23,42,.04);margin-bottom:10px;overflow:hidden}
.gh{display:grid;grid-template-columns:minmax(200px,1fr) 300px auto;column-gap:20px;align-items:center;padding:14px 20px;cursor:pointer;border-left:5px solid #cbd5e1;user-select:none}
.gh:hover{background:var(--s50)}.gh.late{border-left-color:#f43f5e}.gh.wip{border-left-color:#f59e0b}.gh.done{border-left-color:#10b981}
.gn{font-weight:700;color:var(--s900);font-size:1.02rem}.gn span{margin-left:10px;font-size:.75rem;font-weight:600;padding:3px 10px;border-radius:999px;background:var(--s100);color:var(--s500);border:1px solid var(--s200)}
.gbar{position:relative;height:20px;border-radius:999px;background:#e2e8f0;overflow:hidden;display:flex}
.gbar i{display:block;height:100%}.gc{background:#10b981}.go{background:#f59e0b}.gd{background:#f43f5e}
.gbar b{position:absolute;left:0;right:0;text-align:center;font-size:.72rem;line-height:20px;color:#0f172a;text-shadow:0 0 3px rgba(255,255,255,.85)}
.pills{display:flex;gap:8px}.pill{min-width:84px;text-align:center;font-size:.78rem;font-weight:600;padding:4px 10px;border-radius:6px;border:1px solid}
.p-o{background:#fffbeb;color:#b45309;border-color:#fde68a}.p-c{background:#ecfdf5;color:#047857;border-color:#a7f3d0}.p-d{background:#fff1f2;color:#b91c1c;border-color:#fca5a5}.p-z{background:var(--s100);color:var(--s500);border-color:var(--s200);opacity:.75}
.gb{display:none;border-top:1px solid var(--s200);padding:10px 16px;overflow-x:auto}.gcard.open .gb{display:block}
.more{color:var(--s500);font-size:.8rem;padding:8px 2px}
#msg{display:none;position:fixed;z-index:200;width:300px;background:#fff;border:1px solid var(--s200);border-radius:10px;box-shadow:0 10px 30px rgba(15,23,42,.2);padding:10px}
#msg .mss{width:100%;padding:6px 9px;border:1.5px solid var(--s200);border-radius:8px;font-size:.82rem;outline:none}
#msg .msa{display:flex;gap:14px;margin:8px 2px 2px;font-size:.78rem}#msg .msa a{color:var(--primary);font-weight:600;text-decoration:none}
#msg .msl{max-height:260px;overflow-y:auto;margin-top:4px}
#msg .msl label{display:flex;gap:7px;align-items:center;padding:4px;border-radius:6px;font-size:.8rem;color:var(--s700);cursor:pointer}#msg .msl label:hover{background:var(--s50)}
#msg .msl label .n{margin-left:auto;color:var(--s500);font-size:.74rem}
@media(max-width:1000px){.gh{grid-template-columns:1fr auto}.gbar{display:none}}
</style></head><body><div class="wrap">
<div class="top"><a class="back" href="../Summary.html">&larr; Back to dashboard</a>
<div class="views" id="views"><button class="vb" data-v="flat">All tickets</button><button class="vb" data-v="assignee">By assignee</button><button class="vb" data-v="sheet">By group</button><button class="vb" data-v="hier">By hierarchy</button><button class="vb" data-v="team">By function team</button></div></div>
<div class="hero"><h1><span id="ttl">All tickets</span> <span class="tag">TICKETS</span></h1><div class="meta">Every ticket of every sheet of the last run (Redmine and Jira). Generated __TIME__ by __USER__.</div><div class="kpis" id="kpis"></div></div>
<div class="card"><div class="tools"><input id="q" placeholder="Search ID, subject, assignee, status, hierarchy ...">
<button class="chip on" data-c="all">All</button><button class="chip" data-c="open">Open</button><button class="chip" data-c="overdue">Overdue</button><button class="chip" data-c="closed">Closed</button>
<button class="chip" id="me" title="Show only the tickets of one person: type part of the name once">Assigned to me</button><button class="chip" id="clr">Clear filters</button></div>
<div id="fbar"></div><div id="cnt"></div></div>
<div id="flatwrap" class="tc"><table id="flat" class="t"></table></div><div id="groups" style="display:none"></div>
<div id="msg"><input class="mss" placeholder="Search values..."><div class="msa"><a href="#" class="msall">Select all</a><a href="#" class="msnone">Clear</a></div><div class="msl"></div><div class="msfoot" style="display:flex;gap:6px;justify-content:flex-end;margin-top:8px"><button type="button" class="mscn" style="border:1px solid #cbd5e1;background:#fff;border-radius:8px;padding:4px 12px;font-weight:700;cursor:pointer">Cancel</button><button type="button" class="msok" style="border:1px solid #2563eb;background:#2563eb;color:#fff;border-radius:8px;padding:4px 14px;font-weight:700;cursor:pointer">OK</button></div></div>
<div style="margin:18px 0;color:#64748b;font-size:.8rem">Generated __TIME__ by __USER__. Data of the last run of the script; edit tickets from the group pages or in Redmine / Jira.</div>
</div>
<script>
var D=__DATA__,TODAY='__TODAY__',SOON='__SOON__';
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,function(c){return{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]})}
D.forEach(function(t){
  t.od=(!t.c&&t.d&&t.d<TODAY)?1:0;
  t.ds=t.c?'Closed':(!t.d?'No due date':(t.od?'Overdue':(t.d<=SOON?'Due this week':'Later')));
  t._q=(t.i+' '+t.s+' '+t.a+' '+t.st+' '+t.p+' '+t.pr+' '+t.tr+' '+t.sh.join(' ')+' '+t.h.join(' ')+' '+t.tm.join(' ')).toLowerCase();
});
var DIMS=[['a','Assignee'],['st','Status'],['ds','Due'],['sh','Group'],['h','Hierarchy'],['tm','Function team'],['pr','Priority'],['tr','Tracker'],['p','Project']];
var SEL={},VIEW='flat',CHIP='all',Q='',ME=localStorage.getItem('tk_me')||'',ME_ON=false,DT=null,OPEN={},FL=[],GR={},MS=null;
DIMS.forEach(function(d){SEL[d[0]]={v:{},n:0}});
function vals(t,k){var v=t[k];return Array.isArray(v)?(v.length?v:['-']):[v||'-']}
function pass(t,skip){
  if(CHIP==='open'&&t.c)return false;if(CHIP==='overdue'&&!t.od)return false;if(CHIP==='closed'&&!t.c)return false;
  if(ME_ON&&t.a.toLowerCase().indexOf(ME.toLowerCase())<0)return false;
  if(Q){var qs=Q.toLowerCase().split(' ');for(var i=0;i<qs.length;i++)if(qs[i]&&t._q.indexOf(qs[i])<0)return false}
  for(var k in SEL){if(k===skip)continue;var s=SEL[k];if(!s.n)continue;if(!vals(t,k).some(function(x){return s.v[x]}))return false}
  return true;
}
function dname(k){return DIMS.filter(function(d){return d[0]===k})[0][1]}
function buildBar(){document.getElementById('fbar').innerHTML=DIMS.map(function(d){return '<button type="button" class="msb" data-k="'+d[0]+'">'+d[1]+': All</button>'}).join('')}
function label(k){var s=SEL[k],n=Object.keys(s.v);
  document.querySelectorAll('button.msb[data-k="'+k+'"]').forEach(function(b){var inbar=!!b.closest('#fbar');
    b.textContent=(inbar?dname(k)+': ':'')+(!n.length?'All':(n.length===1?n[0]:n.length+' selected'));b.className='msb'+(n.length?' on':'');b.title=n.join(', ')})}
function counts(k){var o={};D.forEach(function(t){if(!pass(t,k))return;vals(t,k).forEach(function(v){o[v]=(o[v]||0)+1})});return o}
function msRender(){var k=MS,g=document.getElementById('msg'),q=g.querySelector('.mss').value.toLowerCase(),o=counts(k),s=SEL[k];
  Object.keys(s.v).forEach(function(x){if(!(x in o))o[x]=0});
  var keys=Object.keys(o).sort(function(a,b){return o[b]-o[a]||(a<b?-1:1)}).filter(function(x){return !q||x.toLowerCase().indexOf(q)>=0});
  g.querySelector('.msl').innerHTML=keys.slice(0,600).map(function(x){return '<label><input type="checkbox" value="'+esc(x)+'"'+(s.v[x]?' checked':'')+'> <span>'+esc(x)+'</span><span class="n">'+o[x]+'</span></label>'}).join('')+(keys.length?'':'<div class="more">no value</div>')}
/* the list works like Excel: type a value and / or tick values, then press OK (nothing is filtered before); Cancel / Esc / a click outside drops what was ticked */
var MSBK=null;
function msKeep(){MSBK=JSON.stringify(SEL[MS].v)}
function msCancel(){var g=document.getElementById('msg');if(MSBK!==null&&MS!==null){SEL[MS].v=JSON.parse(MSBK)}MSBK=null;g.style.display='none'}
function msOk(){var g=document.getElementById('msg'),s=SEL[MS];
  if(!Object.keys(s.v).length&&g.querySelector('.mss').value.trim())g.querySelectorAll('.msl input').forEach(function(c){s.v[c.value]=1});      /* a typed value and nothing ticked: all the values found */
  MSBK=null;apply(MS);g.style.display='none'}
function msOpen(k,btn){var g=document.getElementById('msg');var same=(g.style.display==='block'&&MS===k);msCancel();if(same)return;
  MS=k;msKeep();g.querySelector('.mss').value='';msRender();var r=btn.getBoundingClientRect();g.style.display='block';
  g.style.left=Math.max(6,Math.min(r.left,window.innerWidth-g.offsetWidth-8))+'px';g.style.top=(r.bottom+4)+'px';g.querySelector('.mss').focus()}
function apply(k){var s=SEL[k];s.n=Object.keys(s.v).length;label(k);refresh()}
function stat(l){var s={n:l.length,cl:0,op:0,od:0};l.forEach(function(t){if(t.c)s.cl++;else if(t.od)s.od++;else s.op++});return s}
function dueHtml(t){if(!t.d)return '<span style="color:#94a3b8">-</span>';
  if(t.c)return esc(t.d);var dd=Math.round((new Date(t.d)-new Date(TODAY))/86400000);
  return t.od?'<span class="bd bd-bad">'+esc(t.d)+' ('+(-dd)+'d late)</span>':(t.d<=SOON?'<span class="bd bd-warn">'+esc(t.d)+' (in '+dd+'d)</span>':esc(t.d))}
function stHtml(t){return '<span class="bd '+(t.c?'bd-ok':'bd-n')+'">'+esc(t.st)+'</span>'}
function renderFlat(){
  document.getElementById('groups').style.display='none';document.getElementById('flatwrap').style.display='';
  if(!(window.jQuery&&jQuery.fn.dataTable)){document.getElementById('flat').innerHTML='<tr><th>ID</th><th>Subject</th><th>Status</th><th>Assignee</th><th>Due</th></tr>'+FL.slice(0,500).map(function(t){return '<tr><td><a href="'+esc(t.u)+'" target="_blank">'+esc(t.i)+'</a></td><td>'+esc(t.s)+'</td><td>'+stHtml(t)+'</td><td>'+esc(t.a)+'</td><td>'+dueHtml(t)+'</td></tr>'}).join('');return}
  var txt=function(v,ty){var s=Array.isArray(v)?v.join(', '):(v||'');return ty==='display'?esc(s||'-'):s};
  if(!DT){
    DT=jQuery('#flat').DataTable({data:FL,deferRender:true,pageLength:25,order:[],autoWidth:false,searching:false,lengthMenu:[[10,25,50,100,-1],[10,25,50,100,'All']],dom:'lrtip',columns:[
      {title:'ID',data:'i',render:function(v,ty,t){return ty==='display'?'<a href="'+esc(t.u)+'" target="_blank">'+esc(v)+'</a>':v}},
      {title:'Subject',data:'s',render:txt},
      {title:'Status',data:'st',render:function(v,ty,t){return ty==='display'?stHtml(t):v}},
      {title:'Assignee',data:'a',render:txt},
      {title:'Due',data:'d',render:function(v,ty,t){return ty==='display'?dueHtml(t):(v||'9999')}},
      {title:'Group',data:'sh',render:txt},{title:'Hierarchy',data:'h',render:txt},{title:'Function team',data:'tm',render:txt},{title:'Priority',data:'pr',render:txt}]});
    // a filter row under the header, like the other dashboard tables: one multi-select button per column (the same filters as the bar above)
    var fh=document.createElement('thead'),fr=fh.insertRow(),colk=[null,null,'st','a','ds','sh','h','tm','pr'];fr.className='flt';
    colk.forEach(function(k){var th=document.createElement('th');if(k){var b=document.createElement('button');b.type='button';b.className='msb';b.setAttribute('data-k',k);b.textContent='All';th.appendChild(b)}fr.appendChild(th)});
    var t0=document.getElementById('flat');t0.tHead.parentNode.insertBefore(fh,t0.tHead.nextSibling);
    DIMS.forEach(function(d){label(d[0])});
  }else{DT.clear().rows.add(FL).draw()}
}
function keysOf(t){var l=VIEW==='assignee'?[t.a]:VIEW==='sheet'?t.sh:VIEW==='hier'?t.h:t.tm;return l&&l.length?l:['-']}
function rowHtml(t){return '<tr><td><a href="'+esc(t.u)+'" target="_blank">'+esc(t.i)+'</a></td><td>'+esc(t.s)+'</td><td>'+stHtml(t)+'</td>'+(VIEW!=='assignee'?'<td>'+esc(t.a)+'</td>':'')+'<td>'+dueHtml(t)+'</td>'+(VIEW!=='sheet'?'<td>'+esc(t.sh.join(', ')||'-')+'</td>':'')+'<td>'+esc(t.h.join(', ')||'-')+'</td></tr>'}
function bodyHtml(k,all){var l=GR[k].slice().sort(function(a,b){var ra=a.c?2:(a.od?0:1),rb=b.c?2:(b.od?0:1);return ra-rb||((a.d||'9999')<(b.d||'9999')?-1:1)});
  var cap=all?l.length:400;return '<table class="t"><thead><tr><th>ID</th><th>Subject</th><th>Status</th>'+(VIEW!=='assignee'?'<th>Assignee</th>':'')+'<th>Due</th>'+(VIEW!=='sheet'?'<th>Group</th>':'')+'<th>Hierarchy</th></tr></thead><tbody>'+l.slice(0,cap).map(rowHtml).join('')+'</tbody></table>'+(l.length>cap?'<div class="more">'+(l.length-cap)+' more tickets: <a href="#" class="all" data-g="'+esc(k)+'">show all</a></div>':'')}
function renderGroups(){
  document.getElementById('flatwrap').style.display='none';var box=document.getElementById('groups');box.style.display='';
  GR={};FL.forEach(function(t){keysOf(t).forEach(function(k){(GR[k]=GR[k]||[]).push(t)})});
  var names=Object.keys(GR),st={};names.forEach(function(k){st[k]=stat(GR[k])});
  names.sort(function(a,b){return st[b].od-st[a].od||st[b].op-st[a].op||(a<b?-1:1)});
  box.innerHTML=names.map(function(k){var s=st[k],tot=s.n,pc=tot?Math.round(100*s.cl/tot):0,cls=s.od?'late':(s.op?'wip':'done');
    var seg=function(n,c){return n?'<i class="'+c+'" style="width:'+(100*n/tot)+'%"></i>':''};
    return '<div class="gcard'+(OPEN[k]?' open':'')+'" data-g="'+esc(k)+'"><div class="gh '+cls+'"><div class="gn">'+esc(k)+'<span>'+tot+' ticket'+(tot===1?'':'s')+'</span></div>'+
      '<div class="gbar" title="'+s.cl+' closed, '+s.op+' open, '+s.od+' overdue">'+seg(s.cl,'gc')+seg(s.op,'go')+seg(s.od,'gd')+'<b>'+pc+'% closed</b></div>'+
      '<div class="pills"><span class="pill '+(s.op+s.od?'p-o':'p-z')+'">'+(s.op+s.od)+' Open</span><span class="pill '+(s.cl?'p-c':'p-z')+'">'+s.cl+' Closed</span><span class="pill '+(s.od?'p-d':'p-z')+'">'+s.od+' Overdue</span></div></div>'+
      '<div class="gb">'+(OPEN[k]?bodyHtml(k,false):'')+'</div></div>'}).join('')||'<div class="card">No ticket matches the filters.</div>';
}
function refresh(){
  FL=D.filter(function(t){return pass(t,null)});var op=0,od=0,cl=0;FL.forEach(function(t){if(!t.c)op++;else cl++;if(t.od)od++});
  document.getElementById('cnt').innerHTML='<b>'+FL.length+'</b> of '+D.length+' tickets shown';
  document.getElementById('kpis').innerHTML='<div class="kp"><b>'+FL.length+'</b><span>tickets shown (of '+D.length+')</span></div><div class="kp k-o"><b>'+op+'</b><span>open</span></div>'+
    '<div class="kp k-d"><b>'+od+'</b><span>overdue</span></div><div class="kp k-c"><b>'+cl+'</b><span>closed</span></div>';
  if(VIEW==='flat')renderFlat();else renderGroups();
}
function setView(v){VIEW=v;document.querySelectorAll('.vb').forEach(function(b){b.className='vb'+(b.getAttribute('data-v')===v?' on':'')});
  document.getElementById('ttl').textContent=v==='flat'?'All tickets':'Tickets '+document.querySelector('.vb[data-v="'+v+'"]').textContent.toLowerCase();
  try{history.replaceState(null,'','#'+v)}catch(e){}refresh()}
document.getElementById('views').addEventListener('click',function(e){var b=e.target.closest('.vb');if(b)setView(b.getAttribute('data-v'))});
document.querySelectorAll('.chip[data-c]').forEach(function(c){c.onclick=function(){CHIP=c.getAttribute('data-c');document.querySelectorAll('.chip[data-c]').forEach(function(x){x.className='chip'+(x===c?' on':'')});refresh()}});
document.getElementById('me').onclick=function(){if(!ME_ON&&!ME){var n=prompt('Your name as it appears in Redmine / Jira (a part is enough, e.g. Bao Phan):','');if(!n)return;ME=n.trim();localStorage.setItem('tk_me',ME)}
  ME_ON=!ME_ON;this.className='chip'+(ME_ON?' on':'');this.textContent=ME_ON?'Assigned to me ('+ME+')':'Assigned to me';refresh()};
document.getElementById('clr').onclick=function(){CHIP='all';Q='';ME_ON=false;document.getElementById('q').value='';document.getElementById('me').className='chip';document.getElementById('me').textContent='Assigned to me';
  document.querySelectorAll('.chip[data-c]').forEach(function(x){x.className='chip'+(x.getAttribute('data-c')==='all'?' on':'')});DIMS.forEach(function(d){SEL[d[0]]={v:{},n:0};label(d[0])});refresh()};
var qt=null;document.getElementById('q').oninput=function(){var v=this.value;clearTimeout(qt);qt=setTimeout(function(){Q=v.trim();refresh()},200)};
['fbar','flatwrap'].forEach(function(id){document.getElementById(id).addEventListener('click',function(e){var b=e.target.closest('.msb');if(b){e.stopPropagation();msOpen(b.getAttribute('data-k'),b)}})});
(function(){var g=document.getElementById('msg');g.addEventListener('click',function(e){e.stopPropagation()});g.querySelector('.mss').oninput=msRender;
  g.addEventListener('change',function(e){var c=e.target;if(!c||c.type!=='checkbox')return;if(c.checked)SEL[MS].v[c.value]=1;else delete SEL[MS].v[c.value]});
  g.querySelector('.msall').onclick=function(e){e.preventDefault();g.querySelectorAll('.msl input').forEach(function(c){SEL[MS].v[c.value]=1});msRender()};
  g.querySelector('.msnone').onclick=function(e){e.preventDefault();SEL[MS].v={};msRender()};
  g.querySelector('.msok').onclick=function(e){e.preventDefault();msOk()};
  g.querySelector('.mscn').onclick=function(e){e.preventDefault();msCancel()};
  g.querySelector('.mss').addEventListener('keydown',function(e){if(e.key==='Enter'){e.preventDefault();msOk()}});
  document.addEventListener('click',function(){msCancel()});document.addEventListener('keydown',function(e){if(e.key==='Escape')msCancel()});window.addEventListener('resize',function(){msCancel()})})();
document.getElementById('groups').addEventListener('click',function(e){
  var a=e.target.closest('a.all');if(a){e.preventDefault();var c=a.closest('.gcard');c.querySelector('.gb').innerHTML=bodyHtml(a.getAttribute('data-g'),true);return}
  if(e.target.closest('a'))return;var h=e.target.closest('.gh');if(!h)return;var c=h.parentNode,k=c.getAttribute('data-g');
  if(c.className.indexOf('open')>=0){c.className='gcard';delete OPEN[k]}else{OPEN[k]=1;c.className='gcard open';c.querySelector('.gb').innerHTML=bodyHtml(k,false)}});
buildBar();
// address: #<view>  or  #<view>&sheet=<group>&hier=<hierarchy>&team=<function team>&chip=open|overdue|closed  (the "By assignee" link of a group of Summary.html uses it)
var parts=(location.hash||'').replace('#','').split('&'),v0=parts[0],KEYMAP={sheet:'sh',hier:'h',team:'tm',assignee:'a',status:'st',project:'p'};
if(v0==='me'){ME_ON=!!ME;v0='flat'}
parts.slice(1).forEach(function(p){var kv=p.split('='),k=KEYMAP[kv[0]],v=kv[1]?decodeURIComponent(kv[1]):'';
  if(k&&v){SEL[k].v[v]=1;SEL[k].n=Object.keys(SEL[k].v).length;label(k)}
  if(kv[0]==='chip'&&['open','overdue','closed'].indexOf(v)>=0){CHIP=v;document.querySelectorAll('.chip[data-c]').forEach(function(x){x.className='chip'+(x.getAttribute('data-c')===v?' on':'')})}});
setView(['flat','assignee','sheet','hier','team'].indexOf(v0)>=0?v0:'flat');
</script></body></html>"""

def write_tickets_page():
    """output/Tickets.html: all tickets of this run, flat or grouped, with search and multi-select filters. The data is embedded (no server needed)."""
    if not ticket_index:
        return
    _enrich_ticket_index()
    data = [{'i': t['id'], 's': t.get('subject', ''), 'st': t.get('status', ''), 'c': 1 if t.get('closed') else 0, 'a': t.get('assignee') or 'Unassigned',
             'd': t.get('due', ''), 'p': t.get('project', ''), 'u': t.get('url', ''), 'sh': t.get('sheets', []), 'h': t.get('hier', []),
             'tm': [x for x in t.get('team', []) if x != 'UNKNOWN'] if t.get('hier') else [], 'pr': t.get('priority', ''), 'tr': t.get('tracker', '')}
            for t in ticket_index.values()]
    page = TICKETS_TEMPLATE
    for k, v in (('__DATA__', json.dumps(data, ensure_ascii=False).replace('</', '<\\/')), ('__TODAY__', date.today().isoformat()),
                 ('__SOON__', (date.today() + timedelta(days=7)).isoformat()), ('__TIME__', datetime.now().strftime('%Y-%m-%d %H:%M')), ('__USER__', html_escape(username))):
        page = page.replace(k, v)
    os.makedirs(STAGE, exist_ok=True)
    page = with_theme(page)
    with open(os.path.join(STAGE, TICKETS_PAGE + '.tmp'), 'w', encoding='utf-8') as fh:
        fh.write(page)
    os.replace(os.path.join(STAGE, TICKETS_PAGE + '.tmp'), os.path.join(STAGE, TICKETS_PAGE))
    print(f'### {outdir}/{TICKETS_PAGE} written ({len(data)} tickets) ###')

CHIP_BUGS_FILE = 'chip_bugs.json'      # data folder, read by Chip_Explorer.html (/api/chip/bugs): {"sheets": {bug sheet: {hierarchy: {total, open, close, overdue, page}}}}
CHIP_BUGS = {}

def _chip_bugs_add(sheet, safe_sheet, hier_data, has_names):
    """Bug counts per hierarchy of a --bug_sum sheet for the Chip Explorer (no per-ticket detail: hierarchy totals only). `page` = the hierarchy page set of the Summary
    (add _subticket_summary.html / _open_subticket_summary.html / _overduedate_subticket_summary.html); '' when the sheet is split in sub-groups (several page sets)."""
    try:
        sh = CHIP_BUGS.setdefault(sheet, {})
        for hk, hd in hier_data.items():
            safe_h = re.sub(r'[^a-zA-Z0-9]+', '_', hk).strip('_') or 'Unknown'
            sh[hk] = {'total': hd['Total'], 'open': hd['Open'], 'close': hd['Close'], 'overdue': hd['OverDueDate'], 'page': '' if has_names else f'{outdir}/{safe_sheet}_HIER_{safe_h}'}
        with open(CHIP_BUGS_FILE + '.tmp', 'w', encoding='utf-8') as fh:
            json.dump({'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'sheets': CHIP_BUGS}, fh, separators=(',', ':'))
        os.replace(CHIP_BUGS_FILE + '.tmp', CHIP_BUGS_FILE)
    except Exception as e:
        print(f'--> WARNING: cannot write {CHIP_BUGS_FILE} ({e})')

### Bug analysis: one page set per hierarchy; the Summary shows ONLY the hierarchy groups + dashboard ###
bug_extras = {}   # {sheet: {'html': dashboard html, 'total': ticket count}} rendered above the group table
for bug_sheet, hier_data in bug_hier_dict.items():
    safe_sheet = re.sub(r'[^a-zA-Z0-9]+', '_', bug_sheet).strip('_')
    hier_rows = ''
    # Name column of the Configuration sheet = sub-groups: every Name gets its own hierarchy rows (+ its own page set);
    # no Name at all = the plain hierarchy table. work = [(Name or None, hierarchy, counters + html buckets)]
    names_of = sheet_ticket_names.get(bug_sheet, {})
    if bug_sheet in bug_only_sheets and bug_sheet not in ip_sheets and bug_sheet not in jira_hier_sheets:       # real bug sheets (not IP release sheets): hierarchy totals for the Chip Explorer
        _chip_bugs_add(bug_sheet, safe_sheet, hier_data, any(nm for ns in names_of.values() for nm in ns))
    if any(nm for ns in names_of.values() for nm in ns):
        sub_names = list(sheet_name_order.get(bug_sheet, []))
        if any('' in ns for ns in names_of.values()):
            sub_names.append('')                            # tickets of rows without a Name come last, as "Other"
        work = []
        for sub_nm in sub_names:
            part = []
            for hk in hier_data:
                hb = {'Total': 0, 'Open': 0, 'Close': 0, 'OverDueDate': 0, 'html': '', 'html_open': '', 'html_close': '', 'html_overduedate': ''}
                for _t, _r in sheet_rows.get(bug_sheet, {}).items():
                    if hk not in (_r.get('hiers') or []) or sub_nm not in names_of.get(_t, ()):
                        continue
                    _cl, _od = sheet_unique[bug_sheet][_t]
                    _m = BUG_ROW_START + json.dumps(_r) + BUG_ROW_END
                    hb['Total'] += 1
                    hb['html'] += _m
                    if _cl:
                        hb['Close'] += 1
                        hb['html_close'] += _m
                    else:
                        hb['Open'] += 1
                        hb['html_open'] += _m
                        if _od:
                            hb['OverDueDate'] += 1
                            hb['html_overduedate'] += _m
                if hb['Total']:
                    part.append((sub_nm, hk, hb))
            work += sorted(part, key=lambda w: (-w[2]['Total'], w[1]))
    else:
        work = [(None, hk, hier_data[hk]) for hk in sorted(hier_data, key=lambda h: (-hier_data[h]['Total'], h))]
    last_sub_nm = None
    for sub_name, hier_key, hd in work:
        safe_hier = re.sub(r'[^a-zA-Z0-9]+', '_', hier_key).strip('_') or 'Unknown'
        hier_name = f'{safe_sheet}_HIER_{safe_hier}'
        hier_title = f'{bug_sheet} - Hierarchy: {hier_key}'
        if sub_name is not None:
            hier_name += '__' + (re.sub(r'[^a-zA-Z0-9]+', '_', sub_name).strip('_') or 'Other')
            hier_title = f'{bug_sheet} - {sub_name or "Other"} - Hierarchy: {hier_key}'
            if sub_name != last_sub_nm:
                last_sub_nm = sub_name
                n_in = sum(1 for w in work if w[0] == sub_name)
                tot_in = sum(w[2]['Total'] for w in work if w[0] == sub_name)
                rej_in = sum(1 for _t, _r in sheet_rows.get(bug_sheet, {}).items() if sub_name in names_of.get(_t, ()) and row_rejected(_r))      # tickets of this sub-group that were refused
                rej_lab = (f' <span class="subgroup-count" style="background:#fee2e2;color:#991b1b" title="aborted / stopped: refused">{rej_in} rejected</span>' if rej_in else '')
                if bug_sheet in ip_sheets:
                    ns_in = sum(1 for _t, _r in sheet_rows.get(bug_sheet, {}).items() if sub_name in names_of.get(_t, ()) and row_nosoc(_r))
                    rej_lab += (f' <span class="subgroup-count" style="background:#fef3c7;color:#92400e" title="no SOCTAG filled in yet (rejected tickets excluded)">{ns_in} no SOCTAG</span>' if ns_in else '')
                    bs_in = sum(1 for _t, _r in sheet_rows.get(bug_sheet, {}).items() if sub_name in names_of.get(_t, ()) and row_badsoc(_r))
                    rej_lab += (f' <span class="subgroup-count" style="background:#fee2e2;color:#991b1b;border:1px solid #ef4444" title="SOCTAG with a wrong format: must be SOCRTL_x.y.z">{bs_in} bad SOCTAG</span>' if bs_in else '')
                hier_rows += (f'<tr class="subgroup-row"><th colspan="{10 if bug_sheet in ip_sheets else 8}">{html_escape(sub_name or "Other")} '
                              f'<span class="subgroup-count">{tot_in} ticket{"" if tot_in == 1 else "s"} / {n_in} hierarchy rows</span>{rej_lab}</th></tr>\n')
        for suffix, key in (('', 'html'), ('_open', 'html_open'), ('_close', 'html_close'), ('_overduedate', 'html_overduedate')):
            with open(f'{hier_name}{suffix}_subticket_summary.html', 'w') as file:
                file.write(render_detail(bug_sheet, {'issue_id': hier_name,
                                                     'issue_subject': hier_title,
                                                     'table': hd[key]}))
        pct = round(100.0 * hd['Close'] / hd['Total']) if hd['Total'] else 0
        # review marks of the user running the script (static: live status needs the helper server)
        rv_new = rv_upd = 0
        for _tid, _r in sheet_rows.get(bug_sheet, {}).items():
            if hier_key in (_r.get('hiers') or []) and (sub_name is None or sub_name in names_of.get(_tid, ())):
                _st = review_status(_tid, _r.get('upd', ''))
                rv_new += (_st == 'New')
                rv_upd += (_st == 'Updated')
        rv_html = ''.join(filter(None, [
            f'<span class="rv-badge rv-new">{rv_new} new</span> ' if rv_new else '',
            f'<span class="rv-badge rv-upd">{rv_upd} updated</span>' if rv_upd else ''])) or '<span class="rv-badge rv-ok">all reviewed</span>'
        rej_td = ''
        if True:       # every sheet with hierarchy rows: the refused tickets (Aborted / Stopped) are a special case, counted and listed on their own page
            rej_html, n_rej = '', 0
            for _tid, _r in sheet_rows.get(bug_sheet, {}).items():
                if (hier_key in (_r.get('hiers') or []) and (sub_name is None or sub_name in names_of.get(_tid, ()))
                        and row_rejected(_r)):
                    n_rej += 1
                    rej_html += BUG_ROW_START + json.dumps(_r) + BUG_ROW_END
            with open(f'{hier_name}_rejected_subticket_summary.html', 'w') as file:
                file.write(render_detail(bug_sheet, {'issue_id': hier_name, 'issue_subject': hier_title + ' (rejected: aborted / stopped)', 'table': rej_html}))
            rej_td = (f'<td style="text-align:center"><a class="badge-pill-counter badge-rejected" href="{outdir}/{hier_name}_rejected_subticket_summary.html">{n_rej}</a></td>\n' if n_rej
                      else '<td style="text-align:center"><span class="badge-pill-counter badge-zero">0</span></td>\n')
        if bug_sheet in ip_sheets:       # IP release sheets: tickets still WITHOUT a SOCTAG (rejected ones are not asked for it), with their own page
            ns_html, n_ns, ns_open = '', 0, 0
            for _tid, _r in sheet_rows.get(bug_sheet, {}).items():
                if (hier_key in (_r.get('hiers') or []) and (sub_name is None or sub_name in names_of.get(_tid, ()))
                        and row_nosoc(_r)):
                    n_ns += 1
                    ns_open += 0 if sheet_unique[bug_sheet][_tid][0] else 1
                    ns_html += BUG_ROW_START + json.dumps(_r) + BUG_ROW_END
            with open(f'{hier_name}_nosoctag_subticket_summary.html', 'w') as file:
                file.write(render_detail(bug_sheet, {'issue_id': hier_name, 'issue_subject': hier_title + ' (no SOCTAG yet)', 'table': ns_html}))
            rej_td += (f'<td style="text-align:center"><a class="badge-pill-counter badge-rejected" style="background:#fef3c7;color:#92400e" title="{ns_open} open, {n_ns - ns_open} closed" href="{outdir}/{hier_name}_nosoctag_subticket_summary.html">{n_ns}</a></td>\n' if n_ns
                       else '<td style="text-align:center"><span class="badge-pill-counter badge-zero">0</span></td>\n')
            bs_html, n_bs = '', 0         # SOCTAG filled in with a wrong format (not SOCRTL_x.y.z)
            for _tid, _r in sheet_rows.get(bug_sheet, {}).items():
                if (hier_key in (_r.get('hiers') or []) and (sub_name is None or sub_name in names_of.get(_tid, ()))
                        and row_badsoc(_r)):
                    n_bs += 1
                    bs_html += BUG_ROW_START + json.dumps(_r) + BUG_ROW_END
            with open(f'{hier_name}_badsoctag_subticket_summary.html', 'w') as file:
                file.write(render_detail(bug_sheet, {'issue_id': hier_name, 'issue_subject': hier_title + ' (wrong SOCTAG format)', 'table': bs_html}))
            rej_td += (f'<td style="text-align:center"><a class="badge-pill-counter badge-rejected" style="background:#fee2e2;color:#991b1b;border:1px solid #ef4444" href="{outdir}/{hier_name}_badsoctag_subticket_summary.html">{n_bs}</a></td>\n' if n_bs
                       else '<td style="text-align:center"><span class="badge-pill-counter badge-zero">0</span></td>\n')
        hier_rows += f'''<tr>
<td><a href="{outdir}/{hier_name}_subticket_summary.html" class="ticket-link"><strong>{html_escape(hier_key)}</strong></a></td>
<td><div class="bug-pbar"><div class="bug-pbar-fill" style="width:{pct}%;"></div><span>{pct}% closed</span></div></td>
<td><a href="{outdir}/{hier_name}_subticket_summary.html">{hd['Total']}</a></td>
<td class="status-open"><a href="{outdir}/{hier_name}_open_subticket_summary.html">{hd['Open']}</a></td>
<td class="status-closed"><a href="{outdir}/{hier_name}_close_subticket_summary.html">{hd['Close']}</a></td>
<td class="status-overduedate"><a href="{outdir}/{hier_name}_overduedate_subticket_summary.html">{hd['OverDueDate']}</a></td>
{rej_td}<td>{rv_html}</td>
</tr>
'''
        print(f'HTML table written for hierarchy {hier_key} of {bug_sheet}')
    hier_header = ('<tr><th>Hierarchy</th><th>Progress</th><th>Total</th><th>Open</th><th>Close</th><th>OverDueDate</th>' +
                   ('<th title="aborted or stopped tickets (for IP releases: the 1st hier lead refused the release); they are also counted in Close">Rejected</th>') +
                   ('<th title="IP release tickets without a SOCTAG (SOCRTL_x.y.z); rejected tickets are not counted">No SOCTAG</th><th title="SOCTAG filled in but not SOCRTL_x.y.z: please fix">Bad SOCTAG</th>' if bug_sheet in ip_sheets else '') + '<th>To review</th></tr>\n')
    # totals count each ticket once, even when it is listed under several hierarchies (IP release tickets)
    uniq = sheet_unique.get(bug_sheet, {})
    dash_total = len(uniq) or sum(h['Total'] for h in hier_data.values())
    n_closed = sum(1 for c, _ in uniq.values() if c)
    n_overdue = sum(1 for _, o in uniq.values() if o)
    bug_extras[bug_sheet] = {'html': build_flat_view(bug_sheet, safe_sheet), 'total': dash_total, 'open': dash_total - n_closed, 'closed': n_closed, 'overdue': n_overdue, 'rejected': sum(1 for _r in sheet_rows.get(bug_sheet, {}).values() if row_rejected(_r))}
    issue_group_dict[bug_sheet] = hier_header + hier_rows   # replaces the per-ticket rows (they'd duplicate the hierarchy rows)

### Sumary table of all parent tickets ###
### Iterate through each sheet ###
for k,v in issue_group_dict.items():
    if k in bug_extras:      # bug sheet: already a finished hierarchy table
        continue
    sum_table = ''
    sum_header = ''
    ### Sub-groups: rows with the same "Name" (Configuration column) are listed together under a sub-header; no Name at all = no sub-groups ###
    sub_of = {sv: name_of_entry(sv) for sv in v}
    if any(sub_of.values()):
        order = []
        for sv in v:
            if sub_of[sv] and sub_of[sv] not in order:
                order.append(sub_of[sv])
        if any(not s for s in sub_of.values()):
            order.append('')                       # rows without a Name come last
        v = [sv for nm in order for sv in v if sub_of[sv] == nm]
        sub_cols = len(issue_sum_dict[v[0]])
    else:
        sub_of = {}
    last_sub = None
    ### Iterate thr each IDs ###
    for sv in v:
        if sub_of and sub_of[sv] != last_sub:
            last_sub = sub_of[sv]
            n_sub = sum(1 for x in v if sub_of[x] == last_sub)
            sum_table += (f'<tr class="subgroup-row"><th colspan="{sub_cols}">{html_escape(last_sub or "Other")} '
                          f'<span class="subgroup-count">{n_sub}</span></th></tr>\n')
        sum_header = '<tr>'
        sum_data = '<tr>'
        ### Iterate thr each data of an ID ###
        for ssk, ssv in issue_sum_dict[sv].items():
            sum_header += f'<th>{ssk}</th>'
            if ssk == 'Open':
                sum_data += f'<td class="status-open"><a href="{DS3_HREF.get(sv) or outdir + "/" + sv + "_open_subticket_summary.html"}">{ssv}</a></td>'
            elif ssk == 'Close':
                sum_data += f'<td class="status-closed"><a href="{DS3_HREF.get(sv) or outdir + "/" + sv + "_close_subticket_summary.html"}">{ssv}</a></td>'
            elif ssk == 'OverDueDate':
                sum_data += f'<td class="status-overduedate"><a href="{DS3_HREF.get(sv) or outdir + "/" + sv + "_overduedate_subticket_summary.html"}">{ssv}</a></td>'
            else:
                sum_data += f'<td>{ssv}</td>'
        sum_data += '\n</tr>\n'
        sum_header += '\n</tr>\n'
        sum_table += sum_data 
    sum_table = sum_header + sum_table     
    issue_group_dict[k] = sum_table
HISTORY_FILE = 'history.json'      # data folder: one tiny entry per day [{d, t, o, v}] = date, total, open, overdue: the trend line of the overview (800 days at most, about 50 KB)

def _update_history(total, n_open, n_over):
    """Add today's totals (once per day, a second run of the day replaces it) and return all entries, oldest first."""
    try:
        with open(HISTORY_FILE) as fh:
            h = json.load(fh)
        if not isinstance(h, list):
            h = []
    except Exception:
        h = []
    today = date.today().isoformat()
    h = sorted([x for x in h if isinstance(x, dict) and x.get('d') and x['d'] != today] + [{'d': today, 't': total, 'o': n_open, 'v': n_over}], key=lambda x: x['d'])[-800:]
    try:
        with open(HISTORY_FILE + '.tmp', 'w') as fh:
            json.dump(h, fh, separators=(',', ':'))
        os.replace(HISTORY_FILE + '.tmp', HISTORY_FILE)
    except OSError as e:
        print(f'--> WARNING: cannot save {HISTORY_FILE} ({e}): the trend line cannot grow')
    return h

def _overview_history(tix, n_open, n_over):
    """Charts of the overview: tickets closed / created per week (12 weeks) and per month (12 months), from the closed and created dates of the tickets themselves
    (no history needed), and the daily trend of open / overdue tickets from history.json (grows by one point per day)."""
    today = date.today()
    mon0 = today - timedelta(days=today.weekday())
    wks = [mon0 - timedelta(weeks=i) for i in range(11, -1, -1)]
    wc = {w.isoformat(): [0, 0] for w in wks}                  # week start -> [closed, created]
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append(f'{y:04d}-{m:02d}')
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months.reverse()
    mc = {k: [0, 0] for k in months}                           # month -> [created, closed]
    for t in tix:
        for idx, key in ((0, 'closed_on'), (1, 'created')):
            ds = t.get(key) or ''
            try:
                dd = date.fromisoformat(ds[:10])
            except ValueError:
                continue
            w = (dd - timedelta(days=dd.weekday())).isoformat()
            if w in wc:
                wc[w][idx] += 1
            if ds[:7] in mc:
                mc[ds[:7]][1 - idx] += 1
    weeks = [[f'W{w.isocalendar()[1]}'] + wc[w.isoformat()] for w in wks]
    mname = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    mon = [[mname[int(k[5:]) - 1]] + mc[k] for k in months]
    hist = _update_history(len(tix), n_open, n_over)
    # the line of open tickets: rebuilt for each of the last 60 days from the created / closed / due dates of the tickets (real history from the first run on;
    # history.json only grows one point per run day, and a day without a run was missing). Today = the real numbers of this run.
    rows_ = []
    for t in tix:
        c_, cl_ = (t.get('created') or '')[:10], (t.get('closed_on') or '')[:10]
        if c_:
            rows_.append((c_, (cl_ or c_) if t.get('closed') else '9999-12-31', (t.get('due') or '')[:10]))
    trend = []
    for k in range(59, -1, -1):
        ds = (today - timedelta(days=k)).isoformat()
        op_ = [r for r in rows_ if r[0] <= ds < r[1]]
        trend.append([ds, len(op_), sum(1 for r in op_ if r[2] and r[2] < ds), sum(1 for r in rows_ if r[0] <= ds)])      # 4th value: tickets that existed that day (for the closed % of each day)
    if trend:
        trend[-1] = [trend[-1][0], n_open, n_over, len(tix)]
    if not any(x[1] != trend[0][1] for x in trend):                 # nothing in the dates: fall back on the points of the runs
        trend = [[x['d'], x['o'], x['v'], x.get('t', 0)] for x in hist[-60:]]
    return {'weeks': weeks if any(w[1] or w[2] for w in weeks) else [], 'months': mon if any(x[1] or x[2] for x in mon) else [],
            'trend': trend}

def build_overview():
    """JSON for the overview cards at the top of Summary.html (open tickets + gauge, status donut, closed by hierarchy, overdue by assignee); '' = no cards."""
    if not ticket_index:
        return ''
    _enrich_ticket_index()
    tix = list(ticket_index.values())
    today_s = date.today().isoformat()
    soon_s = (date.today() + timedelta(days=7)).isoformat()
    op = [t for t in tix if not t.get('closed')]
    n_over = sum(1 for t in op if t.get('due') and t['due'] < today_s)
    n_soon = sum(1 for t in op if t.get('due') and today_s <= t['due'] <= soon_s)
    st = {}
    for t in tix:
        st[t.get('status') or '?'] = st.get(t.get('status') or '?', 0) + 1
    items = sorted(st.items(), key=lambda kv: (-kv[1], kv[0]))
    status = [[k, v] for k, v in items[:5]]
    if len(items) > 5:
        status.append(['Other', sum(v for _, v in items[5:])])
    hier = {}
    for t in tix:
        for h in t.get('hier', []):
            e = hier.setdefault(h, [0, 0])
            e[0] += 1
            e[1] += 1 if t.get('closed') else 0
    goals = [[h, v[0], v[1]] for h, v in sorted(hier.items(), key=lambda kv: (kv[0] == 'UNKNOWN', -kv[1][0], kv[0]))]      # every hierarchy (UNKNOWN last); the card scrolls
    by = {}
    for t in op:
        e = by.setdefault(t.get('assignee') or 'Unassigned', [0, 0])
        e[1] += 1
        if t.get('due') and t['due'] < today_s:
            e[0] += 1
    asg = [[a, v[0], v[1]] for a, v in sorted(by.items(), key=lambda kv: (-kv[1][0], kv[0])) if v[0] > 0][:8]
    ov = {'total': len(tix), 'open': len(op), 'closed': len(tix) - len(op), 'overdue': n_over, 'soon': n_soon,
          'groups': len({s for t in tix for s in t.get('sheets', [])}), 'assignees': len({t.get('assignee') for t in tix if t.get('assignee')}),
          'status': status, 'goals': goals, 'asg': asg, **_overview_history(tix, len(op), n_over)}
    return json.dumps(ov, ensure_ascii=False).replace('</', '<\\/')

def build_rejected_by_group():
    """{group (sheet): number of tickets with the status Aborted / Stopped / Rejected / Cancelled}, every ticket counted once: the red 'Rejected' pill of the group labels of the Summary page."""
    out = {}
    for t in ticket_index.values():
        if ''.join(str(t.get('status', '')).split()).lower() in REJECTED_STATUS:
            for s in t.get('sheets', []):
                out[s] = out.get(s, 0) + 1
    return out

summary_data = {
    'groups':issue_group_dict,
    'extras':bug_extras,
    'ipdev_groups':{g: {k: v for k, v in s.items() if k != 'mat'} for g, s in IPDEV_GROUPS.items()},
    'avg_groups': DS3_AVG,
    'ipdev_live_json': json.dumps(IPDEV_LIVE, ensure_ascii=False).replace('</', '<\\/'),
    'rejs': build_rejected_by_group(),
    'date': current_time,
    'overview_json': build_overview()
}

# Render the template with the data
output = summary_template.render(summary_data)

# Write the rendered HTML to a temporary file; it replaces Summary.html together with the output folder (below)
summary_html = 'Summary.html'
with open(summary_html + '.tmp', 'w') as f:
    f.write(output)

### Move all outputs , excelp for summary html, to outdir ###
# Find all .html files in the source directory
html_files = glob.glob(os.path.join('./', '*.html'))

# Move each file to the destination directory
KEEP_HTML = (summary_html, 'My_Task.html', 'Release_Plan.html', 'Overview.html', 'My_Work.html', 'BOM_Summary.html', 'Chip_Explorer.html')       # pages that live next to the script (fixed pages, not generated)
os.makedirs(STAGE, exist_ok=True)
for file in html_files:
    if not any(os.path.basename(file) == keep for keep in KEEP_HTML):
        if os.path.exists(f'{STAGE}/{os.path.basename(file)}'):
           os.remove(f'{STAGE}/{os.path.basename(file)}')
        shutil.move(file, STAGE)
write_tickets_page()                             # output/Tickets.html: every ticket of the run, flat or grouped (built from ticket_index)
publish_output()                                 # the users get the new pages ...
os.replace(summary_html + '.tmp', summary_html)  # ... and the new Summary.html that links to them
notify_run()                                     # Teams messages (--notify test | yes)

print('=====================================================')
print("Final HTML file generated successfully!")
print(f'{summary_html}')
print('=====================================================')
# Save the excel file
# Update the summary fomulas
rows_to_update = [3, 4, 7, 8]
columns_to_update = ["O", "P", "Q", "R", "S"]  # Columns O to S
# === PROCESS FORMULAS ===
for row in rows_to_update:
    for col in columns_to_update:
        cell = wsstatus[f"{col}{row}"]
        val = cell.value

        # If cell has a formula
        if isinstance(val, str) and val.startswith("="):
            # Replace all A13, B13, ... Z13 -> A{row}, B{row}, etc.
            if not re.search(r'(DN.|DF.|CF.*|CN.*)',str(val)):
                updated_formula = re.sub(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', lambda m: f"{m.group(1)}14:{m.group(3)}{srow}", val)
                updated_formula1 = re.sub(r'\$N\$2','\"DF2*\"',updated_formula)
                updated_formula2 = re.sub(r'\$N\$2','\"DN2*\"',updated_formula)
                updated_formula1 = re.sub(r'\$N\$6','\"CF*\"',updated_formula1)
                updated_formula2 = re.sub(r'\$N\$6','\"CN*\"',updated_formula2)
                updated_formula2 = re.sub(r'=','',updated_formula2)
                updated_formula = f'{updated_formula1} + {updated_formula2}'
            else:
                updated_formula = re.sub(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', lambda m: f"{m.group(1)}14:{m.group(3)}{srow}", val)

            if updated_formula != val:
                print(f"Updating {col}{row}:")
                print(f"  Old: {val}")
                print(f"  New: {updated_formula}")
                cell.value = updated_formula

wbstatus.save(status_file_tmp)
shutil.copy(status_file_tmp,status_file)
os.remove(status_file_tmp)
with open(os.path.join(ORIG_DIR, 'status_file.txt'), 'w') as f:       # read by the .csh, which runs in the script folder
    f.write(str(status_file_is_updated))
