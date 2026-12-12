#!/bin/csh
### Testing ###
# bs -os "RHEL7 RHEL8" -m HOSTGR_L -n 2 -M 20000 run_python_redmine_summarize_subtickets.py \
#    --base_redmine_url "http://masl002.eda.renesas.com" \
#    --excel_config "Configuration.xlsx" \
#    --get_related_tickets yes \
#    --sheet "SHURA_GPU" \
#    --excel_output_status_file "SHURA_HVSR22_HVSV24_IP_dev_progress.xlsx" \
#    --status_sheet "DBG_GPU_SEC" \
#    --username a5108520 \
#    --password "Hellovietnam1*"
#

### Bug analysis example: --bug_sum sheet is processed like a normal sheet + hierarchy classification + all custom fields ###
# bs -os "RHEL7 RHEL8" -m sv -n 2 -M 20000 run_python_redmine_summarize_subtickets.py \
#    --base_redmine_url "http://masl002.eda.renesas.com" \
#    --excel_config "Configuration.xlsx" \
#    --bug_sum "X5Lv2_BUG" \
#    --bug_fields "default" \
#    --excel_output_status_file "SHURA_HVSR22_HVSV24_IP_dev_progress.xlsx" \
#    --status_sheet "DBG_GPU_SEC" \
#    --username a5108520 --password "***"
#    (--bug_fields: "default" | "all" | "default,Trace tag,183"; also changeable in the page via the Columns button)
#    (speed: --workers 8 = parallel prefetch (1 = off); --embed_details yes = embed description+journals in the HTML, slow, works offline)

### Any tickets + hierarchy / function team classification, NOT labelled Bug or IP release: --sheet_w_classification "Sheet1; Sheet2" (like --sheet, plus the hierarchy / function team views; a light table: no custom field columns) ###

### IP release example: --ip_release_sum sheet = IP release tickets, classified by hierarchy via their BOM file ###
# bs -os "RHEL7 RHEL8" -m sv -n 2 -M 20000 run_python_redmine_summarize_subtickets.py \
#    --base_redmine_url "http://masl002.eda.renesas.com" \
#    --excel_config "Configuration.xlsx" \
#    --ip_release_sum "X5Lv2_IP_RELEASE" \
#    --master_mod_list_url "http://masl002.eda.renesas.com/svn/<project>/.../master_mod_list" \
#    --username a5108520 --password "***"
#    (BOM File Path of each ticket and the master module list are read over http with --username/--password)
#    (master_mod_list_url may also be an Excel file, e.g. .../MASTER_MOD_LIST.xlsm: sheets ModuleList + CommonList are scanned, see --master_mod_list_sheets)
#    (the Excel list gives a "By function team" view too: --master_mod_list_team_column "Function Team")

### Jira example: --jira_sum sheet = one Jira query per row (JQL column, or ProjectName/Status/Priority/Tracker/Assignee/Subject) ###
# bs -os "RHEL7 RHEL8" -m sv -n 2 -M 20000 run_python_redmine_summarize_subtickets.py \
#    --base_redmine_url "http://masl002.eda.renesas.com" \
#    --excel_config "Configuration.xlsx" \
#    --jira_url "https://jira.mycompany.com" --jira_sum "My_Jira" \
#    --jira_token "<personal access token>" \
#    --username a5108520 --password "***"
#    (no --jira_token: your --username / --password are used for Jira too; Jira Cloud: --jira_user <e-mail> --jira_token <API token>)
#    (several Jira sites: add a JiraUrl column to the sheet, e.g. https://onefieldjira.renesas.com; rows without it use --jira_url)
#    (a different login per site: --jira_cred "https://jira.global.renesas.com=user:password" --jira_cred "https://onefieldjira.renesas.com=user2:password2"  or  --jira_cred_file jira_credentials.txt)

### 3DS example: --3ds_sum sheet = one requirement specification per row (columns Name, Action, Object_ID, HTML_File_Name, optional Security_Context) -> output/<HTML_File_Name>.html ###
#    --3ds_sum "3DS" \
#    --3ds_cred_file "3ds_credentials.txt" \       (ONE line  user:password ; chmod 600 3ds_credentials.txt)
#    --3ds_verify "/path/to/renesas_ca.pem" \      (PEM file of the Renesas CA; "no" = no certificate check, for a first test only)
#    --3ds_dump yes        (once: prints which fields 3DS gives, e.g. who / when modified)
#    (default server 3ds.eapp.renesas.com, default role VPLMCreator.BU-0000009.Renesas: change with --3ds_server / --3ds_security_context or the Security_Context column; HTTP 500 = wrong role)

### Run redmine for daily work ###
## Shared data folder: Summary.html, output/, my_tasks.json ... are written here (same as DATA_DIR in run_dashboard_server.csh).
## Must be a folder of the shared disk, mounted on the machine that runs this job AND on the dashboard server.
set DATA_DIR = "/design03/rcarsoc_common_vf/VMS/RCARX5Hv2/FE/Synthesis_Dashboard/REPORTS/TICKET_DASHBOARD"
bs -os "RHEL7 RHEL8" -m sv -n 2 -M 20000 /design03/rcarx5h2_usr3_vf/GPU/B/0/1/2/3/4/5/6/DISK/baophan/Daily_work/python-3.9.0/bin/python3.9 run_python_redmine_summarize_subtickets.py \
   --data_dir "$DATA_DIR" \
   --base_redmine_url "http://masl002.eda.renesas.com" \
   --excel_config "Configuration.xlsx" \
   --get_related_tickets yes \
   --sheet "Users" \
   --sheet_w_classification "X5lv2_Follow_Up" \
   --bug_sum "X5Lv2_BUG" \
   --embed_details "yes" \
   --ip_release_sum "X5Lv2_IP_Release" \
   --master_mod_list_url "http://masl002.eda.renesas.com/svn/rcarx5l_v2/common/rcarx5l_v2/trunk/VNET/MASTER_MOD_LIST/RCarX5Lv2_Module_Management.xlsm" \
   --clock_spec "http://masl002.eda.renesas.com/svn/rcarx5l_v2/common/rcarx5l_v2/trunk/VNET/MASTER_TIMING/RCarX5Lv2_Clock_user.xlsm" \
   # --jira_sum "Jira" \
   # --jira_cred_file "jira_credentials.txt" \
   # --jira_hier "yes" \
   # --jira_limit 10000000 \
   # --jira_info "no" \
   --ip_dev_sum "IP_Development" \
   --ip_manifest_history 100 \
   #--ip_maturity_schema "<path>" \
   --bom_sum "X5Lv2_BOM" \
   --bom_quality "yes" \
   --notify yes --notify_sheet "Notify" --dashboard_url "http://mlsl006.eda.renesas.com:8765/" --notify_proxy no\
   # --dft_sum yes \
   # --dft_ticket 351046 \
   --3ds_sum "3DS" \
   --3ds_cred_file "3ds_credentials.txt" \
   --3ds_dump yes \
   --3ds_verify no \
   --excel_output_status_file "SHURA_HVSR22_HVSV24_IP_dev_progress.xlsx" \
   --status_sheet "DBG_GPU_SEC" \
   --username a5108520 \
   --password "Hellovietnam1*"

# # Send email to MGR if any updates
if (-e status_file.txt) then
   if (`cat status_file.txt` == "1") then
      rm -rf mail.txt
      set output_location = "`pwd`/X5Hv2_HVSR22_HVSV24_IP_dev_progress.xlsx"
      echo "Subject: IP dev progress\!\!\!" > mail.txt
      echo "<strong><span style=color:yellow;>Hello Managers,</span></strong>\n" >> mail.txt
      echo "The X5Hv2_HVSR22_HVSV24_IP_dev_progress.xlsx files is updated:</span>\n" >> mail.txt
      echo "$output_location\n" >> mail.txt
      sendmail -v bao.phan.uj@renesas.com < mail.txt
      rm -rf mail.txt
   endif
   rm -rf status_file.txt
endif
