# Installation & Setup Guide

Get the DC Fabric Builder GUI running on your machine in under 2 minutes.

---

## Requirements

- **Python 3.6 or higher** (already installed on Mac and most Linux)
- **A web browser** (Chrome, Firefox, Safari, Edge)
- No admin/root access needed

### Check if Python is installed

Open your terminal and run:

```bash
python3 --version
```

You should see something like `Python 3.9.6` or higher. If you get "command not found":

| OS | How to install Python |
|----|-----------------------|
| **Mac** | `brew install python3` or download from [python.org/downloads](https://www.python.org/downloads/) |
| **Windows** | Download from [python.org/downloads](https://www.python.org/downloads/) — check "Add to PATH" during install |
| **Ubuntu/Debian** | `sudo apt install python3` |
| **CentOS/RHEL** | `sudo yum install python3` |

---

## Installation

### Option 1: Clone from GitHub (recommended)

```bash
git clone https://github.com/vermanutan/dc-fabric-builder.git
cd dc-fabric-builder
```

### Option 2: Download ZIP (no Git needed)

1. Go to [https://github.com/vermanutan/dc-fabric-builder](https://github.com/vermanutan/dc-fabric-builder)
2. Click the green **Code** button → **Download ZIP**
3. Extract the ZIP file
4. Open terminal and `cd` into the extracted folder

---

## Launch the GUI

```bash
python3 app.py
```

Your browser opens automatically to `http://localhost:8080`.

That's it. No pip install, no Docker, no setup. Just this one command.

To stop the server later, press **Ctrl+C** in the terminal.

---

## Your First Config (5-Minute Walkthrough)

### Step 1: Topology

The GUI opens to the **Topology** section. Set:
- **Fabric Name** — e.g., `dc1`
- **Number of Spines** — e.g., `2`
- **Redundancy** — select `MLAG`
- **Leaf MLAG Pairs** — e.g., `2`

### Step 2: Add VLANs

Click **VLANs** in the sidebar. Two default VLANs are pre-loaded. Edit them or add more with **+ Add VLAN**.

### Step 3: Generate

Click **Generate Configs ▶** in the top-right header. The **Output** section shows your per-device configs.

### Step 4: Review

Click each device tab (spine1, leaf1a, leaf1b...) to see the full EOS config. Use **Copy to Clipboard** or **Save All to Disk**.

### Step 5: Deploy (optional)

Click **Deploy** in the sidebar → select CVP or CVaaS → enter credentials → **Dry Run** first → then **Deploy ▶**.

---

## Optional: Install Deploy Dependencies

The GUI works with **zero pip packages**. Only install these if you want to push configs to CVP/CVaaS:

```bash
pip3 install requests
```

---

## Platform-Specific Notes

### Mac

Works out of the box:

```bash
python3 app.py
```

### Windows

1. Install Python from [python.org](https://www.python.org/downloads/) — **check "Add Python to PATH"**
2. Open **Command Prompt** or **PowerShell**:

```cmd
cd %USERPROFILE%\Downloads\dc-fabric-builder-main
python app.py
```

If `python` doesn't work, try `py app.py`.

### Linux

```bash
sudo apt install python3    # Ubuntu/Debian
sudo yum install python3    # CentOS/RHEL

git clone https://github.com/vermanutan/dc-fabric-builder.git
cd dc-fabric-builder
python3 app.py
```

---

## Updating

```bash
cd dc-fabric-builder
git pull
```

---

## Need Help?

- **GUIDE.md** — every section and field explained with examples
- **README.md** — feature overview
- Issues: [github.com/vermanutan/dc-fabric-builder/issues](https://github.com/vermanutan/dc-fabric-builder/issues)
