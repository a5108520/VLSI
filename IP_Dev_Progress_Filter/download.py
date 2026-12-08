import requests

# Full sharing URL (test as is, or modify &web=1 to &download=1)
url = "https://renesasgroup.sharepoint.com/:x:/r/sites/Ext-HPC-R-CarX5H-Ver2-with-RVC/X5Hv2%20collection%20site/01_FE/1.%20Traceability/X5Hv2_IP_dev_progress.xlsx?d=wf9e701693d384e2ba74c021a2ad79be0&csf=1&web=1&e=vjvYvm"
local_path = "X5Hv2_IP_dev_progress.xlsx"

# Add headers to mimic browser (helps with redirects)
headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
}

response = requests.get(url, headers=headers, allow_redirects=True, timeout=30)
if response.status_code == 200:
    with open(local_path, 'wb') as f:
        f.write(response.content)
    print("File downloaded to:", local_path)
else:
    print("Failed with status:", response.status_code, response.text)  # Check if redirect to login
